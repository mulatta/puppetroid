package puppetroid.companion;

import android.content.Context;
import android.net.Uri;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.WeakHashMap;
import java.util.concurrent.ConcurrentHashMap;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

final class Shelf {
    private static final Map<String, Whole> WHOLE = new ConcurrentHashMap<>();
    private static final Map<Whole, String> OFFERED = new WeakHashMap<>();

    static final class Whole {
        final File file;
        final long size;
        final Fetched fetched;
        volatile String name;
        volatile String mime;
        private boolean withdrawn;

        Whole(File file, long size) {
            this.file = file;
            this.size = size;
            fetched = new Fetched(size);
        }

        synchronized int read(Reads from) throws IOException {
            if (withdrawn) {
                throw new IOException("the file was withdrawn");
            }
            return from.read();
        }

        private synchronized void withdraw() {
            withdrawn = true;
        }
    }

    interface Reads {
        int read() throws IOException;
    }

    interface Starts {
        JSONObject start() throws JSONException;
    }

    private static final class Arriving {
        final File file;
        final MessageDigest digest;

        Arriving(File file, MessageDigest digest) {
            this.file = file;
            this.digest = digest;
        }
    }

    private final Map<String, Arriving> arriving = new HashMap<>();
    private final Set<String> whole = new HashSet<>();
    private boolean closed;

    synchronized JSONObject put(Context context, String id, String stream, byte[] data, boolean last)
            throws JSONException {
        if (whole.contains(stream)) {
            throw new JSONException("stream " + stream + " has ended");
        }
        JSONObject stored = new JSONObject().put("type", "stored").put("id", id);
        try {
            Arriving file = opened(context, stream);
            try (OutputStream out = new FileOutputStream(file.file, true)) {
                out.write(data);
            }
            file.digest.update(data);
            if (!last) {
                return null;
            }
            long size = file.file.length();
            arriving.remove(stream);
            whole.add(stream);
            WHOLE.put(stream, new Whole(file.file, size));
            return stored.put("size", size).put("sha256", Media.hex(file.digest));
        } catch (IOException | NoSuchAlgorithmException e) {
            return last ? stored.put("reason", e.getClass().getSimpleName()) : null;
        }
    }

    private Arriving opened(Context context, String stream) throws IOException, NoSuchAlgorithmException {
        if (closed) {
            throw new IOException("the link closed");
        }
        Arriving file = arriving.get(stream);
        if (file == null) {
            File directory = directory(context);
            directory.mkdirs();
            file = new Arriving(new File(directory, stream), MessageDigest.getInstance("SHA-256"));
            arriving.put(stream, file);
        }
        return file;
    }

    synchronized void clear(Collection<String> streams) {
        for (String stream : streams) {
            Arriving file = arriving.remove(stream);
            if (file != null) {
                file.file.delete();
            }
            if (whole.remove(stream)) {
                WHOLE.remove(stream).file.delete();
            }
        }
    }

    synchronized void close() {
        closed = true;
        clear(List.copyOf(arriving.keySet()));
        clear(List.copyOf(whole));
    }

    static JSONObject sharing(Starts share) throws JSONException {
        synchronized (OFFERED) {
            return share.start();
        }
    }

    JSONObject withdraw(String id) throws JSONException {
        Set<String> streams = new HashSet<>();
        synchronized (OFFERED) {
            for (Map.Entry<Whole, String> offered : OFFERED.entrySet()) {
                offered.getKey().withdraw();
                streams.add(offered.getValue());
            }
            OFFERED.clear();
        }
        clear(streams);
        return new JSONObject().put("type", "withdrawn").put("id", id).put("streams", new JSONArray(streams));
    }

    static Whole whole(String stream) {
        Whole file = stream == null ? null : WHOLE.get(stream);
        return file == null || file.file.length() != file.size ? null : file;
    }

    static Uri offer(String stream, String name, String mime) {
        Whole file = whole(stream);
        if (file == null) {
            return null;
        }
        file.name = name;
        file.mime = mime;
        OFFERED.put(file, stream);
        return Files.uri(stream, name);
    }

    static File directory(Context context) {
        return new File(context.getCacheDir(), "files");
    }
}
