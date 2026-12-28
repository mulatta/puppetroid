package puppetroid.companion;

import java.util.ArrayList;
import java.util.List;
import org.json.JSONObject;

final class Link {
    static final String TAG = "puppetroid";
    final List<JSONObject> sent = new ArrayList<>();
    boolean isUp = true;

    boolean isUp() {
        return isUp;
    }

    void sendAhead(JSONObject message) {
        sent.add(message);
    }
}
