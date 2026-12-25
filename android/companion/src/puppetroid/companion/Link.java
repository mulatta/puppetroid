package puppetroid.companion;

import android.content.Context;
import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.util.Log;
import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Queue;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.LinkedBlockingQueue;
import org.json.JSONException;
import org.json.JSONObject;

final class Link {
    static final String TAG = "puppetroid";
    static final int MAX_LINE = 262144;
    static final int SILENCE_MS = 6000;
    private static final Outgoing END = out -> {};
    private static final Outgoing NOTHING = out -> out.write(new byte[0]);
    private static final String ABSTRACT = "localabstract:";

    enum State { CONNECTING, UP, IDLE }

    interface Lines {
        void write(byte[] line) throws IOException;
    }

    private interface Outgoing {
        void write(Lines out) throws IOException;
    }

    private interface Step {
        void run() throws IOException;
    }

    final String token;
    private final Store store;
    private final String address;
    private final Runnable closed;
    private final Queue<byte[]> ahead = new ConcurrentLinkedQueue<>();
    private final LinkedBlockingQueue<Outgoing> outbox = new LinkedBlockingQueue<>();
    private volatile State state = State.CONNECTING;
    private LocalSocket socket;

    Link(Store store, String token, String address, Runnable closed) {
        this.store = store;
        this.token = token;
        this.address = address;
        this.closed = closed;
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
        byte[] line = encoded(message);
        if (line != null) {
            send(line);
        }
    }

    void sendAhead(JSONObject message) {
        byte[] line = encoded(message);
        if (line != null) {
            ahead.add(line);
            outbox.add(NOTHING);
        }
    }

    private static byte[] encoded(JSONObject message) {
        byte[] line = (message.toString() + "\n").getBytes(StandardCharsets.UTF_8);
        if (line.length > MAX_LINE) {
            Log.w(TAG, "dropping a line of " + line.length + " bytes");
            return null;
        }
        return line;
    }

    void send(byte[] line) {
        outbox.add(out -> out.write(line));
    }

    void send(Media media) {
        outbox.add(media::write);
    }

    void close() {
        LocalSocket current;
        boolean wasUp;
        synchronized (this) {
            wasUp = state == State.UP;
            state = State.IDLE;
            current = socket;
        }
        if (wasUp) {
            Calls.unlinked();
        }
        outbox.add(END);
        if (current != null) {
            quietly(current::shutdownInput);
            quietly(current::shutdownOutput);
            quietly(current::close);
        }
        closed.run();
    }

    private static void quietly(Step step) {
        try {
            step.run();
        } catch (IOException ignored) {
        }
    }

    private void run() {
        try {
            if (!address.startsWith(ABSTRACT)) {
                Log.w(TAG, "unknown address " + address);
                return;
            }
            LocalSocket local = new LocalSocket();
            if (!attach(local)) {
                return;
            }
            local.connect(new LocalSocketAddress(
                    address.substring(ABSTRACT.length()), LocalSocketAddress.Namespace.ABSTRACT));
            local.setSoTimeout(SILENCE_MS);
            InputStream in = local.getInputStream();
            OutputStream out = local.getOutputStream();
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

    private synchronized boolean attach(LocalSocket opened) {
        if (state == State.IDLE) {
            return false;
        }
        socket = opened;
        return true;
    }

    private void write(OutputStream out) {
        try {
            for (Outgoing next = outbox.take(); next != END; next = outbox.take()) {
                next.write(line -> write(out, line));
                out.flush();
            }
        } catch (IOException | InterruptedException e) {
            Log.w(TAG, "write to " + address + " ended: " + e);
        } finally {
            close();
        }
    }

    private void write(OutputStream out, byte[] line) throws IOException {
        for (byte[] first = ahead.poll(); first != null; first = ahead.poll()) {
            out.write(first);
        }
        out.write(line);
    }

    private void read(InputStream in) throws IOException, JSONException {
        for (String line = readLine(in); line != null; line = readLine(in)) {
            JSONObject message = new JSONObject(line);
            String type = message.getString("type");
            if (type.equals("ping")) {
                send(new JSONObject().put("type", "pong"));
            } else if (type.equals("ack")) {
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
            } else if (type.equals("part")) {
                String id = message.getString("id");
                long part = message.getLong("part");
                long offset = message.getLong("offset");
                Context context = store.context();
                Sms.run(() -> {
                    try {
                        send(Sms.part(context, this, id, part, offset));
                    } catch (JSONException e) {
                        Log.w(TAG, "cannot encode the part of " + id + ": " + e);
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
            } else if (type.equals("answer")) {
                sendAhead(Calls.answer(message.getString("id"), message.getString("call")));
            } else if (type.equals("dial")) {
                sendAhead(Calls.dial(
                        store.context(),
                        message.getString("id"),
                        message.getString("number"),
                        message.getString("request")));
            } else if (type.equals("end")) {
                sendAhead(Calls.end(
                        message.getString("id"),
                        message.getString("call"),
                        message.optBoolean("decline")));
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
