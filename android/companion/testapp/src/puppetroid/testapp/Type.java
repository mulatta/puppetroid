package puppetroid.testapp;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.os.SystemClock;
import android.text.Editable;
import android.text.TextWatcher;
import android.util.Log;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

public final class Type extends Activity implements TextWatcher {
    private static final int LINES = 100;
    private static final int BUSY_MS = 800;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        EditText field = identified(new EditText(this), "field");
        field.addTextChangedListener(this);
        TextView shown = identified(new TextView(this), "shown");
        if (getIntent().getData() != null) {
            shown.setText(getIntent().getDataString());
        }
        Button send = identified(new Button(this), "send");
        send.setText("보내기");
        send.setOnClickListener(view -> {
            Log.i("PuppetroidTestApp", "sent: " + field.getText());
            shown.setText(field.getText());
        });
        Button toast = identified(new Button(this), "toast");
        toast.setText("알리기");
        toast.setOnClickListener(view -> Toast.makeText(this, "자리가 찼습니다", Toast.LENGTH_SHORT).show());
        TextView picked = identified(new TextView(this), "picked");
        Button closed = new Button(this);
        closed.setText("닫힘");
        closed.setEnabled(false);
        Button later = new Button(this);
        later.setText("나중에");
        later.setOnClickListener(view -> shown.postDelayed(() -> shown.setText("늦게 옴"), 1500));
        View gap = new View(this);
        TextView end = new TextView(this);
        end.setText("끝");

        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.addView(field);
        column.addView(send);
        column.addView(shown);
        column.addView(toast);
        column.addView(row("first", "첫째 줄", picked));
        column.addView(row("second", "둘째 줄", picked));
        column.addView(picked);
        column.addView(closed);
        column.addView(later);
        column.addView(gap);
        column.addView(end);
        for (int line = 1; line <= LINES; line++) {
            TextView item = new TextView(this);
            item.setText("줄 " + line);
            item.setMinHeight(48);
            column.addView(item);
        }
        ScrollView scroll = new ScrollView(this);
        scroll.addView(column);
        setContentView(scroll);
        scroll.post(() -> {
            gap.getLayoutParams().height = Math.max(0, scroll.getHeight() - gap.getTop());
            gap.requestLayout();
        });
        if (getIntent().getData() != null && "notice".equals(getIntent().getData().getHost())) {
            AlertDialog notice = new AlertDialog.Builder(this).setMessage("새 소식이 있습니다").setPositiveButton("닫기", null).show();
            if ("/busy".equals(getIntent().getData().getPath())) {
                notice.getButton(AlertDialog.BUTTON_POSITIVE).setOnTouchListener((view, event) -> {
                    if (event.getActionMasked() == MotionEvent.ACTION_UP) {
                        view.post(() -> SystemClock.sleep(BUSY_MS));
                    }
                    return false;
                });
            }
        }
    }

    private LinearLayout row(String name, String description, TextView picked) {
        Button pick = new Button(this);
        pick.setText("고르기");
        pick.setOnClickListener(view -> picked.setText(name));
        pick.setOnLongClickListener(view -> {
            picked.setText(name + " long");
            return true;
        });
        LinearLayout row = identified(new LinearLayout(this), name);
        row.setContentDescription(description);
        row.addView(pick);
        row.addView(new EditText(this), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        return row;
    }

    private <T extends View> T identified(T view, String name) {
        view.setId(getResources().getIdentifier(name, "id", getPackageName()));
        return view;
    }

    @Override
    public boolean dispatchTouchEvent(MotionEvent event) {
        if (event.getActionMasked() != MotionEvent.ACTION_MOVE) {
            String action = MotionEvent.actionToString(event.getActionMasked());
            Log.i("PuppetroidTestApp", "touch: " + action + " " + event.getRawX() + "," + event.getRawY());
        }
        return super.dispatchTouchEvent(event);
    }

    @Override
    public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        Log.i("PuppetroidTestApp", "window focus: " + focused);
    }

    @Override
    public void beforeTextChanged(CharSequence text, int start, int count, int after) {}

    @Override
    public void onTextChanged(CharSequence text, int start, int before, int count) {}

    @Override
    public void afterTextChanged(Editable text) {
        Log.i("PuppetroidTestApp", "typed: " + text);
    }
}
