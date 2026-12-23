package dialer;

import android.telecom.Call;
import android.telecom.InCallService;
import android.util.Log;

public final class Calls extends InCallService {
    private final Call.Callback changes = new Call.Callback() {
        @Override
        public void onStateChanged(Call call, int state) {
            say(call, named(state));
        }
    };

    @Override
    public void onCallAdded(Call call) {
        call.registerCallback(changes);
        say(call, "added " + named(call.getDetails().getState()));
    }

    @Override
    public void onCallRemoved(Call call) {
        say(call, "removed");
    }

    private static String named(int state) {
        switch (state) {
            case Call.STATE_RINGING:
                return "RINGING";
            case Call.STATE_DIALING:
                return "DIALING";
            case Call.STATE_ACTIVE:
                return "ACTIVE";
            case Call.STATE_HOLDING:
                return "HELD";
            default:
                return "state " + state;
        }
    }

    private static void say(Call call, String what) {
        boolean app = call.getDetails().hasProperty(Call.Details.PROPERTY_SELF_MANAGED);
        Log.i("dialertest", (app ? "app " : "phone ") + System.identityHashCode(call) + " " + what);
    }
}
