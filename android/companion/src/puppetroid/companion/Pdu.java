package puppetroid.companion;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;

final class Pdu {
    static final int NO_STATUS = -1;
    static final int STATUS_OK = 128;
    private static final int MESSAGE_TYPE = 0x8c;
    private static final int SEND_REQ = 0x80;
    private static final int SEND_CONF = 0x81;
    private static final int TRANSACTION_ID = 0x98;
    private static final int MMS_VERSION = 0x8d;
    private static final int VERSION_1_2 = 0x92;
    private static final int DATE = 0x85;
    private static final int FROM = 0x89;
    private static final int INSERT_ADDRESS = 0x81;
    private static final int TO = 0x97;
    private static final int RESPONSE_STATUS = 0x92;
    private static final int CONTENT_TYPE = 0x84;
    private static final int MULTIPART_MIXED = 0xa3;
    private static final byte[] TEXT_PLAIN_UTF_8 = {3, (byte) 0x83, (byte) 0x81, (byte) 0xea};
    private static final int LENGTH_QUOTE = 31;

    private Pdu() {}

    static byte[] sendReq(String transaction, long seconds, String number, String text) {
        byte[] body = text.getBytes(StandardCharsets.UTF_8);
        ByteArrayOutputStream pdu = new ByteArrayOutputStream();
        write(pdu, MESSAGE_TYPE, SEND_REQ, TRANSACTION_ID);
        writeText(pdu, transaction);
        write(pdu, MMS_VERSION, VERSION_1_2);
        write(pdu, DATE, 4, (int) (seconds >> 24), (int) (seconds >> 16), (int) (seconds >> 8), (int) seconds);
        write(pdu, FROM, 1, INSERT_ADDRESS, TO);
        writeText(pdu, number + "/TYPE=PLMN");
        write(pdu, CONTENT_TYPE, MULTIPART_MIXED, 1, TEXT_PLAIN_UTF_8.length);
        writeUintvar(pdu, body.length);
        pdu.write(TEXT_PLAIN_UTF_8, 0, TEXT_PLAIN_UTF_8.length);
        pdu.write(body, 0, body.length);
        return pdu.toByteArray();
    }

    static int responseStatus(byte[] conf) {
        if (conf == null || conf.length < 2 || at(conf, 0) != MESSAGE_TYPE || at(conf, 1) != SEND_CONF) {
            return NO_STATUS;
        }
        int next = 2;
        while (next + 1 < conf.length) {
            int field = at(conf, next);
            int value = next + 1;
            if (field == RESPONSE_STATUS) {
                return at(conf, value);
            }
            next = afterValue(conf, value);
        }
        return NO_STATUS;
    }

    private static int afterValue(byte[] conf, int value) {
        int first = at(conf, value);
        if (first > 127) {
            return value + 1;
        }
        int next = value;
        if (first > LENGTH_QUOTE) {
            while (next < conf.length && conf[next] != 0) {
                next++;
            }
            return next + 1;
        }
        if (first < LENGTH_QUOTE) {
            return value + 1 + first;
        }
        int length = 0;
        do {
            next++;
            if (next == conf.length) {
                return next;
            }
            length = length << 7 | at(conf, next) & 0x7f;
        } while (at(conf, next) > 127 && length < conf.length);
        return next + 1 + Math.min(length, conf.length);
    }

    private static int at(byte[] data, int index) {
        return data[index] & 0xff;
    }

    private static void write(ByteArrayOutputStream out, int... octets) {
        for (int octet : octets) {
            out.write(octet);
        }
    }

    private static void writeText(ByteArrayOutputStream out, String text) {
        byte[] octets = text.getBytes(StandardCharsets.US_ASCII);
        out.write(octets, 0, octets.length);
        out.write(0);
    }

    private static void writeUintvar(ByteArrayOutputStream out, int value) {
        for (int shift = 28; shift > 0; shift -= 7) {
            if (value >>> shift != 0) {
                out.write(value >>> shift & 0x7f | 0x80);
            }
        }
        out.write(value & 0x7f);
    }
}
