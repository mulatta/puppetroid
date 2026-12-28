package puppetroid.companion;

import android.app.Notification;
import android.app.Person;
import android.app.RemoteInput;
import android.app.admin.DevicePolicyManager;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ShortcutInfo;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;
import android.util.Log;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

public final class Listener extends NotificationListenerService {
    private static final int MAX_STRING = 1024;
    private static final int MAX_POSTED = Link.MAX_LINE - 64;
    private static final ExecutorService COLLECTOR =
            Executors.newSingleThreadExecutor(work -> new Thread(work, "collector"));

    private final BroadcastReceiver unplugged = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            DevicePolicyManager policy = getSystemService(DevicePolicyManager.class);
            if (policy.isAdminActive(new ComponentName(context, Admin.class))) {
                policy.lockNow();
                Log.i(Link.TAG, "power disconnected, locked");
            } else {
                Log.i(Link.TAG, "power disconnected, admin inactive");
            }
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        // Android 8 and later deliver this broadcast to no receiver that a manifest declares.
        registerReceiver(unplugged, new IntentFilter(Intent.ACTION_POWER_DISCONNECTED));
        Calls.begin(getApplicationContext());
    }

    @Override
    public void onDestroy() {
        unregisterReceiver(unplugged);
        super.onDestroy();
    }

    @Override
    public void onListenerConnected() {
        Log.i(Link.TAG, "listener connected");
        StatusBarNotification[] shown = getActiveNotifications();
        if (shown == null) {
            return;
        }
        RankingMap ranking = getCurrentRanking();
        for (StatusBarNotification notification : shown) {
            COLLECTOR.execute(() -> queue(notification, ranking));
        }
    }

    @Override
    public void onNotificationPosted(StatusBarNotification notification, RankingMap ranking) {
        COLLECTOR.execute(() -> queue(notification, ranking));
    }

    @Override
    public void onNotificationRemoved(StatusBarNotification notification, RankingMap ranking, int reason) {
        COLLECTOR.execute(() -> {
            try {
                Store.INSTANCE.removed(notification.getPackageName(), notification.getKey(), cause(reason));
            } catch (JSONException e) {
                Log.w(Link.TAG, "cannot encode the removal of " + notification.getKey() + ": " + e);
            }
        });
    }

    private static String cause(int reason) {
        switch (reason) {
            case REASON_APP_CANCEL:
            case REASON_APP_CANCEL_ALL:
                return "app";
            case REASON_CLICK:
            case REASON_CANCEL:
            case REASON_CANCEL_ALL:
            case REASON_LISTENER_CANCEL:
            case REASON_LISTENER_CANCEL_ALL:
                return "user";
            default:
                return "other";
        }
    }

    private void queue(StatusBarNotification notification, RankingMap ranking) {
        List<Media> media = new ArrayList<>();
        try {
            Store.INSTANCE.post(
                    getApplicationContext(),
                    notification.getKey(),
                    notification.getNotification().actions,
                    posted(notification, ranking, media),
                    media);
        } catch (JSONException e) {
            Log.w(Link.TAG, "cannot encode " + notification.getKey() + ": " + e);
            for (Media kept : media) {
                kept.file.delete();
            }
        }
    }

    private JSONObject posted(StatusBarNotification notification, RankingMap ranking, List<Media> media)
            throws JSONException {
        Notification n = notification.getNotification();
        Bundle extras = n.extras;
        ShortcutInfo shortcut = shortcut(notification.getKey(), ranking);
        JSONObject posted = new JSONObject()
                .put("type", "posted")
                .put("package", notification.getPackageName())
                .put("key", notification.getKey())
                .put("tag", nullable(notification.getTag()))
                .put("post_time", notification.getPostTime())
                .put("title", nullable(extras.getCharSequence(Notification.EXTRA_TITLE)))
                .put("text", nullable(extras.getCharSequence(Notification.EXTRA_TEXT)))
                .put("messages", messages(extras, media))
                .put("truncated", 0)
                .put("is_group", extras.getBoolean(Notification.EXTRA_IS_GROUP_CONVERSATION))
                .put("shortcut_id", shortcut == null ? JSONObject.NULL : shortcut.getId())
                .put("shortcut_label", shortcut == null ? JSONObject.NULL : nullable(shortcut.getShortLabel()))
                .put("extras", plain(extras))
                .put("actions", actions(n.actions));
        JSONArray messages = posted.getJSONArray("messages");
        int truncated = 0;
        while (size(posted) > MAX_POSTED && messages.length() > 0) {
            Object removed = ((JSONObject) messages.remove(0)).get("media");
            for (Iterator<Media> kept = media.iterator(); kept.hasNext(); ) {
                Media next = kept.next();
                if (next.description == removed) {
                    next.file.delete();
                    kept.remove();
                }
            }
            posted.put("truncated", ++truncated);
        }
        if (size(posted) > MAX_POSTED) {
            posted.put("extras", new JSONObject());
        }
        return posted;
    }

    private JSONArray messages(Bundle extras, List<Media> media) throws JSONException {
        JSONArray messages = new JSONArray();
        long deadline = SystemClock.elapsedRealtime() + Media.READ_TIMEOUT_MS;
        for (Notification.MessagingStyle.Message message :
                Notification.MessagingStyle.Message.getMessagesFromBundleArray(
                        extras.getParcelableArray(Notification.EXTRA_MESSAGES))) {
            Person sender = message.getSenderPerson();
            Uri data = message.getDataUri();
            messages.put(new JSONObject()
                    .put("text", nullable(message.getText()))
                    .put("time", message.getTimestamp())
                    .put("sender", sender == null ? JSONObject.NULL : nullable(sender.getName()))
                    .put("sender_key", sender == null ? JSONObject.NULL : nullable(sender.getKey()))
                    .put("extras", plain(message.getExtras()))
                    .put(
                            "media",
                            data == null
                                    ? JSONObject.NULL
                                    : Media.read(
                                            getApplicationContext(),
                                            data,
                                            message.getDataMimeType(),
                                            deadline,
                                            media)));
        }
        return messages;
    }

    private static ShortcutInfo shortcut(String key, RankingMap ranking) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) {
            return null;
        }
        Ranking entry = new Ranking();
        if (ranking == null || !ranking.getRanking(key, entry)) {
            return null;
        }
        return entry.getConversationShortcutInfo();
    }

    private static JSONObject plain(Bundle extras) throws JSONException {
        JSONObject plain = new JSONObject();
        for (String key : extras.keySet()) {
            Object value;
            try {
                value = extras.get(key);
            } catch (RuntimeException e) {
                continue;
            }
            if (value instanceof Boolean) {
                plain.put(key, value);
            } else if (value instanceof Number) {
                double number = ((Number) value).doubleValue();
                if (!Double.isNaN(number) && !Double.isInfinite(number)) {
                    plain.put(key, value);
                }
            } else if (value instanceof CharSequence && ((CharSequence) value).length() <= MAX_STRING) {
                plain.put(key, value.toString());
            }
        }
        return plain;
    }

    private static JSONArray actions(Notification.Action[] list) throws JSONException {
        JSONArray actions = new JSONArray();
        if (list == null) {
            return actions;
        }
        for (int i = 0; i < list.length; i++) {
            JSONArray inputs = new JSONArray();
            RemoteInput[] remoteInputs = list[i].getRemoteInputs();
            if (remoteInputs != null) {
                for (RemoteInput input : remoteInputs) {
                    inputs.put(input.getResultKey());
                }
            }
            actions.put(new JSONObject()
                    .put("index", i)
                    .put("title", nullable(list[i].title))
                    .put("inputs", inputs));
        }
        return actions;
    }

    private static Object nullable(CharSequence value) {
        return value == null ? JSONObject.NULL : value.toString();
    }

    private static int size(JSONObject posted) {
        return posted.toString().getBytes(StandardCharsets.UTF_8).length;
    }
}
