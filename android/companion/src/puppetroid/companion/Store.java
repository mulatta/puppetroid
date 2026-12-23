package puppetroid.companion;

import android.app.Notification;
import android.app.PendingIntent;
import android.app.RemoteInput;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.util.Log;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

final class Store {
    static final int LIMIT = 500;
    private static final int MAX_KEYS = Link.MAX_LINE - 64;
    static final Store INSTANCE = new Store();

    final String session = UUID.randomUUID().toString();
    private final ArrayDeque<Held> held = new ArrayDeque<>();
    private final Map<String, Target> targets =
            new LinkedHashMap<String, Target>() {
                @Override
                protected boolean removeEldestEntry(Map.Entry<String, Target> eldest) {
                    return size() > LIMIT;
                }
            };
    private final Map<String, Integer> sending = new HashMap<>();
    private long seq;
    private long dropped;
    private long mediaSeq;
    private long maxFile = 16 << 20;
    private long maxTotal = 64 << 20;
    private File directory;
    private Link link;
    private volatile Context context;

    private static final class Held {
        final JSONObject posted;
        final List<Media> media;

        Held(JSONObject posted, List<Media> media) {
            this.posted = posted;
            this.media = media;
        }
    }

    private static final class Target {
        final String packageName;
        final Notification.Action[] actions;
        boolean removed;

        Target(String packageName, Notification.Action[] actions) {
            this.packageName = packageName;
            this.actions = actions;
        }
    }

    synchronized void connect(Context context, Intent intent, Runnable closed) {
        String token = intent.getStringExtra("token");
        String address = intent.getStringExtra("address");
        if (token == null || address == null) {
            Log.w(Link.TAG, "started without token or address");
            closed.run();
            return;
        }
        this.context = context;
        if (link != null) {
            link.close();
        }
        link = new Link(this, token, address, closed);
        link.start();
    }

    synchronized boolean opened(Link opened) throws JSONException {
        if (opened != link) {
            return false;
        }
        opened.sendAhead(new JSONObject()
                .put("type", "hello")
                .put("token", opened.token)
                .put("session", session)
                .put("version", 10)
                .put("dropped", dropped));
        sendKeys(opened);
        for (Held entry : held) {
            send(opened, entry);
        }
        Calls.linked(opened, context);
        opened.up();
        Sms.linked(context);
        return true;
    }

    private void sendKeys(Link opened) throws JSONException {
        JSONArray keys = new JSONArray();
        int size = 0;
        for (Map.Entry<String, Target> entry : targets.entrySet()) {
            Target target = entry.getValue();
            JSONObject key = new JSONObject().put("key", entry.getKey()).put("package", target.packageName);
            int bytes = key.toString().getBytes(StandardCharsets.UTF_8).length + 1;
            if (target.removed || bytes > MAX_KEYS) {
                continue;
            }
            if (size + bytes > MAX_KEYS) {
                opened.sendAhead(new JSONObject().put("type", "keys").put("keys", keys).put("last", false));
                keys = new JSONArray();
                size = 0;
            }
            keys.put(key);
            size += bytes;
        }
        opened.sendAhead(new JSONObject().put("type", "keys").put("keys", keys).put("last", true));
    }

    synchronized boolean linked() {
        return link != null && link.isUp();
    }

    synchronized boolean tell(JSONObject line) {
        if (!linked()) {
            return false;
        }
        link.send(line);
        return true;
    }

    synchronized boolean tellAhead(JSONObject line) {
        if (!linked()) {
            return false;
        }
        link.sendAhead(line);
        return true;
    }

    Context context() {
        return context;
    }

    synchronized Set<String> unanswered() {
        return new HashSet<>(sending.keySet());
    }

    synchronized void sending(String id, int parts) {
        sending.put(id, parts);
    }

    synchronized void sent(String id, JSONObject answer) {
        Integer left = sending.get(id);
        if (left == null) {
            return;
        }
        if (left > 1 && answer.optString("outcome").equals("executed")) {
            sending.put(id, left - 1);
            return;
        }
        sending.remove(id);
        if (link != null && link.isUp()) {
            link.send(answer);
        }
    }

    synchronized void post(
            Context context, String key, Notification.Action[] list, JSONObject posted, List<Media> media)
            throws JSONException {
        this.context = context;
        posted.put("seq", ++seq);
        Held entry = new Held(posted, media);
        held.addLast(entry);
        if (held.size() > LIMIT) {
            release(held.removeFirst());
            dropped++;
        }
        fit();
        targets.remove(key);
        targets.put(
                key, new Target(posted.getString("package"), list == null ? new Notification.Action[0] : list));
        if (link != null && link.isUp()) {
            send(link, entry);
        }
    }

    private static void send(Link link, Held entry) {
        for (Media media : entry.media) {
            link.send(media);
        }
        link.send(entry.posted);
    }

    private static void release(Held entry) {
        for (Media media : entry.media) {
            media.file.delete();
        }
    }

    private void fit() throws JSONException {
        long stored = 0;
        for (Held entry : held) {
            for (Media media : entry.media) {
                stored += media.size;
            }
        }
        for (Held entry : held) {
            for (Iterator<Media> oldest = entry.media.iterator(); stored > maxTotal && oldest.hasNext(); ) {
                Media media = oldest.next();
                stored -= media.size;
                media.drop();
                oldest.remove();
            }
        }
    }

    synchronized void limits(long file, long total) throws JSONException {
        maxFile = file;
        maxTotal = total;
        fit();
    }

    synchronized long maxFile() {
        return maxFile;
    }

    synchronized String nextMedia() {
        return "m" + ++mediaSeq;
    }

    synchronized File file(Context context, String id) {
        if (directory == null) {
            directory = new File(context.getCacheDir(), "media");
            directory.mkdirs();
            for (File stale : directory.listFiles()) {
                stale.delete();
            }
        }
        return new File(directory, id);
    }

    synchronized void removed(String packageName, String key, String reason) throws JSONException {
        Target target = targets.get(key);
        if (target != null) {
            target.removed = true;
        }
        tell(new JSONObject()
                .put("type", "removed")
                .put("package", packageName)
                .put("key", key)
                .put("reason", reason));
    }

    synchronized void ack(long upTo) {
        while (!held.isEmpty() && held.peekFirst().posted.optLong("seq") <= upTo) {
            release(held.removeFirst());
        }
    }

    JSONObject reply(String id, String key, int index, String text) throws JSONException {
        return result(id, key, index, action -> {
            List<RemoteInput> free = new ArrayList<>();
            for (RemoteInput input : remoteInputs(action)) {
                if (input.getAllowFreeFormInput()) {
                    free.add(input);
                }
            }
            if (free.isEmpty()) {
                return "action takes no text";
            }
            Bundle results = new Bundle();
            for (RemoteInput input : free) {
                results.putCharSequence(input.getResultKey(), text);
            }
            Intent intent = new Intent();
            RemoteInput.addResultsToIntent(free.toArray(new RemoteInput[0]), intent, results);
            RemoteInput.setResultsSource(intent, RemoteInput.SOURCE_FREE_FORM_INPUT);
            action.actionIntent.send(context, 0, intent);
            return null;
        });
    }

    JSONObject act(String id, String key, int index) throws JSONException {
        return result(id, key, index, action -> {
            if (remoteInputs(action).length > 0) {
                return "action takes a text";
            }
            action.actionIntent.send();
            return null;
        });
    }

    private interface Attempt {
        String run(Notification.Action action) throws PendingIntent.CanceledException;
    }

    private JSONObject result(String id, String key, int index, Attempt attempt) throws JSONException {
        JSONObject result = new JSONObject().put("type", "result").put("id", id);
        String reason = failure(key, index, attempt);
        if (reason == null) {
            return result.put("outcome", "executed");
        }
        return result.put("outcome", "failed").put("reason", reason);
    }

    private String failure(String key, int index, Attempt attempt) {
        Target target;
        synchronized (this) {
            target = targets.get(key);
        }
        if (target == null) {
            return "unknown key";
        }
        if (index < 0 || index >= target.actions.length) {
            return "no action " + index;
        }
        try {
            return attempt.run(target.actions[index]);
        } catch (PendingIntent.CanceledException e) {
            return "action canceled";
        }
    }

    private static RemoteInput[] remoteInputs(Notification.Action action) {
        RemoteInput[] inputs = action.getRemoteInputs();
        return inputs == null ? new RemoteInput[0] : inputs;
    }
}
