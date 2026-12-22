package puppetroid.companion;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.os.ParcelFileDescriptor;
import android.telephony.PhoneNumberUtils;
import android.telephony.SmsManager;
import android.telephony.SmsMessage;
import android.util.Log;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import org.json.JSONException;
import org.json.JSONObject;

public final class Mms extends ContentProvider {
    private static final Uri PDUS = Uri.parse("content://puppetroid.companion.mms");

    static boolean isFor(Bundle carrier, String text) {
        int[] length = SmsMessage.calculateLength(text, false);
        int segments = length[0];
        int used = length[1];
        int left = length[2];
        boolean multipart = carrier.getBoolean(SmsManager.MMS_CONFIG_MULTIPART_SMS_ENABLED, true)
                || carrier.getBoolean(SmsManager.MMS_CONFIG_SEND_MULTIPART_SMS_AS_SEPARATE_MESSAGES, false);
        boolean enabled = carrier.getBoolean(SmsManager.MMS_CONFIG_MMS_ENABLED, true);
        int mostSegments = multipart ? carrier.getInt(SmsManager.MMS_CONFIG_SMS_TO_MMS_TEXT_THRESHOLD, -1) : 1;
        int mostUnits = carrier.getInt(SmsManager.MMS_CONFIG_SMS_TO_MMS_TEXT_LENGTH_THRESHOLD, -1);
        boolean twoBytesEach = used + left < SmsMessage.MAX_USER_DATA_BYTES;
        boolean mms = enabled
                && (mostSegments > 0 && segments > mostSegments
                        || mostUnits > 0 && used > (twoBytesEach ? mostUnits / 2 : mostUnits));
        Log.i(Link.TAG, (mms ? "MMS" : "SMS") + " for " + used + " units in " + segments
                + " segments, with MMS enabled " + enabled + ", most segments " + mostSegments
                + " and most units " + mostUnits);
        return mms;
    }

    static void send(Context context, SmsManager manager, String id, String address, String text)
            throws IOException {
        String number = PhoneNumberUtils.stripSeparators(address);
        if (number.isEmpty()) {
            throw new IllegalArgumentException("the address has no number");
        }
        try (FileOutputStream out = new FileOutputStream(file(context, id))) {
            out.write(Pdu.sendReq(id, System.currentTimeMillis() / 1000, number, text));
        }
        Intent intent =
                new Intent(context, SentReceiver.class).setIdentifier(id).putExtra("id", id).putExtra("mms", true);
        manager.sendMultimediaMessage(
                context,
                Uri.withAppendedPath(PDUS, id),
                null,
                null,
                PendingIntent.getBroadcast(
                        context, 0, intent, PendingIntent.FLAG_MUTABLE | PendingIntent.FLAG_ONE_SHOT));
    }

    static JSONObject outcome(Context context, String id, int code, Intent result) throws JSONException {
        file(context, id).delete();
        int status = Pdu.responseStatus(result.getByteArrayExtra(SmsManager.EXTRA_MMS_DATA));
        Log.i(Link.TAG, "mms " + id + " ended with result " + code + ", HTTP status "
                + result.getIntExtra(SmsManager.EXTRA_MMS_HTTP_STATUS, 0) + " and response status " + status);
        switch (code) {
            case Activity.RESULT_OK:
                if (status == Pdu.STATUS_OK) {
                    return Sms.executed(id);
                }
                return status == Pdu.NO_STATUS
                        ? unknown(id)
                        : Sms.failed(id, "generic_failure", "response status " + status);
            case SmsManager.MMS_ERROR_NO_DATA_NETWORK:
            case SmsManager.MMS_ERROR_DATA_DISABLED:
                return Sms.failed(id, "no_service", "result " + code);
            case SmsManager.MMS_ERROR_INVALID_APN:
            case SmsManager.MMS_ERROR_IO_ERROR:
            case SmsManager.MMS_ERROR_CONFIGURATION_ERROR:
            case SmsManager.MMS_ERROR_INVALID_SUBSCRIPTION_ID:
            case SmsManager.MMS_ERROR_INACTIVE_SUBSCRIPTION:
            case SmsManager.RESULT_NO_DEFAULT_SMS_APP:
                return Sms.failed(id, "generic_failure", "result " + code);
            default:
                return unknown(id);
        }
    }

    private static JSONObject unknown(String id) throws JSONException {
        return new JSONObject().put("type", "sent").put("id", id).put("outcome", "unknown");
    }

    private static File file(Context context, String id) {
        File directory = new File(context.getCacheDir(), "mms");
        directory.mkdirs();
        return new File(directory, id);
    }

    @Override
    public boolean onCreate() {
        File[] stale = new File(getContext().getCacheDir(), "mms").listFiles();
        for (int i = 0; stale != null && i < stale.length; i++) {
            stale[i].delete();
        }
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        return ParcelFileDescriptor.open(
                file(getContext(), uri.getLastPathSegment()), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public String getType(Uri uri) {
        return "application/vnd.wap.mms-message";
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
    public int update(Uri uri, ContentValues values, String selection, String[] arguments) {
        return 0;
    }

    @Override
    public int delete(Uri uri, String selection, String[] arguments) {
        return 0;
    }
}
