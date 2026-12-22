package puppetroid.companion;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.database.ContentObserver;
import android.database.Cursor;
import android.net.Uri;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.telephony.SmsManager;
import android.util.Log;
import java.io.DataInputStream;
import java.io.FileInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.atomic.AtomicInteger;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

final class Sms {
    static final String[] TABLES = {"sms", "mms"};
    // Android announces an MMS that was sent only on content://mms-sms.
    private static final String[] WATCHED = {"sms", "mms", "mms-sms"};
    private static final int MAX_TEXT = 30000;
    private static final int MAX_ROWS = Link.MAX_LINE - 256;
    private static final String MMS_SHOWN = "msg_box IN (1, 2) AND m_type IN (128, 132)";
    private static final String[] MMS_COLUMNS = {"_id", "thread_id", "date", "msg_box", "tr_id"};
    private static final int MMS_FROM = 137;
    private static final int MMS_TO = 151;
    private static final long HINT_DELAY_MS = 1000;
    private static final long WRITING_CHECK_MS = 250;
    private static final long WRITING_LIMIT_MS = 30000;
    private static final Handler HANDLER = start();
    private static final AtomicInteger REQUESTS = new AtomicInteger();
    private static final long[] TOLD = {0, 0};
    private static final Set<Long> WRITING = new HashSet<>();
    private static long givenUp;
    private static boolean watching;

    private Sms() {}

    private static Handler start() {
        HandlerThread thread = new HandlerThread("sms");
        thread.start();
        return new Handler(thread.getLooper());
    }

    static void run(Runnable work) {
        HANDLER.post(work);
    }

    static void hint(Context context) {
        HANDLER.postDelayed(() -> {
            watch(context);
            check(context);
        }, HINT_DELAY_MS);
    }

    static void linked(Context context) {
        HANDLER.post(() -> Arrays.fill(TOLD, 0));
        watch(context);
    }

    static void watch(Context context) {
        HANDLER.post(() -> {
            if (!watching) {
                ContentObserver observer = new ContentObserver(HANDLER) {
                    @Override
                    public void onChange(boolean self) {
                        check(context);
                    }
                };
                ContentResolver resolver = context.getContentResolver();
                try {
                    for (String authority : WATCHED) {
                        resolver.registerContentObserver(Uri.parse("content://" + authority), true, observer);
                    }
                } catch (SecurityException e) {
                    resolver.unregisterContentObserver(observer);
                    Log.w(Link.TAG, "cannot watch the SMS store: " + e);
                    return;
                }
                watching = true;
            }
            check(context);
        });
    }

    private static void check(Context context) {
        for (int i = 0; i < TABLES.length; i++) {
            long last;
            try (Cursor cursor = context.getContentResolver().query(
                    Uri.parse("content://" + TABLES[i]), new String[] {"_id"}, null, null, "_id DESC")) {
                last = cursor != null && cursor.moveToFirst() ? cursor.getLong(0) : 0;
            } catch (RuntimeException e) {
                Log.w(Link.TAG, "cannot read the newest " + TABLES[i] + " row: " + e);
                continue;
            }
            try {
                if (last > TOLD[i] && tell(TABLES[i], last)) {
                    TOLD[i] = last;
                }
            } catch (JSONException e) {
                Log.w(Link.TAG, "cannot encode a new row: " + e);
            }
        }
    }

    private static boolean tell(String table, long id) throws JSONException {
        return Store.INSTANCE.tell(
                new JSONObject().put("type", "row").put("table", table).put("id", id));
    }

    private static void await(Context context, long id, long newest, long since) {
        HANDLER.postDelayed(
                () -> {
                    boolean written = written(context.getContentResolver(), id);
                    long waited = SystemClock.uptimeMillis() - since;
                    if (!written && waited < WRITING_LIMIT_MS) {
                        await(context, id, newest, since);
                        return;
                    }
                    Log.i(Link.TAG, "mms " + id + (written ? " whole" : " not whole") + " after " + waited + " ms");
                    WRITING.remove(id);
                    if (!written) {
                        givenUp = Math.max(givenUp, newest);
                    }
                    try {
                        tell("mms", newest);
                    } catch (JSONException e) {
                        Log.w(Link.TAG, "cannot encode a new row: " + e);
                    }
                },
                WRITING_CHECK_MS);
    }

    private static boolean written(ContentResolver resolver, long id) {
        Set<String> unanswered = Store.INSTANCE.unanswered();
        try (Cursor mms = resolver.query(
                Uri.parse("content://mms"),
                MMS_COLUMNS,
                "_id = ? AND " + MMS_SHOWN,
                new String[] {Long.toString(id)},
                null)) {
            return mms == null || !mms.moveToFirst() || whole(mms, mmsRow(resolver, mms), unanswered);
        } catch (JSONException | RuntimeException e) {
            Log.w(Link.TAG, "cannot read mms " + id + ": " + e);
            return false;
        }
    }

    private static boolean whole(Cursor mms, JSONObject row, Set<String> unanswered) throws JSONException {
        return !unanswered.contains(mms.getString(4))
                && !row.isNull("address")
                && (!row.isNull("body") || row.getJSONArray("media").length() > 0);
    }

    static JSONObject read(Context context, String id, long afterSms, long afterMms, int limit)
            throws JSONException {
        JSONObject answer = new JSONObject().put("type", "rows").put("id", id);
        JSONArray rows = new JSONArray();
        int size = 0;
        Set<String> unanswered = Store.INSTANCE.unanswered();
        ContentResolver resolver = context.getContentResolver();
        try (Cursor sms = resolver.query(
                        Uri.parse("content://sms"),
                        new String[] {"_id", "thread_id", "address", "date", "type", "body"},
                        "_id > ? AND type IN (1, 2)",
                        new String[] {Long.toString(afterSms)},
                        "_id");
                Cursor mms = resolver.query(
                        Uri.parse("content://mms"),
                        MMS_COLUMNS,
                        "_id > ? AND " + MMS_SHOWN,
                        new String[] {Long.toString(afterMms)},
                        "_id")) {
            boolean moreSms = sms != null && sms.moveToFirst();
            boolean moreMms = mms != null && mms.moveToFirst();
            while (rows.length() < limit && (moreSms || moreMms)) {
                boolean fromSms = moreSms && (!moreMms || sms.getLong(3) <= mms.getLong(2) * 1000);
                JSONObject row = fromSms ? smsRow(sms) : mmsRow(resolver, mms);
                if (!fromSms && mms.getLong(0) > givenUp && !whole(mms, row, unanswered)) {
                    long unfinished = mms.getLong(0);
                    mms.moveToLast();
                    if (WRITING.add(unfinished)) {
                        await(context, unfinished, mms.getLong(0), SystemClock.uptimeMillis());
                    }
                    moreMms = false;
                    continue;
                }
                int bytes = row.toString().getBytes(StandardCharsets.UTF_8).length + 1;
                if (rows.length() > 0 && size + bytes > MAX_ROWS) {
                    break;
                }
                size += bytes;
                rows.put(row);
                if (fromSms) {
                    moreSms = sms.moveToNext();
                } else {
                    moreMms = mms.moveToNext();
                }
            }
        } catch (RuntimeException e) {
            return answer.put("error", e.getClass().getSimpleName());
        }
        return answer.put("rows", rows);
    }

    private static JSONObject smsRow(Cursor sms) throws JSONException {
        return row("sms", sms.getLong(0), sms.getLong(1), sms.getString(2), sms.getLong(3), sms.getInt(4))
                .put("body", text(sms.getString(5)))
                .put("media", new JSONArray());
    }

    private static JSONObject mmsRow(ContentResolver resolver, Cursor mms) throws JSONException {
        long id = mms.getLong(0);
        int box = mms.getInt(3);
        JSONObject row = row("mms", id, mms.getLong(1), address(resolver, id, box), mms.getLong(2) * 1000, box);
        StringBuilder body = null;
        JSONArray media = new JSONArray();
        try (Cursor parts = resolver.query(
                Uri.parse("content://mms/" + id + "/part"),
                new String[] {"_id", "ct", "name", "text"},
                null,
                null,
                "seq")) {
            while (parts != null && parts.moveToNext()) {
                String type = parts.getString(1);
                if ("application/smil".equals(type)) {
                    continue;
                }
                if ("text/plain".equals(type)) {
                    String text = parts.getString(3);
                    if (text != null) {
                        body = body == null ? new StringBuilder(text) : body.append('\n').append(text);
                    }
                    continue;
                }
                media.put(new JSONObject()
                        .put("part", parts.getLong(0))
                        .put("mime", type == null ? JSONObject.NULL : type)
                        .put("name", parts.isNull(2) ? JSONObject.NULL : text(parts.getString(2))));
            }
        }
        return row.put("body", body == null ? JSONObject.NULL : text(body.toString())).put("media", media);
    }

    static JSONObject part(Context context, Link link, String id, long part, long offset) throws JSONException {
        JSONObject answer = new JSONObject().put("type", "part").put("id", id);
        ContentResolver resolver = context.getContentResolver();
        try {
            if (!shown(resolver, part)) {
                return answer.put("reason", "gone");
            }
            try (ParcelFileDescriptor file = resolver.openFileDescriptor(Uri.parse("content://mms/part/" + part), "r");
                    FileInputStream in = new FileInputStream(file.getFileDescriptor())) {
                long size = file.getStatSize();
                if (size > Store.INSTANCE.maxFile()) {
                    return answer.put("reason", "too_large");
                }
                byte[] data = new byte[(int) Math.max(0, Math.min(Media.PIECE, size - offset))];
                in.getChannel().position(offset);
                new DataInputStream(in).readFully(data);
                link.send(Media.onlyPiece(id, data));
                return answer.put("size", size);
            }
        } catch (IOException | GeneralSecurityException | RuntimeException e) {
            return answer.put("reason", "unreadable").put("detail", e.getClass().getSimpleName());
        }
    }

    private static boolean shown(ContentResolver resolver, long part) {
        try (Cursor parts = resolver.query(
                Uri.parse("content://mms/part/" + part), new String[] {"mid"}, null, null, null)) {
            if (parts == null || !parts.moveToFirst()) {
                return false;
            }
            try (Cursor mms = resolver.query(
                    Uri.parse("content://mms"),
                    new String[] {"_id"},
                    "_id = ? AND " + MMS_SHOWN,
                    new String[] {parts.getString(0)},
                    null)) {
                return mms != null && mms.moveToFirst();
            }
        }
    }

    private static Object address(ContentResolver resolver, long id, int box) {
        int wanted = box == 1 ? MMS_FROM : MMS_TO;
        try (Cursor addresses = resolver.query(
                Uri.parse("content://mms/" + id + "/addr"),
                new String[] {"address"},
                "type = ?",
                new String[] {Integer.toString(wanted)},
                "_id")) {
            if (addresses != null && addresses.moveToFirst() && !addresses.isNull(0)) {
                return addresses.getString(0);
            }
        }
        return JSONObject.NULL;
    }

    private static JSONObject row(String table, long id, long thread, Object address, long date, int box)
            throws JSONException {
        return new JSONObject()
                .put("table", table)
                .put("id", id)
                .put("thread_id", thread)
                .put("address", address == null ? JSONObject.NULL : address)
                .put("date", date)
                .put("type", box == 1 ? "inbox" : "sent");
    }

    private static Object text(String value) {
        if (value == null) {
            return JSONObject.NULL;
        }
        return value.length() > MAX_TEXT ? value.substring(0, MAX_TEXT) : value;
    }

    static void send(Context context, String id, String address, String text) throws JSONException {
        try {
            SmsManager manager = SmsManager.getDefault();
            if (Mms.isFor(manager.getCarrierConfigValues(), text)) {
                Store.INSTANCE.sending(id, 1);
                Mms.send(context, manager, id, address, text);
                return;
            }
            ArrayList<String> parts = manager.divideMessage(text);
            ArrayList<PendingIntent> sent = new ArrayList<>();
            for (int part = 0; part < parts.size(); part++) {
                Intent intent = new Intent(context, SentReceiver.class).putExtra("id", id);
                sent.add(PendingIntent.getBroadcast(
                        context,
                        REQUESTS.incrementAndGet(),
                        intent,
                        PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_ONE_SHOT));
            }
            Store.INSTANCE.sending(id, parts.size());
            manager.sendMultipartTextMessage(address, null, parts, sent, null);
        } catch (IOException | RuntimeException e) {
            Log.w(Link.TAG, "send " + id + " failed", e);
            Store.INSTANCE.sent(id, failed(id, "generic_failure", e.getClass().getSimpleName()));
        }
    }

    static JSONObject outcome(String id, int code) throws JSONException {
        String detail = "result " + code;
        switch (code) {
            case Activity.RESULT_OK:
                return executed(id);
            case SmsManager.RESULT_ERROR_RADIO_OFF:
                return failed(id, "radio_off", detail);
            case SmsManager.RESULT_ERROR_NULL_PDU:
                return failed(id, "null_pdu", detail);
            case SmsManager.RESULT_ERROR_NO_SERVICE:
                return failed(id, "no_service", detail);
            default:
                return failed(id, "generic_failure", detail);
        }
    }

    static JSONObject executed(String id) throws JSONException {
        return new JSONObject().put("type", "sent").put("id", id).put("outcome", "executed");
    }

    static JSONObject failed(String id, String reason, String detail) throws JSONException {
        return new JSONObject()
                .put("type", "sent")
                .put("id", id)
                .put("outcome", "failed")
                .put("reason", reason)
                .put("detail", detail);
    }
}
