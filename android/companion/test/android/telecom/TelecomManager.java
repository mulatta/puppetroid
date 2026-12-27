package android.telecom;

import android.net.Uri;
import android.os.Bundle;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

public class TelecomManager {
    public static final String EXTRA_PHONE_ACCOUNT_HANDLE = "android.telecom.extra.PHONE_ACCOUNT_HANDLE";
    private static final List<PhoneAccountHandle> SIMS =
            Arrays.asList(PhoneAccountHandle.SIM, PhoneAccountHandle.SECOND_SIM);

    public boolean isInManagedCall() {
        Telecom.asked();
        return Telecom.isInCall(true);
    }

    public PhoneAccount getPhoneAccount(PhoneAccountHandle account) {
        Telecom.asked();
        return account == null
                ? null
                : new PhoneAccount(SIMS.contains(account) ? PhoneAccount.CAPABILITY_SIM_SUBSCRIPTION : 0);
    }

    public List<PhoneAccountHandle> getCallCapablePhoneAccounts() {
        Telecom.asked();
        return new ArrayList<>(Telecom.ACCOUNTS);
    }

    public PhoneAccountHandle getDefaultOutgoingPhoneAccount(String scheme) {
        Telecom.asked();
        return Telecom.chosen == null && Telecom.ACCOUNTS.size() == 1 ? Telecom.ACCOUNTS.get(0) : Telecom.chosen;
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
        Telecom.dialedOver = extras == null ? null : (PhoneAccountHandle) extras.get(EXTRA_PHONE_ACCOUNT_HANDLE);
    }
}
