package puppetroid.companion;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

final class LineReader {
    private final InputStream in;
    private final int longest;
    private final byte[] buffer = new byte[65536];
    private int at;
    private int end;

    LineReader(InputStream in, int longest) {
        this.in = in;
        this.longest = longest;
    }

    String next() throws IOException {
        ByteArrayOutputStream line = new ByteArrayOutputStream();
        while (at < end || filled()) {
            int stop = at;
            while (stop < end && buffer[stop] != '\n') {
                stop++;
            }
            if (line.size() + stop - at > longest) {
                throw new IOException("line longer than " + longest + " bytes");
            }
            line.write(buffer, at, stop - at);
            at = stop;
            if (stop < end) {
                at++;
                return new String(line.toByteArray(), StandardCharsets.UTF_8);
            }
        }
        return null;
    }

    private boolean filled() throws IOException {
        at = 0;
        end = Math.max(in.read(buffer), 0);
        return end > 0;
    }
}
