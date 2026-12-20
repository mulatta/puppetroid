package puppetroid.testapp;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

public final class Intrude extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        context.sendBroadcast(new Intent()
                .setClassName("puppetroid.companion", "puppetroid.companion.TokenReceiver")
                .putExtra("token", intent.getStringExtra("token"))
                .putExtra("address", intent.getStringExtra("address")));
        Log.i("PuppetroidTestApp", "intruder sent");
    }
}
