package puppetroid.companion;

import android.Manifest;
import android.app.AlarmManager;
import android.content.Context;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.Process;
import android.os.SystemClock;
import android.telecom.Call;
import android.telecom.DisconnectCause;
import android.telecom.InCallService;
import android.telecom.PhoneAccount;
import android.telecom.PhoneAccountHandle;
import android.telecom.TelecomManager;
import android.telecom.VideoProfile;
import android.telephony.TelephonyManager;
import android.util.Log;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.regex.Pattern;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

public final class Calls extends InCallService {
    private static final long GRACE_MS = 30000;
    private static final long AGAIN_MS = 5000;
    private static final long NEVER = Long.MAX_VALUE;
    private static final int SEEKS = 2;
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
    private static final Runnable DUE = Calls::due;
    private static final AlarmManager.OnAlarmListener WAKE = Calls::due;
    private static final Runnable UNHOLD = Calls::unhold;
    private static Context app;
    private static Link up;
    private static long downSince = Process.getStartElapsedRealtime();
    private static String asked;
    private static boolean lost;
    private static volatile long seekAt = NEVER;
    private static int seeksAwake;
    private static long wakeAt = NEVER;

    private static final class Entry {
        final String id = UUID.randomUUID().toString();
        final Call call;
        final boolean isApps;
        String request;
        String state;
        String cause;
        boolean answered;
        boolean explained;
        boolean heldByListed;
        long activeAt;
        long heldAt;
        long endAt = NEVER;

        Entry(Call call, boolean isApps) {
            this.call = call;
            this.isApps = isApps;
        }

        boolean isOn() {
            return !isApps && (answered || !RINGING.equals(state));
        }

        boolean isManaged() {
            return call != null && !isSelfManaged(call);
        }

        long dueAt() {
            return endAt == NEVER && up == null && isOn() ? downSince + GRACE_MS : endAt;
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
                    .put("app", isApps);
            if (request != null) {
                described.put("request", request);
            }
            return HELD.equals(state) ? described.put("explained", explained) : described;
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
        begin(getApplicationContext());
        Entry entry = new Entry(call, isOfAnApp(call));
        call.registerCallback(changes);
        synchronized (Store.INSTANCE) {
            LIVE.put(entry.id, entry);
            if (entry.isDialed() && !entry.isApps) {
                entry.request = asked;
                asked = null;
            }
            onState(entry, call.getState());
        }
        look();
    }

    @Override
    public void onCallRemoved(Call call) {
        call.unregisterCallback(changes);
        changed(call, Call.STATE_DISCONNECTED);
    }

    private static boolean isSelfManaged(Call call) {
        return call.getDetails().hasProperty(Call.Details.PROPERTY_SELF_MANAGED);
    }

    private static boolean isOfAnApp(Call call) {
        if (isSelfManaged(call)) {
            return true;
        }
        try {
            PhoneAccount account = app.getSystemService(TelecomManager.class)
                    .getPhoneAccount(call.getDetails().getAccountHandle());
            return account != null && !account.hasCapabilities(PhoneAccount.CAPABILITY_SIM_SUBSCRIPTION);
        } catch (SecurityException e) {
            return false;
        }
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

    private static void changed(Call call, int state) {
        synchronized (Store.INSTANCE) {
            for (Entry entry : LIVE.values()) {
                if (entry.call == call) {
                    onState(entry, state);
                    break;
                }
            }
        }
        look();
    }

    private static void onState(Entry entry, int state) {
        String now = named(state);
        if (now == null) {
            now = entry.state == null ? ACTIVE : entry.state;
        }
        if (!now.equals(entry.state)) {
            become(entry, now);
        }
        if (entry.isApps) {
            return;
        }
        if (now.equals(ENDED)) {
            Apps.phoneCallEnded();
            seeksAwake = SEEKS;
        } else if (state == Call.STATE_DISCONNECTING) {
            Apps.phoneCallEnded();
            entry.endAt = Math.min(entry.endAt, SystemClock.elapsedRealtime() + AGAIN_MS);
        } else if (entry.endAt != NEVER) {
            hangUp(entry);
        }
        endDue();
    }

    private static void become(Entry entry, String now) {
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
        tellEnd(entry);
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
            boolean told = Store.INSTANCE.tellAhead(line);
            if ((!told || up == null) && !entry.isApps) {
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
        synchronized (Apps.class) {
            look(Apps.voicePlays() | Apps.modeIsOfAnApp());
        }
    }

    private static void look(boolean talks) {
        synchronized (Store.INSTANCE) {
            Entry unlisted = null;
            for (Entry entry : LIVE.values()) {
                if (entry.call == null) {
                    unlisted = entry;
                }
            }
            if (talks && unlisted == null) {
                unlisted = new Entry(null, true);
                LIVE.put(unlisted.id, unlisted);
                become(unlisted, ACTIVE);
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
        }
        look();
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
                && !left.isApps
                && HELD.equals(left.state)
                && left.heldByListed
                && !left.explained
                && Apps.TELLS_THE_MODE;
        return isLeft ? left : null;
    }

    private static void unhold() {
        look();
        synchronized (Store.INSTANCE) {
            Entry left = left();
            if (left != null) {
                MAIN.removeCallbacks(UNHOLD);
                left.heldByListed = false;
                left.call.unhold();
                Log.i(Link.TAG, "took a call off hold");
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

    static void begin(Context context) {
        synchronized (Store.INSTANCE) {
            if (app == null) {
                app = context;
                seekAt = SystemClock.elapsedRealtime() + AGAIN_MS;
                seeksAwake = SEEKS;
                endDue();
            }
        }
    }

    static void watch(Context context) {
        begin(context);
        Apps.watch(context);
        look();
    }

    static void linked(Link link) throws JSONException {
        synchronized (Store.INSTANCE) {
            for (JSONObject line : UNSENT) {
                link.sendAhead(line);
            }
            JSONArray calls = new JSONArray();
            for (Entry entry : LIVE.values()) {
                calls.put(entry.described().put("answered", entry.answered));
            }
            link.sendAhead(new JSONObject().put("type", "calls").put("calls", calls));
        }
    }

    static void listRead(Link link) {
        synchronized (Store.INSTANCE) {
            if (link != up && link.isUp()) {
                endDue();
                up = link;
                UNSENT.clear();
            }
        }
    }

    static void unlinked(Link link) {
        synchronized (Store.INSTANCE) {
            if (link == up) {
                up = null;
                downSince = SystemClock.elapsedRealtime();
                endDue();
            }
        }
    }

    private static void due() {
        seek();
        endDue();
    }

    private static void endDue() {
        synchronized (Store.INSTANCE) {
            long now = SystemClock.elapsedRealtime();
            long next = NEVER;
            for (Entry entry : LIVE.values()) {
                if (entry.dueAt() <= now) {
                    if (entry.endAt == NEVER) {
                        entry.cause = "link";
                        Log.i(Link.TAG, "no link for " + GRACE_MS + " ms, ending a call");
                    }
                    hangUp(entry);
                }
                next = Math.min(next, entry.dueAt());
            }
            long wake = seeksAwake > 0 ? Math.min(next, seekAt) : next;
            MAIN.removeCallbacks(DUE);
            MAIN.postDelayed(DUE, Math.min(next, seekAt) - now);
            if (wake != wakeAt) {
                wakeAt = wake;
                AlarmManager alarms = app.getSystemService(AlarmManager.class);
                if (wake == NEVER) {
                    alarms.cancel(WAKE);
                } else {
                    alarms.set(AlarmManager.ELAPSED_REALTIME_WAKEUP, wake, Link.TAG, WAKE, MAIN);
                }
            }
        }
    }

    private static void hangUp(Entry entry) {
        long now = SystemClock.elapsedRealtime();
        if (entry.call.getState() == Call.STATE_CONNECTING && now < entry.endAt) {
            entry.endAt = Math.min(entry.endAt, now + AGAIN_MS);
            return;
        }
        entry.endAt = now + AGAIN_MS;
        if (RINGING.equals(entry.state)) {
            entry.call.reject(false, null);
        } else {
            entry.call.disconnect();
        }
    }

    private static void seek() {
        long now = SystemClock.elapsedRealtime();
        if (now < seekAt) {
            return;
        }
        boolean has = hasManagedCall();
        boolean ends;
        synchronized (Store.INSTANCE) {
            for (Entry entry : LIVE.values()) {
                has &= !entry.isManaged();
            }
            ends = has && lost;
            lost = has;
            seeksAwake = has ? SEEKS : Math.max(0, seeksAwake - 1);
            seekAt = now + AGAIN_MS;
        }
        if (ends) {
            Log.i(Link.TAG, "Android has a call that it did not hand over, and is asked to end it");
            try {
                app.getSystemService(TelecomManager.class).endCall();
            } catch (SecurityException e) {
                Log.w(Link.TAG, "Android lets the companion end no such call");
            }
        }
    }

    private static boolean isDialer(Context context) {
        return context.checkSelfPermission(Manifest.permission.CALL_PHONE) == PackageManager.PERMISSION_GRANTED;
    }

    private static boolean hasManagedCall() {
        try {
            return isDialer(app) && app.getSystemService(TelecomManager.class).isInManagedCall();
        } catch (SecurityException e) {
            return false;
        }
    }

    static JSONObject answer(String id, String name) throws JSONException {
        JSONObject result = new JSONObject().put("type", "result").put("id", id);
        synchronized (Store.INSTANCE) {
            Entry entry = LIVE.get(name);
            if (entry == null) {
                return result.put("outcome", "failed").put("reason", "unknown call");
            }
            if (entry.isApps) {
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
        TelecomManager telecom = app.getSystemService(TelecomManager.class);
        List<PhoneAccountHandle> sims;
        try {
            sims = simsToDialOver(telecom);
        } catch (RuntimeException e) {
            return refusedByAndroid(result, e);
        }
        if (sims.size() != 1) {
            return result.put("outcome", "failed")
                    .put("reason", sims.isEmpty() ? "no SIM" : "no default SIM for calls");
        }
        Bundle extras = new Bundle();
        extras.putParcelable(TelecomManager.EXTRA_PHONE_ACCOUNT_HANDLE, sims.get(0));
        look();
        boolean isLost = hasManagedCall();
        synchronized (Store.INSTANCE) {
            if (!LIVE.isEmpty() || isLost) {
                return result.put("outcome", "failed").put("reason", "busy");
            }
            asked = request;
        }
        try {
            telecom.placeCall(Uri.fromParts("tel", number, null), extras);
        } catch (RuntimeException e) {
            synchronized (Store.INSTANCE) {
                asked = null;
            }
            return refusedByAndroid(result, e);
        }
        return result.put("outcome", "executed");
    }

    private static JSONObject refusedByAndroid(JSONObject result, RuntimeException e) throws JSONException {
        Log.w(Link.TAG, "Android took no dial: " + e.getClass().getSimpleName());
        return result.put("outcome", "failed").put("reason", "refused by Android");
    }

    private static List<PhoneAccountHandle> simsToDialOver(TelecomManager telecom) {
        List<PhoneAccountHandle> sims = new ArrayList<>();
        for (PhoneAccountHandle handle : telecom.getCallCapablePhoneAccounts()) {
            PhoneAccount account = telecom.getPhoneAccount(handle);
            if (account != null && account.hasCapabilities(PhoneAccount.CAPABILITY_SIM_SUBSCRIPTION)) {
                sims.add(handle);
            }
        }
        PhoneAccountHandle chosen = telecom.getDefaultOutgoingPhoneAccount("tel");
        return sims.contains(chosen) ? Arrays.asList(chosen) : sims;
    }

    private static String refusal(Context context, String number, String request) {
        if (!NUMBER.matcher(number).matches()) {
            return "not a number";
        }
        if (!REQUEST.matcher(request).matches()) {
            return "not a request";
        }
        if (!isDialer(context)) {
            return "no permission";
        }
        try {
            if (context.getSystemService(TelephonyManager.class).isEmergencyNumber(number)) {
                return "emergency number";
            }
        } catch (RuntimeException e) {
            return "cannot check the number";
        }
        return null;
    }

    static JSONObject end(String id, String name) throws JSONException {
        JSONObject result = new JSONObject().put("type", "result").put("id", id);
        synchronized (Store.INSTANCE) {
            Entry entry = LIVE.get(name);
            if (entry == null) {
                return result.put("outcome", "failed").put("reason", "unknown call");
            }
            if (entry.isApps) {
                return result.put("outcome", "failed").put("reason", "call of an app");
            }
            entry.cause = "host";
            hangUp(entry);
            endDue();
        }
        return result.put("outcome", "executed");
    }
}
