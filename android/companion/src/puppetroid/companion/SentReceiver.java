package puppetroid.companion;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;
import org.json.JSONException;

public final class SentReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        String id = intent.getStringExtra("id");
        try {
            Store.INSTANCE.sent(
                    id,
                    intent.getBooleanExtra("mms", false)
                            ? Mms.outcome(context, id, getResultCode(), intent)
                            : Sms.outcome(id, getResultCode()));
        } catch (JSONException e) {
            Log.w(Link.TAG, "cannot encode a send outcome: " + e);
        }
    }
}
