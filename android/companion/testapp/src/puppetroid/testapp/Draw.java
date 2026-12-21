package puppetroid.testapp;

import android.app.Activity;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.MotionEvent;
import android.widget.LinearLayout;
import android.widget.TextView;

public final class Draw extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        Uri link = getIntent().getData();
        int count = number(link, "count", 7);
        int every = number(link, "every", 300);
        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        setContentView(column);
        Log.i("PuppetroidTestApp", "draw: start at " + SystemClock.uptimeMillis());
        Handler handler = new Handler(Looper.getMainLooper());
        for (int line = 1; line <= count; line++) {
            int drawn = line;
            handler.postDelayed(() -> {
                TextView item = new TextView(this);
                item.setText("칸 " + drawn);
                column.addView(item);
                Log.i("PuppetroidTestApp", "draw: line " + drawn + " at " + SystemClock.uptimeMillis());
            }, (long) every * line);
        }
    }

    private static int number(Uri link, String name, int fallback) {
        String value = link == null ? null : link.getQueryParameter(name);
        return value == null ? fallback : Integer.parseInt(value);
    }

    @Override
    public boolean dispatchTouchEvent(MotionEvent event) {
        if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
            Log.i("PuppetroidTestApp", "draw: touch at " + event.getEventTime());
        }
        return super.dispatchTouchEvent(event);
    }
}
