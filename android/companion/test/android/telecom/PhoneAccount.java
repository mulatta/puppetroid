package android.telecom;

public final class PhoneAccount {
    public static final int CAPABILITY_SIM_SUBSCRIPTION = 4;
    private final int capabilities;

    PhoneAccount(int capabilities) {
        this.capabilities = capabilities;
    }

    public boolean hasCapabilities(int asked) {
        return (capabilities & asked) == asked;
    }
}
