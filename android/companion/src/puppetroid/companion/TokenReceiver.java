package puppetroid.companion;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public final class TokenReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        Store.INSTANCE.connect(context.getApplicationContext(), intent, () -> {});
    }
}
