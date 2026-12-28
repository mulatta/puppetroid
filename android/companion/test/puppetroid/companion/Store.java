package puppetroid.companion;

import org.json.JSONObject;

final class Store {
    static final Store INSTANCE = new Store();
    Link up;

    boolean tellAhead(JSONObject line) {
        if (up == null) {
            return false;
        }
        up.sendAhead(line);
        return true;
    }
}
