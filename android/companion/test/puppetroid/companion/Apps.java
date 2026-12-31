package puppetroid.companion;

import android.content.Context;
import android.os.SystemClock;
import android.telecom.Telecom;

final class Apps {
    static final long SETTLED_MS = 2000;
    static final boolean TELLS_THE_MODE = true;
    static boolean plays;
    private static long ended = -SETTLED_MS;

    static void watch(Context context) {}

    static void phoneCallEnded() {
        ended = SystemClock.elapsedRealtime();
    }

    static boolean voicePlays() {
        Telecom.whenAsked.run();
        return plays && SystemClock.elapsedRealtime() - ended >= SETTLED_MS;
    }

    static boolean voice() {
        return false;
    }

    static boolean modeIsOfAnApp() {
        Telecom.whenAsked.run();
        return false;
    }
}
