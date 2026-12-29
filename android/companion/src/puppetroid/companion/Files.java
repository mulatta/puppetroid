package puppetroid.companion;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;
import java.util.List;

public final class Files extends ContentProvider {
    private static final String[] COLUMNS = {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};

    static Uri uri(String stream, String name) {
        return new Uri.Builder()
                .scheme("content")
                .authority("puppetroid.companion.files")
                .appendPath(stream)
                .appendPath(name)
                .build();
    }

    private static Shelf.Whole file(Uri uri) {
        List<String> path = uri.getPathSegments();
        return path.isEmpty() ? null : Shelf.whole(path.get(0));
    }

    @Override
    public boolean onCreate() {
        File[] stale = Shelf.directory(getContext()).listFiles();
        for (int i = 0; stale != null && i < stale.length; i++) {
            stale[i].delete();
        }
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        Shelf.Whole file = file(uri);
        if (file == null) {
            throw new FileNotFoundException("the file is gone");
        }
        return ParcelFileDescriptor.open(file.file, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public String getType(Uri uri) {
        Shelf.Whole file = file(uri);
        return file == null ? null : file.mime;
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] arguments, String order) {
        MatrixCursor cursor = new MatrixCursor(projection == null ? COLUMNS : projection, 1);
        Shelf.Whole file = file(uri);
        if (file != null) {
            cursor.newRow().add(OpenableColumns.DISPLAY_NAME, file.name).add(OpenableColumns.SIZE, file.size);
        }
        return cursor;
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
