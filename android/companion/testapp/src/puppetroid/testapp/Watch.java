package puppetroid.testapp;

import android.accessibilityservice.AccessibilityService;
import android.content.Intent;
import android.util.Log;
import android.view.accessibility.AccessibilityEvent;

public final class Watch extends AccessibilityService {
    @Override
    protected void onServiceConnected() {
        Log.i("PuppetroidTestApp", "watch: bound");
    }

    @Override
    public boolean onUnbind(Intent intent) {
        Log.i("PuppetroidTestApp", "watch: unbound");
        return super.onUnbind(intent);
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {}

    @Override
    public void onInterrupt() {}
}
