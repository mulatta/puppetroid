package puppetroid.companion;

import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.telecom.Call;
import android.telecom.DisconnectCause;
import android.telecom.InCallService;
import android.telecom.VideoProfile;
import android.util.Log;
import java.util.ArrayDeque;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

public final class Calls extends InCallService {
    static final long GRACE_MS = 30000;
    private static final int KEPT = 16;
    private static final String RINGING = "ringing";
    private static final String ACTIVE = "active";
    private static final String ENDED = "ended";
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final Map<String, Entry> LIVE = new LinkedHashMap<>();
    private static final ArrayDeque<JSONObject> UNSENT = new ArrayDeque<>();
    private static final Runnable EXPIRE = Calls::expire;

    private static final class Entry {
        final Call call;
        String state;
        String cause;
        boolean answered;
        long activeAt;

        Entry(Call call) {
            this.call = call;
        }

        JSONObject described(String id) throws JSONException {
            Uri handle = call.getDetails().getHandle();
            boolean number = handle != null && "tel".equals(handle.getScheme());
            return new JSONObject()
                    .put("call", id)
                    .put("state", state)
                    .put("number", number ? handle.getSchemeSpecificPart() : JSONObject.NULL);
        }
    }

    private final Call.Callback changes = new Call.Callback() {
        @Override
        public void onStateChanged(Call call, int state) {
            changed(call, state);
        }
    };

    @Override
    public void onCallAdded(Call call) {
        synchronized (Store.INSTANCE) {
            LIVE.put(UUID.randomUUID().toString(), new Entry(call));
        }
        call.registerCallback(changes);
        changed(call, call.getState());
    }

    @Override
    public void onCallRemoved(Call call) {
        call.unregisterCallback(changes);
        changed(call, Call.STATE_DISCONNECTED);
    }

    private static String named(int state) {
        switch (state) {
            case Call.STATE_RINGING:
                return RINGING;
            case Call.STATE_ACTIVE:
                return ACTIVE;
            case Call.STATE_DISCONNECTED:
                return ENDED;
            default:
                return null;
        }
    }

    private static void changed(Call call, int state) {
        String now = named(state);
        synchronized (Store.INSTANCE) {
            String id = null;
            for (Map.Entry<String, Entry> held : LIVE.entrySet()) {
                if (held.getValue().call == call) {
                    id = held.getKey();
                }
            }
            if (id == null || now == null) {
                return;
            }
            Entry entry = LIVE.get(id);
            if (now.equals(entry.state)) {
                return;
            }
            boolean told = entry.state != null;
            entry.state = now;
            try {
                JSONObject line = entry.described(id).put("type", "call");
                if (now.equals(ACTIVE)) {
                    entry.activeAt = SystemClock.elapsedRealtime();
                }
                if (now.equals(ENDED)) {
                    LIVE.remove(id);
                    if (!told) {
                        return;
                    }
                    line.put("cause", entry.cause != null ? entry.cause : cause(call))
                            .put(
                                    "ms",
                                    entry.activeAt == 0
                                            ? JSONObject.NULL
                                            : SystemClock.elapsedRealtime() - entry.activeAt);
                    if (!Store.INSTANCE.tellAhead(line)) {
                        UNSENT.addLast(line);
                        if (UNSENT.size() > KEPT) {
                            UNSENT.removeFirst();
                        }
                    }
                    return;
                }
                Store.INSTANCE.tellAhead(line);
            } catch (JSONException e) {
                Log.w(Link.TAG, "cannot encode a call: " + e);
            }
        }
    }

    private static String cause(Call call) {
        DisconnectCause cause = call.getDetails().getDisconnectCause();
        int code = cause == null ? DisconnectCause.UNKNOWN : cause.getCode();
        Log.i(Link.TAG, "a call ended with disconnect cause " + code);
        return code == DisconnectCause.REMOTE || code == DisconnectCause.MISSED ? "remote" : "other";
    }

    static void linked(Link link) throws JSONException {
        synchronized (Store.INSTANCE) {
            MAIN.removeCallbacks(EXPIRE);
            for (JSONObject line : UNSENT) {
                link.sendAhead(line);
            }
            UNSENT.clear();
            JSONArray calls = new JSONArray();
            for (Map.Entry<String, Entry> held : LIVE.entrySet()) {
                Entry entry = held.getValue();
                if (entry.state != null) {
                    calls.put(entry.described(held.getKey()).put("answered", entry.answered));
                }
            }
            link.sendAhead(new JSONObject().put("type", "calls").put("calls", calls));
        }
    }

    static void unlinked() {
        if (!MAIN.hasCallbacks(EXPIRE)) {
            MAIN.postDelayed(EXPIRE, GRACE_MS);
        }
    }

    private static void expire() {
        synchronized (Store.INSTANCE) {
            if (Store.INSTANCE.linked()) {
                return;
            }
            boolean left = false;
            for (Entry entry : LIVE.values()) {
                if (entry.answered) {
                    if (entry.cause == null) {
                        entry.cause = "link";
                    }
                    entry.call.disconnect();
                    left = true;
                    Log.i(Link.TAG, "no link for " + GRACE_MS + " ms, ended an answered call");
                }
            }
            if (left) {
                MAIN.postDelayed(EXPIRE, GRACE_MS);
            }
        }
    }

    static JSONObject answer(String id, String name) throws JSONException {
        JSONObject result = new JSONObject().put("type", "result").put("id", id);
        synchronized (Store.INSTANCE) {
            Entry entry = LIVE.get(name);
            if (entry == null) {
                return result.put("outcome", "failed").put("reason", "unknown call");
            }
            if (!RINGING.equals(entry.state)) {
                return result.put("outcome", "failed").put("reason", "not ringing");
            }
            entry.answered = true;
            entry.call.answer(VideoProfile.STATE_AUDIO_ONLY);
        }
        return result.put("outcome", "executed");
    }

    static JSONObject end(String id, String name, boolean decline) throws JSONException {
        JSONObject result = new JSONObject().put("type", "result").put("id", id);
        synchronized (Store.INSTANCE) {
            Entry entry = LIVE.get(name);
            if (entry == null) {
                return result.put("outcome", "failed").put("reason", "unknown call");
            }
            boolean rings = RINGING.equals(entry.state);
            if (decline && (!rings || entry.answered)) {
                return result.put("outcome", "failed").put("reason", "not ringing");
            }
            entry.cause = "host";
            if (rings) {
                entry.call.reject(false, null);
            } else {
                entry.call.disconnect();
            }
        }
        return result.put("outcome", "executed");
    }
}
