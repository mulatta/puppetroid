package android.os;

public final class Process {
    private static final long STARTED = SystemClock.elapsedRealtime();

    public static long getStartElapsedRealtime() {
        return STARTED;
    }
}
