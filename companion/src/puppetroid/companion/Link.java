package puppetroid.companion;

import android.content.Context;
import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.util.Log;
import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.LinkedBlockingQueue;
import org.json.JSONException;
import org.json.JSONObject;

final class Link {
    static final String TAG = "puppetroid";
    static final int MAX_LINE = 262144;
    private static final Outgoing END = out -> {};

    enum State { CONNECTING, UP, IDLE }

    private interface Outgoing {
        void write(OutputStream out) throws IOException;
    }

    final String token;
    private final Store store;
    private final String address;
    private final LinkedBlockingQueue<Outgoing> outbox = new LinkedBlockingQueue<>();
    private volatile State state = State.CONNECTING;
    private Closeable socket;

    Link(Store store, String token, String address) {
        this.store = store;
        this.token = token;
        this.address = address;
    }

    void start() {
        new Thread(this::run, "link").start();
    }

    boolean isUp() {
        return state == State.UP;
    }

    void up() {
        state = State.UP;
    }

    void send(JSONObject message) {
        byte[] line = (message.toString() + "\n").getBytes(StandardCharsets.UTF_8);
        if (line.length > MAX_LINE) {
            Log.w(TAG, "dropping a line of " + line.length + " bytes");
            return;
        }
        outbox.add(out -> out.write(line));
    }

    void send(Media media) {
        outbox.add(media::write);
    }

    void close() {
        Closeable current;
        synchronized (this) {
            state = State.IDLE;
            current = socket;
        }
        outbox.add(END);
        if (current != null) {
            try {
                current.close();
            } catch (IOException ignored) {
            }
        }
    }

    private void run() {
        try {
            InputStream in;
            OutputStream out;
            if (address.startsWith("localabstract:")) {
                LocalSocket local = new LocalSocket();
                if (!attach(local)) {
                    return;
                }
                local.connect(new LocalSocketAddress(
                        address.substring("localabstract:".length()), LocalSocketAddress.Namespace.ABSTRACT));
                in = local.getInputStream();
                out = local.getOutputStream();
            } else if (address.startsWith("tcp:")) {
                Socket tcp = new Socket();
                if (!attach(tcp)) {
                    return;
                }
                tcp.connect(new InetSocketAddress(
                        InetAddress.getLoopbackAddress(), Integer.parseInt(address.substring("tcp:".length()))));
                in = tcp.getInputStream();
                out = tcp.getOutputStream();
            } else {
                Log.w(TAG, "unknown address " + address);
                return;
            }
            Log.i(TAG, "connected to " + address);
            if (!store.opened(this)) {
                return;
            }
            OutputStream sink = out;
            new Thread(() -> write(sink), "link-write").start();
            read(new BufferedInputStream(in));
        } catch (IOException | JSONException | RuntimeException e) {
            Log.w(TAG, "link to " + address + " ended: " + e);
        } finally {
            close();
        }
    }

    private synchronized boolean attach(Closeable opened) {
        if (state == State.IDLE) {
            return false;
        }
        socket = opened;
        return true;
    }

    private void write(OutputStream out) {
        try {
            for (Outgoing next = outbox.take(); next != END; next = outbox.take()) {
                next.write(out);
                out.flush();
            }
        } catch (IOException | InterruptedException e) {
            Log.w(TAG, "write to " + address + " ended: " + e);
        } finally {
            close();
        }
    }

    private void read(InputStream in) throws IOException, JSONException {
        for (String line = readLine(in); line != null; line = readLine(in)) {
            JSONObject message = new JSONObject(line);
            String type = message.getString("type");
            if (type.equals("ack")) {
                store.ack(message.getLong("seq"));
            } else if (type.equals("reply")) {
                send(store.reply(
                        message.getString("id"),
                        message.getString("key"),
                        message.getInt("action"),
                        message.getString("text")));
            } else if (type.equals("act")) {
                send(store.act(message.getString("id"), message.getString("key"), message.getInt("action")));
            } else if (type.equals("limits")) {
                store.limits(message.getLong("file"), message.getLong("total"));
            } else if (type.equals("read")) {
                String id = message.getString("id");
                JSONObject after = message.getJSONObject("after");
                long sms = after.getLong("sms");
                long mms = after.getLong("mms");
                int limit = message.getInt("limit");
                Context context = store.context();
                Sms.watch(context);
                Sms.run(() -> {
                    try {
                        send(Sms.read(context, id, sms, mms, limit));
                    } catch (JSONException e) {
                        Log.w(TAG, "cannot encode the rows of " + id + ": " + e);
                    }
                });
            } else if (type.equals("send")) {
                String id = message.getString("id");
                String address = message.getString("address");
                String text = message.getString("text");
                Context context = store.context();
                Sms.run(() -> {
                    try {
                        Sms.send(context, id, address, text);
                    } catch (JSONException e) {
                        Log.w(TAG, "cannot encode the outcome of " + id + ": " + e);
                    }
                });
            } else {
                throw new JSONException("unknown message type " + type);
            }
        }
    }

    private static String readLine(InputStream in) throws IOException {
        ByteArrayOutputStream line = new ByteArrayOutputStream();
        for (int b = in.read(); b >= 0; b = in.read()) {
            if (b == '\n') {
                return new String(line.toByteArray(), StandardCharsets.UTF_8);
            }
            if (line.size() == MAX_LINE) {
                throw new IOException("line longer than " + MAX_LINE + " bytes");
            }
            line.write(b);
        }
        return null;
    }
}
