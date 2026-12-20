package puppetroid.companion;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;
import org.json.JSONException;

public final class SentReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        try {
            Store.INSTANCE.sent(intent.getStringExtra("id"), getResultCode(), null);
        } catch (JSONException e) {
            Log.w(Link.TAG, "cannot encode a send outcome: " + e);
        }
    }
}
