package puppetroid.uiautomator;

import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructTimeval;
import android.util.Log;
import fi.iki.elonen.NanoHTTPD;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketAddress;

final class ShellServerSocket extends ServerSocket {
    private static final int ROOT = 0;
    private static final int SHELL = 2000;

    private final LocalServerSocket listener;

    ShellServerSocket(String name) throws IOException {
        listener = new LocalServerSocket(name);
    }

    @Override
    public void bind(SocketAddress ignored) {}

    @Override
    public void setReuseAddress(boolean ignored) {}

    @Override
    public Socket accept() throws IOException {
        LocalSocket peer = listener.accept();
        try {
            int uid = peer.getPeerCredentials().getUid();
            if (uid != ROOT && uid != SHELL) {
                throw new IOException("refused uid " + uid);
            }
            // LocalSocket.setSoTimeout would also cut off a reader that pauses.
            Os.setsockoptTimeval(
                    peer.getFileDescriptor(),
                    OsConstants.SOL_SOCKET,
                    OsConstants.SO_RCVTIMEO,
                    StructTimeval.fromMillis(NanoHTTPD.SOCKET_READ_TIMEOUT));
            return new ShellSocket(peer);
        } catch (IOException | ErrnoException e) {
            Log.w("puppetroid", "uiautomator: " + e.getMessage());
            peer.close();
            throw new IOException(e);
        }
    }

    @Override
    public void close() throws IOException {
        super.close();
        listener.close();
    }

    private static final class ShellSocket extends Socket {
        private final LocalSocket peer;

        ShellSocket(LocalSocket peer) {
            this.peer = peer;
        }

        @Override
        public InputStream getInputStream() throws IOException {
            return peer.getInputStream();
        }

        @Override
        public OutputStream getOutputStream() throws IOException {
            return peer.getOutputStream();
        }

        @Override
        public InetAddress getInetAddress() {
            return InetAddress.getLoopbackAddress();
        }

        @Override
        public void setSoTimeout(int ignored) {}

        @Override
        public boolean isClosed() {
            return peer.getFileDescriptor() == null;
        }

        @Override
        public void close() throws IOException {
            peer.close();
        }
    }
}
