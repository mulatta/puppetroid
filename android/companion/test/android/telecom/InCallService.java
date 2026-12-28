package android.telecom;

import android.content.Context;
import android.content.Intent;
import java.util.ArrayList;
import java.util.List;

public class InCallService extends Context {
    final class Phone {
        private final List<Call> calls = new ArrayList<>();

        boolean contains(Call call) {
            return calls.contains(call);
        }

        void add(Call call) {
            calls.add(call);
            onCallAdded(call);
            if (call.state == Call.STATE_DISCONNECTED) {
                remove(call);
            }
        }

        void remove(Call call) {
            if (calls.remove(call)) {
                onCallRemoved(call);
            }
        }
    }

    Phone phone = new Phone();

    public void onCallAdded(Call call) {}

    public void onCallRemoved(Call call) {}

    public boolean onUnbind(Intent intent) {
        for (Call call : new ArrayList<>(phone.calls)) {
            Telecom.keep(call);
            call.become(Call.STATE_DISCONNECTED);
            phone.remove(call);
        }
        phone = new Phone();
        return false;
    }
}
