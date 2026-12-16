package puppetroid.testapp;

import android.app.RemoteInput;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.util.Log;

public final class Reply extends BroadcastReceiver {
    static final String KEY = "reply";

    @Override
    public void onReceive(Context context, Intent intent) {
        Bundle results = RemoteInput.getResultsFromIntent(intent);
        Log.i("PuppetroidTestApp", "reply: " + (results == null ? null : results.getCharSequence(KEY)));
    }
}
