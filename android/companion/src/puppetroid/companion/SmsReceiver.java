package puppetroid.companion;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public final class SmsReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        Sms.hint(context.getApplicationContext());
    }
}
