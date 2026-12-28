package puppetroid.testapp;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ShortcutInfo;
import android.content.pm.ShortcutManager;
import java.util.Collections;

public final class Friend extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        ShortcutManager shortcuts = context.getSystemService(ShortcutManager.class);
        String id = intent.getStringExtra("id");
        if (intent.getBooleanExtra("leaves", false)) {
            shortcuts.removeDynamicShortcuts(Collections.singletonList(id));
            shortcuts.removeLongLivedShortcuts(Collections.singletonList(id));
            return;
        }
        shortcuts.pushDynamicShortcut(new ShortcutInfo.Builder(context, id)
                .setShortLabel(id)
                .setLongLived(true)
                .setIntent(new Intent(Intent.ACTION_VIEW).setClass(context, Type.class))
                .build());
    }
}
