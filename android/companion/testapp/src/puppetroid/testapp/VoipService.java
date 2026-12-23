package puppetroid.testapp;

import android.telecom.Connection;
import android.telecom.ConnectionRequest;
import android.telecom.ConnectionService;
import android.telecom.DisconnectCause;
import android.telecom.PhoneAccountHandle;
import android.telecom.TelecomManager;
import android.util.Log;

public final class VoipService extends ConnectionService {
    static Connection last;

    @Override
    public Connection onCreateIncomingConnection(PhoneAccountHandle account, ConnectionRequest request) {
        boolean managed = account.getId().equals("second");
        last = new Connection() {
            @Override
            public void onAnswer() {
                told("answer");
                setActive();
            }

            @Override
            public void onHold() {
                told("hold");
                setOnHold();
            }

            @Override
            public void onUnhold() {
                told("unhold");
                setActive();
            }

            @Override
            public void onReject() {
                told("reject");
                over(this, DisconnectCause.REJECTED);
            }

            @Override
            public void onDisconnect() {
                told("disconnect");
                over(this, DisconnectCause.LOCAL);
            }
        };
        last.setAddress(request.getAddress(), TelecomManager.PRESENTATION_ALLOWED);
        last.setConnectionCapabilities(Connection.CAPABILITY_HOLD | Connection.CAPABILITY_SUPPORT_HOLD);
        if (!managed) {
            last.setConnectionProperties(Connection.PROPERTY_SELF_MANAGED);
            last.setAudioModeIsVoip(true);
        }
        last.setRinging();
        return last;
    }

    @Override
    public void onCreateIncomingConnectionFailed(PhoneAccountHandle account, ConnectionRequest request) {
        told("refused");
    }

    private static void over(Connection connection, int cause) {
        connection.setDisconnected(new DisconnectCause(cause));
        connection.destroy();
    }

    private static void told(String what) {
        Log.i(Pose.TAG, "voip was told " + what);
    }
}
