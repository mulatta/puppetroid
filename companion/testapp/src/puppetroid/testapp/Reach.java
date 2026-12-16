package puppetroid.testapp;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.util.Log;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Paths;

public final class Reach extends BroadcastReceiver {
    private interface Attempt {
        String run() throws IOException;
    }

    public static void main(String... args) {
        System.out.println("uid " + android.os.Process.myUid() + " connect: " + attempt(() -> ping(args[0])));
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        String name = intent.getStringExtra("name");
        String pid = intent.getStringExtra("pid");
        report("connect", () -> ping(name));
        report("bind", () -> {
            new LocalServerSocket(name).close();
            return "bound";
        });
        report("list sockets", () -> read("/proc/net/unix"));
        report("read arguments", () -> read("/proc/" + pid + "/cmdline"));
        report("done", () -> "");
    }

    private static void report(String what, Attempt attempt) {
        Log.i("PuppetroidTestApp", "reach " + what + ": " + attempt(attempt));
    }

    private static String attempt(Attempt attempt) {
        try {
            return "allowed " + attempt.run();
        } catch (IOException e) {
            return "denied " + e.getMessage();
        }
    }

    private static String ping(String name) throws IOException {
        LocalSocket socket = new LocalSocket();
        socket.connect(new LocalSocketAddress(name));
        try (LocalSocket connected = socket) {
            connected.getOutputStream().write("GET /ping HTTP/1.1\r\nConnection: close\r\n\r\n".getBytes());
            StringBuilder response = new StringBuilder();
            for (int c; (c = connected.getInputStream().read()) != -1; ) {
                response.append((char) c);
            }
            if (response.length() == 0) {
                throw new IOException("closed without an answer");
            }
            return response.toString();
        } catch (IOException e) {
            return "but refused: " + e.getMessage();
        }
    }

    private static String read(String path) throws IOException {
        return new String(Files.readAllBytes(Paths.get(path)));
    }
}
