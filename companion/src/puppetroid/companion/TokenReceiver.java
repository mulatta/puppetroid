package puppetroid.companion;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

public final class TokenReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        String token = intent.getStringExtra("token");
        String address = intent.getStringExtra("address");
        if (token == null || address == null) {
            Log.w(Link.TAG, "token broadcast without token or address");
            return;
        }
        Store.INSTANCE.connect(context.getApplicationContext(), token, address);
    }
}
