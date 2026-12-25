package puppetroid.companion;

import android.Manifest;
import android.content.Context;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.telecom.Call;
import android.telecom.DisconnectCause;
import android.telecom.InCallService;
import android.telecom.TelecomManager;
import android.telecom.VideoProfile;
import android.telephony.TelephonyManager;
import android.util.Log;
import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;
import java.util.regex.Pattern;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

public final class Calls extends InCallService {
    static final long GRACE_MS = 30000;
    private static final String MARK = "puppetroid.request";
    private static final Pattern REQUEST = Pattern.compile("[0-9a-f]{32}");
    private static final Pattern NUMBER = Pattern.compile("\\+?[0-9]+");
    private static final int KEPT = 16;
    private static final String RINGING = "ringing";
    private static final String DIALING = "dialing";
    private static final String ACTIVE = "active";
    private static final String HELD = "held";
    private static final String ENDED = "ended";
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final Map<String, Entry> LIVE = new LinkedHashMap<>();
    private static final ArrayDeque<JSONObject> UNSENT = new ArrayDeque<>();
    private static final Runnable EXPIRE = Calls::expire;
    private static final Runnable UNHOLD = Calls::unhold;

    private static final class Entry {
        final String id = UUID.randomUUID().toString();
        final Call call;
        final String request;
        String state;
        String cause;
        boolean answered;
        boolean explained;
        boolean heldByListed;
        long activeAt;
        long heldAt;

        Entry(Call call) {
            this.call = call;
            this.request = isDialed() ? marked(call) : null;
        }

        boolean isOwners() {
            return answered || request != null;
        }

        boolean isApps() {
            return call == null || call.getDetails().hasProperty(Call.Details.PROPERTY_SELF_MANAGED);
        }

        boolean isDialed() {
            return call != null && call.getDetails().getCallDirection() == Call.Details.DIRECTION_OUTGOING;
        }

        JSONObject described() throws JSONException {
            Uri handle = call == null ? null : call.getDetails().getHandle();
            boolean number = handle != null && "tel".equals(handle.getScheme());
            JSONObject described = new JSONObject()
                    .put("call", id)
                    .put("state", state)
                    .put("number", number ? handle.getSchemeSpecificPart() : JSONObject.NULL)
                    .put("dialed", isDialed())
                    .put("app", isApps());
            if (request != null) {
                described.put("request", request);
            }
            return HELD.equals(state) ? described.put("explained", explained) : described;
        }
    }

    private static String marked(Call call) {
        Bundle sent = call.getDetails().getIntentExtras();
        String mark = sent == null ? null : sent.getString(MARK);
        return mark != null && REQUEST.matcher(mark).matches() ? mark : null;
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
            add(new Entry(call));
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
            case Call.STATE_CONNECTING:
            case Call.STATE_SELECT_PHONE_ACCOUNT:
            case Call.STATE_DIALING:
            case Call.STATE_PULLING_CALL:
                return DIALING;
            case Call.STATE_ACTIVE:
                return ACTIVE;
            case Call.STATE_HOLDING:
                return HELD;
            case Call.STATE_DISCONNECTED:
                return ENDED;
            default:
                return null;
        }
    }

    private static Entry add(Entry entry) {
        LIVE.put(entry.id, entry);
        return entry;
    }

    private static void changed(Call call, int state) {
        String now = named(state);
        synchronized (Store.INSTANCE) {
            Entry changed = null;
            for (Entry entry : LIVE.values()) {
                if (entry.call == call) {
                    changed = entry;
                }
            }
            if (changed == null || now == null || now.equals(changed.state)) {
                return;
            }
            become(changed, now);
            if (now.equals(ENDED) && !changed.isApps()) {
                Apps.phoneCallEnded();
            }
            look();
        }
    }

    private static void become(Entry entry, String now) {
        boolean told = entry.state != null;
        entry.state = now;
        if (now.equals(ACTIVE) && entry.activeAt == 0) {
            entry.activeAt = SystemClock.elapsedRealtime();
        }
        if (now.equals(HELD)) {
            entry.heldAt = SystemClock.elapsedRealtime();
            entry.heldByListed = false;
            entry.explained = isExplained(entry);
        }
        if (!now.equals(ENDED)) {
            tell(entry);
            return;
        }
        LIVE.remove(entry.id);
        if (told) {
            tellEnd(entry);
        }
    }

    private static void tell(Entry entry) {
        try {
            Store.INSTANCE.tellAhead(entry.described().put("type", "call"));
        } catch (JSONException e) {
            Log.w(Link.TAG, "cannot encode a call: " + e);
        }
    }

    private static void tellEnd(Entry entry) {
        try {
            JSONObject line = entry.described()
                    .put("type", "call")
                    .put("cause", entry.cause != null ? entry.cause : cause(entry.call))
                    .put(
                            "ms",
                            entry.activeAt == 0
                                    ? JSONObject.NULL
                                    : SystemClock.elapsedRealtime() - entry.activeAt);
            if (!Store.INSTANCE.tellAhead(line) && !entry.isApps()) {
                UNSENT.addLast(line);
                if (UNSENT.size() > KEPT) {
                    UNSENT.removeFirst();
                }
            }
        } catch (JSONException e) {
            Log.w(Link.TAG, "cannot encode a call: " + e);
        }
    }

    static void look() {
        synchronized (Store.INSTANCE) {
            boolean talks = Apps.voicePlays() | Apps.modeIsOfAnApp();
            Entry unlisted = null;
            for (Entry entry : LIVE.values()) {
                if (entry.call == null) {
                    unlisted = entry;
                }
            }
            if (talks && unlisted == null) {
                become(add(new Entry(null)), ACTIVE);
            } else if (!talks && unlisted != null) {
                become(unlisted, ENDED);
            }
            for (Entry entry : LIVE.values()) {
                if (HELD.equals(entry.state)) {
                    entry.heldByListed |= SystemClock.elapsedRealtime() - entry.heldAt < Apps.SETTLED_MS
                            && isBeside(entry, DIALING, ACTIVE);
                    boolean explained = isExplained(entry);
                    if (explained != entry.explained) {
                        entry.explained = explained;
                        tell(entry);
                    }
                }
            }
            if (left() == null) {
                MAIN.removeCallbacks(UNHOLD);
            } else if (!MAIN.hasCallbacks(UNHOLD)) {
                MAIN.postDelayed(UNHOLD, Apps.SETTLED_MS);
            }
        }
    }

    static void modeChanged() {
        synchronized (Store.INSTANCE) {
            for (Entry entry : LIVE.values()) {
                entry.heldByListed &= isBeside(entry, DIALING, ACTIVE);
            }
            look();
        }
    }

    private static boolean isBeside(Entry entry, String... states) {
        for (Entry other : LIVE.values()) {
            if (other != entry && other.call != null && Arrays.asList(states).contains(other.state)) {
                return true;
            }
        }
        return false;
    }

    private static boolean isExplained(Entry held) {
        return Apps.voice() || isBeside(held, DIALING, ACTIVE, HELD);
    }

    private static Entry left() {
        Entry left = null;
        for (Entry entry : LIVE.values()) {
            if (entry.call != null) {
                if (left != null) {
                    return null;
                }
                left = entry;
            }
        }
        boolean isLeft = left != null
                && left.isOwners()
                && HELD.equals(left.state)
                && left.heldByListed
                && !left.explained
                && Apps.TELLS_THE_MODE;
        return isLeft ? left : null;
    }

    private static void unhold() {
        synchronized (Store.INSTANCE) {
            look();
            Entry left = left();
            if (left != null) {
                MAIN.removeCallbacks(UNHOLD);
                left.heldByListed = false;
                left.call.unhold();
                Log.i(Link.TAG, "took a call of the owner off hold");
            }
        }
    }

    private static String cause(Call call) {
        if (call == null) {
            return "other";
        }
        DisconnectCause cause = call.getDetails().getDisconnectCause();
        int code = cause == null ? DisconnectCause.UNKNOWN : cause.getCode();
        Log.i(Link.TAG, "a call ended with disconnect cause " + code);
        return code == DisconnectCause.REMOTE || code == DisconnectCause.MISSED ? "remote" : "other";
    }

    static void linked(Link link, Context context) throws JSONException {
        synchronized (Store.INSTANCE) {
            MAIN.removeCallbacks(EXPIRE);
            Apps.watch(context);
            look();
            for (JSONObject line : UNSENT) {
                link.sendAhead(line);
            }
            UNSENT.clear();
            JSONArray calls = new JSONArray();
            for (Entry entry : LIVE.values()) {
                if (entry.state != null) {
                    calls.put(entry.described().put("answered", entry.answered));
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
                if (entry.isOwners()) {
                    if (entry.cause == null) {
                        entry.cause = "link";
                    }
                    entry.call.disconnect();
                    left = true;
                    Log.i(Link.TAG, "no link for " + GRACE_MS + " ms, ended a call of the owner");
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
            if (entry.isApps()) {
                return result.put("outcome", "failed").put("reason", "call of an app");
            }
            if (!RINGING.equals(entry.state)) {
                return result.put("outcome", "failed").put("reason", "not ringing");
            }
            entry.answered = true;
            entry.call.answer(VideoProfile.STATE_AUDIO_ONLY);
        }
        return result.put("outcome", "executed");
    }

    static JSONObject dial(Context context, String id, String number, String request) throws JSONException {
        JSONObject result = new JSONObject().put("type", "result").put("id", id);
        String refusal = refusal(context, number, request);
        if (refusal != null) {
            return result.put("outcome", "failed").put("reason", refusal);
        }
        Bundle carried = new Bundle();
        carried.putString(MARK, request);
        Bundle extras = new Bundle();
        extras.putBundle(TelecomManager.EXTRA_OUTGOING_CALL_EXTRAS, carried);
        try {
            context.getSystemService(TelecomManager.class).placeCall(Uri.fromParts("tel", number, null), extras);
        } catch (RuntimeException e) {
            Log.w(Link.TAG, "Android took no dial: " + e.getClass().getSimpleName());
            return result.put("outcome", "failed").put("reason", "refused by Android");
        }
        return result.put("outcome", "executed");
    }

    private static String refusal(Context context, String number, String request) {
        if (!NUMBER.matcher(number).matches()) {
            return "not a number";
        }
        if (!REQUEST.matcher(request).matches()) {
            return "not a request";
        }
        if (context.checkSelfPermission(Manifest.permission.CALL_PHONE) != PackageManager.PERMISSION_GRANTED) {
            return "no permission";
        }
        try {
            if (context.getSystemService(TelephonyManager.class).isEmergencyNumber(number)) {
                return "emergency number";
            }
        } catch (RuntimeException e) {
            return "cannot check the number";
        }
        synchronized (Store.INSTANCE) {
            look();
            return LIVE.isEmpty() ? null : "busy";
        }
    }

    static JSONObject end(String id, String name, boolean decline) throws JSONException {
        JSONObject result = new JSONObject().put("type", "result").put("id", id);
        synchronized (Store.INSTANCE) {
            Entry entry = LIVE.get(name);
            if (entry == null) {
                return result.put("outcome", "failed").put("reason", "unknown call");
            }
            if (entry.isApps()) {
                return result.put("outcome", "failed").put("reason", "call of an app");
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
