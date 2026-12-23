package dialer;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.AudioPlaybackConfiguration;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import java.util.List;

public final class Ears extends Service {
    static boolean talks;

    private final Handler later = new Handler(Looper.getMainLooper());
    private final Runnable listen = this::hear;
    private boolean plays;

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        Calls.resumes = intent.getBooleanExtra("resumes", true);
        if (id > 1) {
            return START_NOT_STICKY;
        }
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel("ears", "ears", NotificationManager.IMPORTANCE_LOW));
        startForeground(1, new Notification.Builder(this, "ears")
                .setSmallIcon(android.R.drawable.ic_menu_call).build());
        AudioManager audio = getSystemService(AudioManager.class);
        Log.i("dialertest", "mode " + audio.getMode());
        audio.addOnModeChangedListener(getMainExecutor(), mode -> Log.i("dialertest", "mode " + mode));
        audio.registerAudioPlaybackCallback(new AudioManager.AudioPlaybackCallback() {
            @Override
            public void onPlaybackConfigChanged(List<AudioPlaybackConfiguration> players) {
                hear();
            }
        }, null);
        return START_NOT_STICKY;
    }

    private void hear() {
        boolean now = false;
        for (AudioPlaybackConfiguration player : getSystemService(AudioManager.class).getActivePlaybackConfigurations()) {
            now |= player.getAudioAttributes().getUsage() == AudioAttributes.USAGE_VOICE_COMMUNICATION;
        }
        if (now != plays) {
            plays = now;
            Log.i("dialertest", now ? "a voice plays" : "no voice plays");
        }
        later.removeCallbacks(listen);
        long left = Calls.ended + Calls.SETTLED - SystemClock.elapsedRealtime();
        if (now && !talks && Calls.ended > 0 && left > 0) {
            later.postDelayed(listen, left);
        } else if (now != talks) {
            talks = now;
            Log.i("dialertest", now ? "it is an app's" : "no app talks");
            Calls.changed();
        }
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
