package puppetroid.companion;

import android.app.Notification;
import android.app.PendingIntent;
import android.app.RemoteInput;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.json.JSONException;
import org.json.JSONObject;

final class Store {
    static final int LIMIT = 500;
    static final Store INSTANCE = new Store();

    final String session = UUID.randomUUID().toString();
    private final ArrayDeque<JSONObject> held = new ArrayDeque<>();
    private final Map<String, Notification.Action[]> actions =
            new LinkedHashMap<String, Notification.Action[]>() {
                @Override
                protected boolean removeEldestEntry(Map.Entry<String, Notification.Action[]> eldest) {
                    return size() > LIMIT;
                }
            };
    private long seq;
    private long dropped;
    private Link link;
    private volatile Context context;

    synchronized void connect(Context context, String token, String address) {
        this.context = context;
        if (link != null) {
            link.close();
        }
        link = new Link(this, token, address);
        link.start();
    }

    synchronized boolean opened(Link opened) throws JSONException {
        if (opened != link) {
            return false;
        }
        opened.send(new JSONObject()
                .put("type", "hello")
                .put("token", opened.token)
                .put("session", session)
                .put("version", 1)
                .put("dropped", dropped));
        for (JSONObject posted : held) {
            opened.send(posted);
        }
        opened.up();
        return true;
    }

    synchronized void post(Context context, String key, Notification.Action[] list, JSONObject posted)
            throws JSONException {
        this.context = context;
        posted.put("seq", ++seq);
        held.addLast(posted);
        if (held.size() > LIMIT) {
            held.removeFirst();
            dropped++;
        }
        actions.remove(key);
        actions.put(key, list == null ? new Notification.Action[0] : list);
        if (link != null && link.isUp()) {
            link.send(posted);
        }
    }

    synchronized void removed(String packageName, String key, String reason) throws JSONException {
        if (link != null && link.isUp()) {
            link.send(new JSONObject()
                    .put("type", "removed")
                    .put("package", packageName)
                    .put("key", key)
                    .put("reason", reason));
        }
    }

    synchronized void ack(long upTo) {
        while (!held.isEmpty() && held.peekFirst().optLong("seq") <= upTo) {
            held.removeFirst();
        }
    }

    JSONObject reply(String id, String key, int index, String text) throws JSONException {
        JSONObject result = new JSONObject().put("type", "result").put("id", id);
        String reason = send(key, index, text);
        if (reason == null) {
            return result.put("outcome", "executed");
        }
        return result.put("outcome", "failed").put("reason", reason);
    }

    private String send(String key, int index, String text) {
        Notification.Action[] list;
        synchronized (this) {
            list = actions.get(key);
        }
        if (list == null) {
            return "unknown key";
        }
        if (index < 0 || index >= list.length) {
            return "no action " + index;
        }
        Notification.Action action = list[index];
        List<RemoteInput> inputs = new ArrayList<>();
        if (action.getRemoteInputs() != null) {
            for (RemoteInput input : action.getRemoteInputs()) {
                if (input.getAllowFreeFormInput()) {
                    inputs.add(input);
                }
            }
        }
        if (inputs.isEmpty()) {
            return "action takes no text";
        }
        Bundle results = new Bundle();
        for (RemoteInput input : inputs) {
            results.putCharSequence(input.getResultKey(), text);
        }
        Intent intent = new Intent();
        RemoteInput.addResultsToIntent(inputs.toArray(new RemoteInput[0]), intent, results);
        RemoteInput.setResultsSource(intent, RemoteInput.SOURCE_FREE_FORM_INPUT);
        try {
            action.actionIntent.send(context, 0, intent);
        } catch (PendingIntent.CanceledException e) {
            return "action canceled";
        }
        return null;
    }
}
