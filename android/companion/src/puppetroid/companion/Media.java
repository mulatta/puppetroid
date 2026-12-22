package puppetroid.companion;

import android.content.ContentResolver;
import android.content.Context;
import android.content.res.AssetFileDescriptor;
import android.net.Uri;
import android.os.SystemClock;
import android.util.Base64;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.List;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.JSONException;
import org.json.JSONObject;

final class Media {
    static final int PIECE = 180000;
    static final long READ_TIMEOUT_MS = 10000;
    private static final int MAX_URI = 1024;

    final JSONObject description;
    final File file;
    final long size;
    private final String id;
    private final String sha256;

    private Media(JSONObject description, String id, File file, long size, String sha256) {
        this.description = description;
        this.id = id;
        this.file = file;
        this.size = size;
        this.sha256 = sha256;
    }

    private static final class TooLarge extends IOException {}

    static JSONObject read(Context context, Uri uri, String mime, long deadline, List<Media> kept)
            throws JSONException {
        String address = uri.toString();
        JSONObject description = new JSONObject()
                .put("uri", address.length() > MAX_URI ? JSONObject.NULL : address)
                .put("mime", mime == null ? JSONObject.NULL : mime);
        if (!ContentResolver.SCHEME_CONTENT.equals(uri.getScheme())) {
            return failed(description, "unreadable", "not a content URI");
        }
        long wait = deadline - SystemClock.elapsedRealtime();
        if (wait <= 0) {
            return failed(description, "unreadable", "timeout");
        }
        String id = Store.INSTANCE.nextMedia();
        File file = Store.INSTANCE.file(context, id);
        long limit = Store.INSTANCE.maxFile();
        AtomicBoolean abandoned = new AtomicBoolean();
        FutureTask<String> copy = new FutureTask<>(() -> copy(context, uri, file, limit, abandoned));
        new Thread(copy, "media-read").start();
        try {
            String sha256 = copy.get(wait, TimeUnit.MILLISECONDS);
            long size = file.length();
            kept.add(new Media(description, id, file, size, sha256));
            return description.put("state", "ready").put("id", id).put("size", size).put("sha256", sha256);
        } catch (TimeoutException | InterruptedException e) {
            abandoned.set(true);
            file.delete();
            return failed(description, "unreadable", "timeout");
        } catch (ExecutionException e) {
            if (e.getCause() instanceof TooLarge) {
                return failed(description, "too_large", null);
            }
            return failed(description, "unreadable", e.getCause().getClass().getSimpleName());
        }
    }

    private static JSONObject failed(JSONObject description, String reason, String detail) throws JSONException {
        description.put("state", "failed").put("reason", reason);
        if (detail != null) {
            description.put("detail", detail);
        }
        return description;
    }

    private static String copy(Context context, Uri uri, File file, long limit, AtomicBoolean abandoned)
            throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        boolean whole = false;
        try (AssetFileDescriptor source = context.getContentResolver().openAssetFileDescriptor(uri, "r")) {
            if (source == null) {
                throw new FileNotFoundException();
            }
            try (InputStream in = source.createInputStream();
                    OutputStream out = new FileOutputStream(file)) {
                byte[] buffer = new byte[65536];
                long size = 0;
                for (int n = in.read(buffer); n >= 0; n = in.read(buffer)) {
                    size += n;
                    if (size > limit) {
                        throw new TooLarge();
                    }
                    if (abandoned.get()) {
                        throw new IOException("abandoned");
                    }
                    digest.update(buffer, 0, n);
                    out.write(buffer, 0, n);
                }
            }
            whole = !abandoned.get();
        } finally {
            if (!whole) {
                file.delete();
            }
        }
        return hex(digest);
    }

    private static String hex(MessageDigest digest) {
        StringBuilder hex = new StringBuilder();
        for (byte b : digest.digest()) {
            hex.append(String.format("%02x", b));
        }
        return hex.toString();
    }

    void drop() throws JSONException {
        file.delete();
        description.remove("id");
        description.remove("size");
        description.remove("sha256");
        description.put("state", "failed").put("reason", "dropped");
    }

    void write(OutputStream out) throws IOException {
        try (InputStream in = new FileInputStream(file)) {
            byte[] buffer = new byte[PIECE];
            int filled;
            do {
                filled = 0;
                for (int n = 0; n >= 0 && filled < PIECE; n = in.read(buffer, filled, PIECE - filled)) {
                    filled += n;
                }
                out.write(piece(id, buffer, filled, filled < PIECE ? sha256 : null));
            } while (filled == PIECE);
        } catch (FileNotFoundException deletedSinceQueued) {
        }
    }

    static byte[] onlyPiece(String stream, byte[] data) throws NoSuchAlgorithmException {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        digest.update(data);
        return piece(stream, data, data.length, hex(digest));
    }

    private static byte[] piece(String stream, byte[] data, int length, String sha256) {
        StringBuilder line = new StringBuilder(PIECE * 4 / 3 + 256)
                .append("{\"type\":\"piece\",\"stream\":")
                .append(JSONObject.quote(stream))
                .append(",\"data\":\"")
                .append(Base64.encodeToString(data, 0, length, Base64.NO_WRAP))
                .append('"');
        if (sha256 != null) {
            line.append(",\"last\":true,\"sha256\":\"").append(sha256).append('"');
        }
        return line.append("}\n").toString().getBytes(StandardCharsets.US_ASCII);
    }
}
