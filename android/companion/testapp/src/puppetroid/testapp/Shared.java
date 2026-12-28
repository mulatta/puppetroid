package puppetroid.testapp;

import android.app.Activity;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.widget.TextView;
import java.io.InputStream;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;

public final class Shared extends Activity {
    private static final int CUT = 65536;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        TextView shown = new TextView(this);
        shown.setId(getResources().getIdentifier("shown", "id", getPackageName()));
        setContentView(shown);
        Intent intent = getIntent();
        String shortcut = intent.getStringExtra(Intent.EXTRA_SHORTCUT_ID);
        List<Uri> uris = new ArrayList<>();
        if (Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction())) {
            uris = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
        } else {
            uris.add(intent.getParcelableExtra(Intent.EXTRA_STREAM));
        }
        List<Uri> given = uris;
        Log.i(Pose.TAG, "share: " + given.size() + " to " + shortcut);
        new Thread(() -> {
                    SystemClock.sleep(1000L * seconds(shortcut, "opens-after-"));
                    StringBuilder text = new StringBuilder(shortcut);
                    for (Uri uri : given) {
                        text.append('\n').append(described(uri, 1000L * seconds(shortcut, "reads-for-")));
                    }
                    Log.i(Pose.TAG, "shared: " + text.toString().replace('\n', ' '));
                    runOnUiThread(() -> shown.setText(text));
                })
                .start();
    }

    private static int seconds(String shortcut, String kind) {
        return shortcut.startsWith(kind) ? Integer.parseInt(shortcut.substring(kind.length())) : 0;
    }

    private String described(Uri uri, long pause) {
        try (InputStream in = getContentResolver().openInputStream(uri);
                Cursor cursor = getContentResolver().query(uri, null, null, null, null)) {
            cursor.moveToFirst();
            String name = cursor.getString(0) + " " + cursor.getLong(1);
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] bytes = new byte[CUT];
            Log.i(Pose.TAG, "share: opened");
            for (int n = in.read(bytes); n >= 0; n = in.read(bytes)) {
                digest.update(bytes, 0, n);
                SystemClock.sleep(pause);
                pause = 0;
            }
            StringBuilder hex = new StringBuilder();
            for (byte b : digest.digest()) {
                hex.append(String.format("%02x", b));
            }
            return name + " " + getContentResolver().getType(uri) + " " + hex;
        } catch (Exception e) {
            return e.getClass().getSimpleName();
        }
    }
}
