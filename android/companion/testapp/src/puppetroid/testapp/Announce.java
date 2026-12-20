package puppetroid.testapp;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.SystemClock;
import android.util.Log;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityManager;

public final class Announce extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        AccessibilityManager manager = context.getSystemService(AccessibilityManager.class);
        long end = SystemClock.elapsedRealtime() + 1000L * intent.getIntExtra("seconds", 0);
        PendingResult result = goAsync();
        new Thread(() -> {
                    Log.i("PuppetroidTestApp", "announcing");
                    int sent = 0;
                    while (SystemClock.elapsedRealtime() < end) {
                        if (manager.isEnabled()) {
                            AccessibilityEvent event =
                                    AccessibilityEvent.obtain(AccessibilityEvent.TYPE_NOTIFICATION_STATE_CHANGED);
                            event.setPackageName(context.getPackageName());
                            manager.sendAccessibilityEvent(event);
                            sent++;
                        }
                        SystemClock.sleep(1);
                    }
                    Log.i("PuppetroidTestApp", "announced " + sent);
                    result.finish();
                })
                .start();
    }
}
