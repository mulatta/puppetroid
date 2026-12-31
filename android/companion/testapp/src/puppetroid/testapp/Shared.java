package puppetroid.testapp;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.InputStream;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;

public final class Shared extends Activity {
    private static final int CUT = 65536;
    private static final String AGAIN = "again-";

    private LinearLayout conversation;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        conversation = new LinearLayout(this);
        conversation.setOrientation(LinearLayout.VERTICAL);
        setContentView(conversation);
        Intent intent = getIntent();
        String shortcut = intent.getStringExtra(Intent.EXTRA_SHORTCUT_ID);
        List<Uri> uris = new ArrayList<>();
        if (Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction())) {
            uris = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
        } else {
            uris.add(intent.getParcelableExtra(Intent.EXTRA_STREAM));
        }
        List<Uri> given = uris;
        if (shortcut.startsWith(AGAIN)) {
            show(given.get(0).getLastPathSegment() + " of before");
        }
        String kind = shortcut.startsWith(AGAIN) ? shortcut.substring(AGAIN.length()) : shortcut;
        Log.i(Pose.TAG, "share: " + given.size() + " to " + shortcut);
        new Thread(() -> take(shortcut, kind, given)).start();
    }

    @Override
    protected void onStop() {
        super.onStop();
        Log.i(Pose.TAG, "share: left " + getIntent().getStringExtra(Intent.EXTRA_SHORTCUT_ID));
    }

    private void take(String shortcut, String kind, List<Uri> given) {
        if (kind.equals("never-opens")) {
            return;
        }
        if (kind.equals("only-peeks")) {
            peek(given.get(0));
            Log.i(Pose.TAG, "shared: " + shortcut);
            return;
        }
        SystemClock.sleep(1000L * seconds(kind, "opens-after-"));
        StringBuilder text = new StringBuilder(shortcut);
        for (Uri uri : given) {
            text.append('\n').append(described(uri, 1000L * seconds(kind, "reads-for-")));
        }
        Log.i(Pose.TAG, "shared: " + text.toString().replace('\n', ' '));
        if (kind.equals("never-sends")) {
            return;
        }
        runOnUiThread(() -> {
            if (kind.equals("asks-first")) {
                new AlertDialog.Builder(this)
                        .setMessage("보낼까요?")
                        .setPositiveButton("보내기", (dialog, which) -> show(text))
                        .show();
            } else {
                show(text);
            }
        });
    }

    private void show(CharSequence text) {
        TextView shown = new TextView(this);
        shown.setId(getResources().getIdentifier("shown", "id", getPackageName()));
        shown.setText(text);
        conversation.addView(shown);
    }

    private static int seconds(String kind, String prefix) {
        return kind.startsWith(prefix) ? Integer.parseInt(kind.substring(prefix.length())) : 0;
    }

    private void peek(Uri uri) {
        try (InputStream in = getContentResolver().openInputStream(uri)) {
            Log.i(Pose.TAG, "share: peeked " + in.read(new byte[100]));
        } catch (Exception e) {
            Log.w(Pose.TAG, "cannot peek: " + e);
        }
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
