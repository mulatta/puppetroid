package puppetroid.companion;

import android.app.admin.DevicePolicyManager;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

public final class DeactivateReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        context.getSystemService(DevicePolicyManager.class)
                .removeActiveAdmin(new ComponentName(context, Admin.class));
        Log.i(Link.TAG, "admin removal requested");
    }
}
