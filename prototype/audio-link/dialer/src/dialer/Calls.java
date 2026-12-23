package dialer;

import android.media.AudioManager;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.telecom.Call;
import android.telecom.InCallService;
import android.util.Log;

public final class Calls extends InCallService {
    static final long SETTLED = 2000;
    static boolean resumes = true;
    static long ended;
    private static Calls bound;

    private final Handler later = new Handler(Looper.getMainLooper());
    private final Runnable resume = () -> {
        Call held = getCalls().get(0);
        Log.i("dialertest", "mode " + getSystemService(AudioManager.class).getMode());
        say(held, "unhold");
        held.unhold();
    };
    private boolean listedAnother;

    private final Call.Callback changes = new Call.Callback() {
        @Override
        public void onStateChanged(Call call, int state) {
            say(call, named(state));
            look();
        }
    };

    static void changed() {
        if (bound != null) {
            bound.look();
        }
    }

    @Override
    public void onCallAdded(Call call) {
        bound = this;
        call.registerCallback(changes);
        say(call, "added " + named(call.getDetails().getState()));
        look();
    }

    @Override
    public void onCallRemoved(Call call) {
        say(call, "removed");
        if (!call.getDetails().hasProperty(Call.Details.PROPERTY_SELF_MANAGED)) {
            ended = SystemClock.elapsedRealtime();
        }
        look();
    }

    private void look() {
        later.removeCallbacks(resume);
        boolean holds = false;
        boolean another = false;
        for (Call call : getCalls()) {
            holds |= call.getState() == Call.STATE_HOLDING;
            another |= call.getState() == Call.STATE_ACTIVE || call.getState() == Call.STATE_DIALING;
        }
        listedAnother = holds && (another || listedAnother);
        if (resumes && listedAnother && getCalls().size() == 1 && !Ears.talks) {
            later.postDelayed(resume, SETTLED);
        }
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
