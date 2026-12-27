package android.telecom;

import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import java.util.ArrayList;
import java.util.List;

public final class Call {
    public static final int STATE_DIALING = 1;
    public static final int STATE_RINGING = 2;
    public static final int STATE_HOLDING = 3;
    public static final int STATE_ACTIVE = 4;
    public static final int STATE_DISCONNECTED = 7;
    public static final int STATE_SELECT_PHONE_ACCOUNT = 8;
    public static final int STATE_CONNECTING = 9;
    public static final int STATE_DISCONNECTING = 10;
    public static final int STATE_PULLING_CALL = 11;
    public static final int STATE_AUDIO_PROCESSING = 12;

    public abstract static class Callback {
        public void onStateChanged(Call call, int state) {}
    }

    public static final class Details {
        public static final int DIRECTION_INCOMING = 0;
        public static final int DIRECTION_OUTGOING = 1;
        public static final int PROPERTY_SELF_MANAGED = 0x100;
        public Uri handle = Uri.fromParts("tel", "5550333", null);
        public int direction = DIRECTION_OUTGOING;
        public boolean selfManaged;
        public PhoneAccountHandle account = PhoneAccountHandle.SIM;
        public DisconnectCause cause = new DisconnectCause();

        public Uri getHandle() {
            return handle;
        }

        public int getCallDirection() {
            return direction;
        }

        public PhoneAccountHandle getAccountHandle() {
            return account;
        }

        public boolean hasProperty(int property) {
            return property == PROPERTY_SELF_MANAGED && selfManaged;
        }

        public DisconnectCause getDisconnectCause() {
            return cause;
        }
    }

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Details details;
    private final List<Callback> callbacks = new ArrayList<>();
    private final boolean endsAlready;
    public int state = STATE_CONNECTING;
    public int ends;
    public int rejects;

    public Call() {
        details = new Details();
        endsAlready = false;
    }

    Call(Call same) {
        details = same.details;
        state = same.state;
        endsAlready = same.endsAlready || same.ends > 0;
    }

    public void become(int next) {
        state = next;
        for (Callback callback : callbacks) {
            handler.post(() -> callback.onStateChanged(this, next));
        }
    }

    public Details getDetails() {
        return details;
    }

    public int getState() {
        return endsAlready && state != STATE_DISCONNECTED ? STATE_DISCONNECTING : state;
    }

    public void registerCallback(Callback callback) {
        callbacks.add(callback);
    }

    public void unregisterCallback(Callback callback) {
        callbacks.remove(callback);
    }

    public void answer(int videoState) {}

    public void disconnect() {
        ends++;
        Telecom.disconnect(this);
    }

    public void reject(boolean withMessage, String message) {
        rejects++;
        ends++;
        Telecom.disconnect(this);
    }

    public void unhold() {
        become(STATE_ACTIVE);
    }
}
