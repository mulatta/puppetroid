package puppetroid.testapp;

import android.app.Activity;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.view.MotionEvent;
import android.view.View;

public final class City extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(new Map(this));
    }

    private static final class Map extends View {
        private static final int PIN_X = 80;
        private static final int PIN_Y = 160;
        private static final int PIN = 16;
        private static final int PULSE = 1000;

        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

        Map(Context context) {
            super(context);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            canvas.drawColor(Color.WHITE);
            paint.setColor(Color.RED);
            canvas.drawCircle(PIN_X, PIN_Y, PIN, paint);
            paint.setColor(Color.BLUE);
            canvas.drawCircle(getWidth() - 40, getHeight() - 60, 5 + 15f * (SystemClock.uptimeMillis() % PULSE) / PULSE, paint);
            postInvalidateOnAnimation();
        }

        @Override
        public boolean onTouchEvent(MotionEvent event) {
            if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
                boolean pin = Math.hypot(event.getX() - PIN_X, event.getY() - PIN_Y) <= PIN;
                Log.i("PuppetroidTestApp", "city: a touch on " + (pin ? "the pin" : "the map"));
            }
            return true;
        }
    }
}
