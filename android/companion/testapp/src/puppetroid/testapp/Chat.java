package puppetroid.testapp;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Person;
import android.app.RemoteInput;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ShortcutInfo;
import android.content.pm.ShortcutManager;
import android.graphics.drawable.Icon;

public final class Chat extends BroadcastReceiver {
    static final int ID = 2;
    private static final String FRIEND = "친구";
    private static final String SHORTCUT = "friend-7";
    private static final String PAD = new String(new char[1024]).replace('\0', '가');

    @Override
    public void onReceive(Context context, Intent intent) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        manager.createNotificationChannel(
                new NotificationChannel("chat", "chat", NotificationManager.IMPORTANCE_DEFAULT));
        Person friend = new Person.Builder().setName(FRIEND).setKey("person-7").build();
        context.getSystemService(ShortcutManager.class)
                .pushDynamicShortcut(new ShortcutInfo.Builder(context, SHORTCUT)
                        .setShortLabel(FRIEND)
                        .setLongLived(true)
                        .setPerson(friend)
                        .setIntent(new Intent(Intent.ACTION_VIEW).setClass(context, Type.class))
                        .build());
        int pad = intent.getIntExtra("pad", 0);
        long now = System.currentTimeMillis();
        Notification.MessagingStyle style = new Notification.MessagingStyle(new Person.Builder().setName("나").build())
                .addMessage(message("네", now - 2000, friend, 101, pad))
                .addMessage(message("네", now - 1000, friend, 102, pad))
                .addMessage(message("알겠어요", now, friend, 103, pad));
        Notification.Action reply = new Notification.Action.Builder(
                        Icon.createWithResource(context, android.R.drawable.ic_menu_send),
                        "답장",
                        PendingIntent.getBroadcast(
                                context,
                                0,
                                new Intent(context, Reply.class),
                                PendingIntent.FLAG_MUTABLE | PendingIntent.FLAG_UPDATE_CURRENT))
                .addRemoteInput(new RemoteInput.Builder(Reply.KEY).setLabel("답장").build())
                .build();
        Notification.Action read = new Notification.Action.Builder(
                        Icon.createWithResource(context, android.R.drawable.ic_menu_view),
                        "읽음",
                        PendingIntent.getBroadcast(
                                context, 0, new Intent(context, Read.class), PendingIntent.FLAG_IMMUTABLE))
                .build();
        manager.notify(ID, new Notification.Builder(context, "chat")
                .setSmallIcon(android.R.drawable.ic_dialog_email)
                .setShortcutId(SHORTCUT)
                .setStyle(style)
                .addAction(reply)
                .addAction(read)
                .build());
    }

    private static Notification.MessagingStyle.Message message(
            String text, long time, Person sender, long id, int pad) {
        Notification.MessagingStyle.Message message = new Notification.MessagingStyle.Message(text, time, sender);
        message.getExtras().putLong("id", id);
        for (int i = 0; i < pad; i++) {
            message.getExtras().putString("pad" + i, PAD);
        }
        return message;
    }
}
