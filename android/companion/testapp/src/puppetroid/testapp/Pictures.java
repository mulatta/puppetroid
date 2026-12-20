package puppetroid.testapp;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;

public final class Pictures extends ContentProvider {
    static Uri uri(String name) {
        return new Uri.Builder()
                .scheme("content")
                .authority("puppetroid.testapp.pictures")
                .appendPath(name)
                .build();
    }

    private static byte[] jpeg(int size) {
        byte[] bytes = new byte[size];
        for (int i = 0; i < size; i++) {
            bytes[i] = (byte) (i * 7 + (i >> 8) * 13);
        }
        byte[] start = {(byte) 0xff, (byte) 0xd8, (byte) 0xff};
        System.arraycopy(start, 0, bytes, 0, Math.min(size, start.length));
        return bytes;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        String name = uri.getLastPathSegment();
        if ("slow".equals(name)) {
            SystemClock.sleep(60000);
        }
        if (name == null || !name.matches("[0-9]+")) {
            throw new FileNotFoundException(name);
        }
        File file = new File(getContext().getCacheDir(), "picture-" + name);
        try {
            File written = File.createTempFile("picture-" + name + "-", null, getContext().getCacheDir());
            try (OutputStream out = new FileOutputStream(written)) {
                out.write(jpeg(Integer.parseInt(name)));
            }
            if (!written.renameTo(file)) {
                throw new IOException("cannot rename " + written);
            }
        } catch (IOException e) {
            throw new FileNotFoundException(e.toString());
        }
        return ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public String getType(Uri uri) {
        return null;
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] arguments, String order) {
        return null;
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        return null;
    }

    @Override
    public int delete(Uri uri, String selection, String[] arguments) {
        return 0;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] arguments) {
        return 0;
    }
}
