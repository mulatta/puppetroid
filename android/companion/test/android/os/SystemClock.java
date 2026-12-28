package android.os;

public final class SystemClock {
    static long awake = Long.getLong("elapsed", 0);
    static long elapsed = Long.getLong("elapsed", 0);

    public static long elapsedRealtime() {
        return elapsed;
    }
}
