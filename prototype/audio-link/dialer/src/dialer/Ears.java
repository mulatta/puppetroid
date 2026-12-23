package dialer;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.AudioPlaybackConfiguration;
import android.os.IBinder;
import android.util.Log;
import java.util.List;

public final class Ears extends Service {
    private boolean talks;

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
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
                boolean now = false;
                for (AudioPlaybackConfiguration player : players) {
                    now |= player.getAudioAttributes().getUsage() == AudioAttributes.USAGE_VOICE_COMMUNICATION;
                }
                if (now != talks) {
                    talks = now;
                    Log.i("dialertest", now ? "a voice plays" : "no voice plays");
                }
            }
        }, null);
        return START_NOT_STICKY;
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
