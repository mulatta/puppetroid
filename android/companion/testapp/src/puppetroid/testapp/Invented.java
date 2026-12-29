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
import android.graphics.drawable.Icon;
import android.os.Bundle;

public final class Invented extends BroadcastReceiver {
    static final int ID = 3;

    @Override
    public void onReceive(Context context, Intent intent) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        manager.createNotificationChannel(
                new NotificationChannel("chat", "chat", NotificationManager.IMPORTANCE_DEFAULT));
        Person friend = new Person.Builder().setName("친구").setKey("person-7").build();
        Notification.MessagingStyle.Message said =
                new Notification.MessagingStyle.Message("답장해 주세요", System.currentTimeMillis(), friend);
        said.getExtras().putLong("invented.id", intent.getLongExtra("message", 1));
        Bundle chat = new Bundle();
        chat.putString("invented.chat", intent.getStringExtra("chat"));
        chat.putString("invented.account", "1001");
        chat.putString("invented.name", "친구");
        Notification.Action reply = new Notification.Action.Builder(
                        Icon.createWithResource(context, android.R.drawable.ic_menu_send),
                        "답장",
                        PendingIntent.getBroadcast(
                                context,
                                ID,
                                new Intent(context, Reply.class),
                                PendingIntent.FLAG_MUTABLE | PendingIntent.FLAG_UPDATE_CURRENT))
                .addRemoteInput(new RemoteInput.Builder(Reply.KEY).setLabel("답장").build())
                .build();
        manager.notify(ID, new Notification.Builder(context, "chat")
                .setSmallIcon(android.R.drawable.ic_dialog_email)
                .setShortcutId(intent.getStringExtra("shortcut"))
                .setStyle(new Notification.MessagingStyle(new Person.Builder().setName("나").build())
                        .addMessage(said))
                .addExtras(chat)
                .addAction(reply)
                .build());
    }
}
