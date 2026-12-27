package puppetroid.companion;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.AudioPlaybackConfiguration;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.telecom.TelecomManager;
import java.util.List;

final class Apps {
    static final long SETTLED_MS = 2000;
    static final boolean TELLS_THE_MODE = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S;
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final Runnable LOOK = Calls::look;
    private static AudioManager audio;
    private static TelecomManager telecom;
    private static String companion;
    private static volatile long phoneCallEnded = -SETTLED_MS;
    private static volatile boolean voice;

    static synchronized void watch(Context context) {
        if (audio != null) {
            return;
        }
        audio = context.getSystemService(AudioManager.class);
        telecom = context.getSystemService(TelecomManager.class);
        companion = context.getPackageName();
        if (TELLS_THE_MODE) {
            audio.addOnModeChangedListener(MAIN::post, mode -> Calls.modeChanged());
        }
        audio.registerAudioPlaybackCallback(
                new AudioManager.AudioPlaybackCallback() {
                    @Override
                    public void onPlaybackConfigChanged(List<AudioPlaybackConfiguration> players) {
                        Calls.look();
                    }
                },
                MAIN);
    }

    static void phoneCallEnded() {
        phoneCallEnded = SystemClock.elapsedRealtime();
    }

    // Android plays a tone of its own as a voice for about a second after a phone call.
    static boolean voicePlays() {
        MAIN.removeCallbacks(LOOK);
        boolean plays = false;
        if (isDialer()) {
            for (AudioPlaybackConfiguration player : audio.getActivePlaybackConfigurations()) {
                plays |= player.getAudioAttributes().getUsage() == AudioAttributes.USAGE_VOICE_COMMUNICATION;
            }
        }
        long left = phoneCallEnded + SETTLED_MS - SystemClock.elapsedRealtime();
        if (plays && !voice && left > 0) {
            MAIN.postDelayed(LOOK, left);
        } else {
            voice = plays;
        }
        return voice;
    }

    static boolean voice() {
        return voice;
    }

    static boolean modeIsOfAnApp() {
        return isDialer() && audio.getMode() == AudioManager.MODE_IN_COMMUNICATION;
    }

    private static boolean isDialer() {
        return audio != null && companion.equals(telecom.getDefaultDialerPackage());
    }
}
