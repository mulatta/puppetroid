package puppetroid.testapp;

import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.widget.LinearLayout;
import android.widget.TextView;

public final class Rows extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        TextView picked = new TextView(this);
        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.addView(row("1개", "우유", picked));
        column.addView(row("1개", "두부", picked));
        column.addView(row("2개", "달걀", picked));
        column.addView(picked);
        setContentView(column);
    }

    private LinearLayout row(String count, String name, TextView picked) {
        LinearLayout row = new LinearLayout(this);
        row.setMinimumHeight(120);
        row.addView(text(count));
        row.addView(text(name));
        row.setOnClickListener(view -> {
            Log.i("PuppetroidTestApp", "rows: picked " + name);
            picked.setText("고른 줄: " + name);
        });
        return row;
    }

    private TextView text(String value) {
        TextView text = new TextView(this);
        text.setText(value);
        text.setPadding(24, 24, 24, 24);
        return text;
    }
}
