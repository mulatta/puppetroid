package puppetroid.uiautomator;

import android.graphics.Bitmap;
import android.graphics.Rect;
import android.util.Base64;
import java.io.ByteArrayOutputStream;
import java.lang.reflect.Method;

public final class Capture {
    private static final int[] QUALITIES = {80, 60, 40, 20};

    private final boolean secure;
    private final int top;
    private int width;
    private int height;
    private String picture;

    Capture(int longest, int most) throws ReflectiveOperationException {
        Object listener = Class.forName("android.window.ScreenCapture").getMethod("createSyncCaptureListener").invoke(null);
        Object windows = Class.forName("android.view.WindowManagerGlobal").getMethod("getWindowManagerService").invoke(null);
        captureDisplay(windows).invoke(windows, 0, null, listener);
        Object shot = listener.getClass().getMethod("getBuffer").invoke(listener);
        if (shot == null) {
            throw new IllegalStateException("Android gave no screenshot");
        }
        secure = (boolean) shot.getClass().getMethod("containsSecureLayers").invoke(shot);
        Rect insets = new Rect();
        windows.getClass().getMethod("getStableInsets", int.class, Rect.class).invoke(windows, 0, insets);
        top = insets.top;
        if (secure) {
            return;
        }
        Bitmap screen = ((Bitmap) shot.getClass().getMethod("asBitmap").invoke(shot)).copy(Bitmap.Config.ARGB_8888, false);
        Bitmap below = Bitmap.createBitmap(screen, 0, top, screen.getWidth(), screen.getHeight() - top);
        float scale = Math.min(1f, (float) longest / Math.max(below.getWidth(), below.getHeight()));
        width = Math.round(below.getWidth() * scale);
        height = Math.round(below.getHeight() * scale);
        picture = Base64.encodeToString(jpeg(Bitmap.createScaledBitmap(below, width, height, true), most), Base64.NO_WRAP);
    }

    private static Method captureDisplay(Object windows) throws NoSuchMethodException {
        for (Method method : windows.getClass().getMethods()) {
            if (method.getName().equals("captureDisplay")) {
                return method;
            }
        }
        throw new NoSuchMethodException("captureDisplay");
    }

    private static byte[] jpeg(Bitmap picture, int most) {
        for (int quality : QUALITIES) {
            ByteArrayOutputStream jpeg = new ByteArrayOutputStream();
            picture.compress(Bitmap.CompressFormat.JPEG, quality, jpeg);
            if (jpeg.size() <= most) {
                return jpeg.toByteArray();
            }
        }
        throw new IllegalStateException("the picture takes more than " + most + " bytes");
    }

    public boolean getSecure() {
        return secure;
    }

    public int getTop() {
        return top;
    }

    public int getWidth() {
        return width;
    }

    public int getHeight() {
        return height;
    }

    public String getPicture() {
        return picture;
    }
}
