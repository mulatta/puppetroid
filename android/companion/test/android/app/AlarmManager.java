package android.app;

import android.os.Handler;

public class AlarmManager {
    public static final int ELAPSED_REALTIME_WAKEUP = 2;
    public static long late;
    private static OnAlarmListener listener;
    private static long at = Long.MAX_VALUE;

    public interface OnAlarmListener {
        void onAlarm();
    }

    public void set(int type, long time, String tag, OnAlarmListener rings, Handler handler) {
        listener = rings;
        at = time + late;
    }

    public void cancel(OnAlarmListener rings) {
        if (rings == listener) {
            at = Long.MAX_VALUE;
        }
    }

    public static long next() {
        return at;
    }

    public static void ring() {
        at = Long.MAX_VALUE;
        listener.onAlarm();
    }
}
