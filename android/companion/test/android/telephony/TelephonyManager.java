package android.telephony;

public class TelephonyManager {
    public static final String EMERGENCY = "5550998";

    public boolean isEmergencyNumber(String number) {
        return number.equals(EMERGENCY);
    }
}
