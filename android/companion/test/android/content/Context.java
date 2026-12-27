package android.content;

import android.content.pm.PackageManager;
import android.telecom.Telecom;

public class Context {
    public Context getApplicationContext() {
        return this;
    }

    public int checkSelfPermission(String permission) {
        return Telecom.isDialer ? PackageManager.PERMISSION_GRANTED : PackageManager.PERMISSION_DENIED;
    }

    public <T> T getSystemService(Class<T> type) {
        try {
            return type.getConstructor().newInstance();
        } catch (ReflectiveOperationException e) {
            throw new AssertionError(e);
        }
    }
}
