package android.telecom;

import android.net.Uri;
import android.os.Bundle;

public class TelecomManager {
    public boolean isInManagedCall() {
        Telecom.asked();
        return Telecom.isInCall(true);
    }

    public PhoneAccount getPhoneAccount(PhoneAccountHandle account) {
        Telecom.asked();
        return account == null
                ? null
                : new PhoneAccount(account == PhoneAccountHandle.SIM ? PhoneAccount.CAPABILITY_SIM_SUBSCRIPTION : 0);
    }

    public boolean endCall() {
        Telecom.asked();
        return Telecom.endCall();
    }

    public void placeCall(Uri address, Bundle extras) {
        Telecom.asked();
        if (Telecom.refuses) {
            throw new SecurityException();
        }
    }
}
