package puppetroid.companion;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.os.PowerManager;
import android.util.Log;
import java.util.ArrayList;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

public final class Share extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        String id = getIntent().getStringExtra("id");
        try {
            Store.INSTANCE.tell(shared(id, new JSONObject(getIntent().getStringExtra("share"))));
        } catch (JSONException | NullPointerException e) {
            Log.w(Link.TAG, "started with no share: " + e);
        }
        finish();
    }

    private JSONObject shared(String id, JSONObject share) throws JSONException {
        if (getSystemService(KeyguardManager.class).isKeyguardLocked()) {
            return failed(id, "locked");
        }
        if (!getSystemService(PowerManager.class).isInteractive()) {
            return failed(id, "asleep");
        }
        return Shelf.sharing(() -> started(id, share));
    }

    private JSONObject started(String id, JSONObject share) throws JSONException {
        JSONArray files = share.getJSONArray("files");
        ArrayList<Uri> uris = new ArrayList<>();
        for (int i = 0; i < files.length(); i++) {
            JSONObject file = files.getJSONObject(i);
            Uri uri = Shelf.offer(file.getString("stream"), file.getString("name"), file.getString("mime"));
            if (uri == null) {
                return failed(id, "lost");
            }
            uris.add(uri);
        }
        Intent send = new Intent(uris.size() == 1 ? Intent.ACTION_SEND : Intent.ACTION_SEND_MULTIPLE)
                .setComponent(ComponentName.unflattenFromString(share.getString("component")))
                .setType(share.getString("mime"))
                .putExtra(Intent.EXTRA_SHORTCUT_ID, share.getString("shortcut"))
                // Android starts nothing for an intent that differs from the first one of the task in its extras alone.
                .setIdentifier(id)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_GRANT_READ_URI_PERMISSION);
        if (uris.size() == 1) {
            send.putExtra(Intent.EXTRA_STREAM, uris.get(0));
        } else {
            send.putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris);
        }
        try {
            startActivity(send);
        } catch (ActivityNotFoundException | SecurityException e) {
            return failed(id, "rejected").put("detail", e.getClass().getSimpleName());
        }
        return answer(id, "executed");
    }

    private static JSONObject answer(String id, String outcome) throws JSONException {
        return new JSONObject().put("type", "shared").put("id", id).put("outcome", outcome);
    }

    private static JSONObject failed(String id, String reason) throws JSONException {
        return answer(id, "failed").put("reason", reason);
    }
}
