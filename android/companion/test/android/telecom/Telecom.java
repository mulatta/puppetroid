package android.telecom;

import android.os.Handler;
import android.os.Looper;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

public final class Telecom {
    private static final List<Integer> ONGOING = Arrays.asList(
            Call.STATE_SELECT_PHONE_ACCOUNT,
            Call.STATE_DIALING,
            Call.STATE_PULLING_CALL,
            Call.STATE_ACTIVE,
            Call.STATE_HOLDING,
            Call.STATE_RINGING);
    private static final List<List<Integer>> FOREGROUND = Arrays.asList(
            Arrays.asList(Call.STATE_CONNECTING),
            Arrays.asList(Call.STATE_ACTIVE, Call.STATE_DIALING, Call.STATE_PULLING_CALL),
            Arrays.asList(Call.STATE_RINGING),
            Arrays.asList(Call.STATE_HOLDING));
    public static final List<Call> CALLS = new ArrayList<>();
    public static final List<Call> AT_THE_MODEM = new ArrayList<>();
    public static final List<PhoneAccountHandle> ACCOUNTS = new ArrayList<>(Arrays.asList(PhoneAccountHandle.SIM));
    public static PhoneAccountHandle chosen;
    public static PhoneAccountHandle dialedOver;
    public static InCallService service;
    public static boolean refuses;
    public static boolean obeys = true;
    public static boolean isDialer = true;
    public static boolean mayEnd = true;
    public static Runnable whenAsked = () -> {};
    private static final Handler HANDLER = new Handler(Looper.getMainLooper());

    public static void add(Call call) {
        CALLS.add(call);
        if (service != null) {
            service.phone.add(call);
        }
    }

    public static void become(Call call, int state) {
        if (state != Call.STATE_CONNECTING && state != Call.STATE_DISCONNECTED) {
            AT_THE_MODEM.add(call);
        }
        if (service != null && service.phone.contains(call)) {
            call.become(state);
        } else {
            call.state = state;
        }
        if (state == Call.STATE_DISCONNECTED) {
            AT_THE_MODEM.removeIf(at -> at == call);
            drop(call);
        }
    }

    static void keep(Call call) {
        Call same = new Call(call);
        CALLS.replaceAll(kept -> kept == call ? same : kept);
        AT_THE_MODEM.replaceAll(kept -> kept == call ? same : kept);
    }

    public static void giveBack() {
        for (Call call : new ArrayList<>(CALLS)) {
            service.phone.add(call);
        }
    }

    private static void drop(Call call) {
        CALLS.remove(call);
        if (service != null) {
            service.phone.remove(call);
        }
    }

    static void disconnect(Call call) {
        HANDLER.post(() -> disconnected(call));
    }

    private static void disconnected(Call call) {
        if (!CALLS.contains(call)) {
            return;
        }
        if (call.state == Call.STATE_CONNECTING) {
            AT_THE_MODEM.add(call);
            call.become(Call.STATE_DISCONNECTED);
            drop(call);
        } else if (obeys) {
            become(call, Call.STATE_DISCONNECTED);
        }
    }

    static void asked() {
        whenAsked.run();
    }

    static boolean isInCall(boolean managedOnly) {
        if (!isDialer) {
            throw new SecurityException();
        }
        return CALLS.stream()
                .anyMatch(call -> ONGOING.contains(call.state)
                        && !(managedOnly && call.getDetails().selfManaged));
    }

    static boolean endCall() {
        if (!mayEnd) {
            throw new SecurityException();
        }
        for (List<Integer> states : FOREGROUND) {
            for (Call call : CALLS) {
                if (states.contains(call.state)) {
                    if (call.getDetails().selfManaged) {
                        return false;
                    }
                    call.ends++;
                    disconnect(call);
                    return true;
                }
            }
        }
        return false;
    }
}
