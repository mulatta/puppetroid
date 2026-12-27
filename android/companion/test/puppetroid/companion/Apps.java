package puppetroid.companion;

import android.content.Context;
import android.telecom.Telecom;

final class Apps {
    static final long SETTLED_MS = 2000;
    static final boolean TELLS_THE_MODE = true;

    static void watch(Context context) {}

    static void phoneCallEnded() {}

    static boolean voicePlays() {
        Telecom.whenAsked.run();
        return false;
    }

    static boolean voice() {
        return false;
    }

    static boolean modeIsOfAnApp() {
        Telecom.whenAsked.run();
        return false;
    }
}
