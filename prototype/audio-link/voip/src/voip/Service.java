package voip;

import android.telecom.Connection;
import android.telecom.ConnectionRequest;
import android.telecom.ConnectionService;
import android.telecom.PhoneAccountHandle;
import android.util.Log;

public final class Service extends ConnectionService {
    static Connection last;

    @Override
    public Connection onCreateIncomingConnection(PhoneAccountHandle account, ConnectionRequest request) {
        last = new Connection() {
            @Override
            public void onCallAudioStateChanged(android.telecom.CallAudioState state) {
                Log.i("voiptest", "route " + state);
            }
        };
        last.setConnectionProperties(Connection.PROPERTY_SELF_MANAGED);
        last.setAudioModeIsVoip(true);
        last.setRinging();
        return last;
    }

    @Override
    public void onCreateIncomingConnectionFailed(PhoneAccountHandle account, ConnectionRequest request) {
        Log.i("voiptest", "refused");
    }
}
