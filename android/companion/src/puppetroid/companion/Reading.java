package puppetroid.companion;

import android.os.ProxyFileDescriptorCallback;
import android.system.ErrnoException;
import android.system.OsConstants;
import android.util.Log;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.RandomAccessFile;
import org.json.JSONException;
import org.json.JSONObject;

final class Reading extends ProxyFileDescriptorCallback {
    private final String stream;
    private final Shelf.Whole file;
    private final RandomAccessFile in;

    Reading(String stream, Shelf.Whole file) throws FileNotFoundException {
        this.stream = stream;
        this.file = file;
        in = new RandomAccessFile(file.file, "r");
    }

    @Override
    public long onGetSize() {
        return file.size;
    }

    @Override
    public int onRead(long offset, int size, byte[] data) throws ErrnoException {
        int got;
        try {
            got = file.read(() -> {
                int read = 0;
                in.seek(offset);
                for (int n = 0; n >= 0 && read < size; n = in.read(data, read, size - read)) {
                    read += n;
                }
                return read;
            });
        } catch (IOException e) {
            throw new ErrnoException("read", OsConstants.EIO, e);
        }
        if (file.fetched.completes(offset, offset + got)) {
            tell();
        }
        return got;
    }

    private void tell() {
        try {
            Store.INSTANCE.tell(new JSONObject().put("type", "fetched").put("stream", stream));
        } catch (JSONException e) {
            Log.w(Link.TAG, "cannot encode the end of a file: " + e);
        }
    }

    @Override
    public void onRelease() {
        close();
    }

    void close() {
        try {
            in.close();
        } catch (IOException e) {
            Log.w(Link.TAG, "a file did not close: " + e);
        }
    }
}
