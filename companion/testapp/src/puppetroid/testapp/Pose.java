package puppetroid.testapp;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.os.SystemClock;
import android.util.Log;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

public final class Pose extends BroadcastReceiver {
    static final String TAG = "PuppetroidTestApp";
    static final int PAUSE = 20;
    static final String LINES = "{\"type\":\"hello\",\"token\":\"guessed\",\"session\":\"pose\",\"version\":5,\"dropped\":0}\n"
            + "{\"type\":\"posted\",\"seq\":1,\"package\":\"com.android.shell\",\"key\":\"0|com.android.shell|1|posed|2000\","
            + "\"tag\":\"posed\",\"post_time\":1000,\"title\":\"posed\",\"text\":\"posed by an app\",\"messages\":[],"
            + "\"truncated\":0,\"is_group\":false,\"shortcut_id\":null,\"shortcut_label\":null,\"extras\":{},\"actions\":[]}\n";

    @Override
    public void onReceive(Context context, Intent intent) {
        String name = intent.getStringExtra("name");
        int duration = intent.getIntExtra("duration", 0);
        boolean bind = intent.getBooleanExtra("bind", false);
        PendingResult pending = goAsync();
        new Thread(() -> {
            String outcome = bind ? hold(name, duration) : connect(name, duration);
            Log.i(TAG, "pose " + outcome);
            pending.finish();
        }).start();
    }

    private static String connect(String name, int duration) {
        long end = SystemClock.elapsedRealtime() + duration;
        int closed = 0;
        int refused = 0;
        int answered = 0;
        do {
            try (LocalSocket socket = new LocalSocket()) {
                socket.connect(new LocalSocketAddress(name, LocalSocketAddress.Namespace.ABSTRACT));
                socket.setSoTimeout(5000);
                socket.getOutputStream().write(LINES.getBytes(StandardCharsets.UTF_8));
                if (socket.getInputStream().read() < 0) {
                    closed++;
                } else {
                    answered++;
                }
            } catch (IOException e) {
                refused++;
            }
            SystemClock.sleep(PAUSE);
        } while (SystemClock.elapsedRealtime() < end);
        return "connect: " + closed + " closed, " + refused + " refused, " + answered + " answered";
    }

    private static String hold(String name, int duration) {
        LocalServerSocket server;
        try {
            server = new LocalServerSocket(name);
        } catch (IOException e) {
            return "bind: refused";
        }
        Log.i(TAG, "pose bind: bound");
        boolean[] over = {false};
        Thread timer = new Thread(() -> {
            SystemClock.sleep(duration);
            over[0] = true;
            try (LocalSocket wake = new LocalSocket()) {
                wake.connect(new LocalSocketAddress(name, LocalSocketAddress.Namespace.ABSTRACT));
            } catch (IOException ignored) {
            }
        });
        timer.start();
        try (LocalServerSocket held = server; LocalSocket peer = held.accept()) {
            if (over[0]) {
                return "bind: nobody connected";
            }
            InputStream in = peer.getInputStream();
            return "bind: a peer connected and sent " + (in.read() < 0 ? "nothing" : "a line");
        } catch (IOException e) {
            return "bind: " + e;
        }
    }
}
