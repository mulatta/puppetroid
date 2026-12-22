package puppetroid.testapp;

import android.app.Activity;
import android.content.Context;
import android.os.Bundle;
import android.util.Log;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.TextView;

public final class Side extends Activity {
    private static final int CELLS = 40;
    private static final int PAGES = 3;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout cells = new LinearLayout(this);
        for (int cell = 1; cell <= CELLS; cell++) {
            TextView text = text("칸 " + cell);
            text.setMinWidth(200);
            cells.addView(text);
        }
        HorizontalScrollView strip = identified(new HorizontalScrollView(this), "strip");
        strip.addView(cells);

        LinearLayout pages = new LinearLayout(this);
        for (int page = 1; page <= PAGES; page++) {
            TextView text = text("쪽 " + page);
            text.setGravity(Gravity.CENTER);
            pages.addView(text, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT));
        }
        Pager pager = identified(new Pager(this), "pager");
        pager.addView(pages, new ViewGroup.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT));

        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.addView(strip);
        column.addView(pager, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 600));
        setContentView(column);
    }

    private TextView text(String value) {
        TextView text = new TextView(this);
        text.setText(value);
        text.setPadding(24, 48, 24, 48);
        return text;
    }

    private <T extends View> T identified(T view, String name) {
        view.setId(getResources().getIdentifier(name, "id", getPackageName()));
        return view;
    }

    private static final class Pager extends HorizontalScrollView {
        private int from;

        Pager(Context context) {
            super(context);
        }

        @Override
        protected void onSizeChanged(int width, int height, int oldWidth, int oldHeight) {
            super.onSizeChanged(width, height, oldWidth, oldHeight);
            ViewGroup pages = (ViewGroup) getChildAt(0);
            post(() -> {
                for (int page = 0; page < pages.getChildCount(); page++) {
                    View shown = pages.getChildAt(page);
                    shown.getLayoutParams().width = width;
                    shown.requestLayout();
                }
            });
        }

        @Override
        public boolean dispatchTouchEvent(MotionEvent event) {
            if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
                from = page();
            }
            return super.dispatchTouchEvent(event);
        }

        @Override
        public boolean onTouchEvent(MotionEvent event) {
            boolean handled = super.onTouchEvent(event);
            int action = event.getActionMasked();
            if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
                int moved = Integer.signum(getScrollX() - from * getWidth());
                int to = Math.max(0, Math.min(from + moved, getChildAt(0).getWidth() / getWidth() - 1));
                Log.i("PuppetroidTestApp", "side: page " + (to + 1));
                smoothScrollTo(to * getWidth(), 0);
            }
            return handled;
        }

        private int page() {
            return Math.round((float) getScrollX() / getWidth());
        }
    }
}
