package puppetroid.uiautomator;

import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.util.Log;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.genymobile.scrcpy.Workarounds;
import com.github.uiautomator2.Console;
import com.github.uiautomator2.stub.AutomatorHttpServer;
import com.github.uiautomator2.stub.AutomatorService;
import com.github.uiautomator2.stub.AutomatorServiceImpl;
import com.googlecode.jsonrpc4j.JsonRpcServer;
import java.lang.reflect.Field;
import uiautomator.InstrumentShellWrapper;

public final class Main {
    public static void main(String... args) {
        if (args.length != 1) {
            System.err.println("usage: puppetroid.uiautomator.Main <abstract socket name>");
            System.exit(2);
        }
        try {
            serve(new ShellServerSocket(args[0]));
            System.exit(0);
        } catch (Throwable e) {
            e.printStackTrace();
            System.exit(1);
        }
    }

    private static void serve(ShellServerSocket socket) throws Exception {
        Workarounds.apply(true, true);
        InstrumentShellWrapper.getInstance().getContext();
        Console.setupTmpdir();
        surviveEvents();

        AutomatorHttpServer server = new AutomatorHttpServer(AutomatorHttpServer.DEFAULT_PORT) {
            @Override
            public Response serve(IHTTPSession session) {
                Response response = super.serve(session);
                // NanoHTTPD reads a request whose headers fill its buffer again and again.
                response.closeConnection(true);
                return response;
            }
        };
        server.setServerSocketFactory(() -> socket);
        server.route("/jsonrpc/0", new JsonRpcServer(new ObjectMapper(), new AutomatorServiceImpl(), AutomatorService.class));
        server.start();
        System.out.println("listening");
        while (server.isAlive()) {
            Thread.sleep(500);
        }
    }

    // Upstream's toast listener throws on an event without a class name, which any app can send.
    private static void surviveEvents() throws ReflectiveOperationException {
        Field field = InstrumentShellWrapper.class.getDeclaredField("mHandlerThread");
        field.setAccessible(true);
        HandlerThread thread = (HandlerThread) field.get(InstrumentShellWrapper.getInstance());
        new Handler(thread.getLooper()).post(() -> {
            while (true) {
                try {
                    Looper.loop();
                    return;
                } catch (RuntimeException e) {
                    Log.w("puppetroid", "uiautomator: dropped an event: " + e);
                }
            }
        });
    }
}
