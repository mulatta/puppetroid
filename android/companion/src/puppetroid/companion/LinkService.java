package puppetroid.companion;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.os.IBinder;

public final class LinkService extends Service {
    private static final String CHANNEL = "link";

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        getSystemService(NotificationManager.class)
                .createNotificationChannel(
                        new NotificationChannel(CHANNEL, "Link", NotificationManager.IMPORTANCE_MIN));
        startForeground(
                1,
                new Notification.Builder(this, CHANNEL)
                        .setSmallIcon(android.R.drawable.stat_notify_sync_noanim)
                        .setContentTitle("Linked to the host")
                        .build());
        Store.INSTANCE.connect(getApplicationContext(), intent, () -> stopSelf(startId));
        return START_NOT_STICKY;
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
