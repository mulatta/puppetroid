package puppetroid.uiautomator;

import android.graphics.Rect;
import android.view.accessibility.AccessibilityWindowInfo;
import com.github.uiautomator2.stub.DeviceInfo;
import java.util.ArrayList;
import java.util.List;
import uiautomator.InstrumentShellWrapper;

public final class Front {
    private final DeviceInfo device = DeviceInfo.getDeviceInfo();
    private final List<String> windows = new ArrayList<>();

    Front() {
        for (AccessibilityWindowInfo window : InstrumentShellWrapper.getInstance().getUiAutomation().getWindows()) {
            Rect bounds = new Rect();
            window.getBoundsInScreen(bounds);
            // Android numbers the windows anew each time that the server starts.
            windows.add(window.getType() + " " + bounds.flattenToString() + " " + window.getTitle());
        }
    }

    public String getPackage() {
        return device.getCurrentPackageName();
    }

    public int getWidth() {
        return device.getDisplayWidth();
    }

    public int getHeight() {
        return device.getDisplayHeight();
    }

    public int getRotation() {
        return device.getDisplayRotation();
    }

    public List<String> getWindows() {
        return windows;
    }
}
