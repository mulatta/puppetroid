package android.telecom;

public final class DisconnectCause {
    public static final int UNKNOWN = 0;
    public static final int REMOTE = 3;
    public static final int MISSED = 5;

    public int getCode() {
        return UNKNOWN;
    }
}
