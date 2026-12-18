package puppetroid.testapp;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Person;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.graphics.drawable.Icon;

public final class Picture extends BroadcastReceiver {
    static final int ID = 3;

    @Override
    public void onReceive(Context context, Intent intent) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        manager.createNotificationChannel(
                new NotificationChannel("chat", "chat", NotificationManager.IMPORTANCE_DEFAULT));
        Person friend = new Person.Builder().setName("친구").setKey("person-7").build();
        long now = System.currentTimeMillis();
        Notification.MessagingStyle style = new Notification.MessagingStyle(new Person.Builder().setName("나").build())
                .addMessage("사진 보낼게요", now, friend);
        for (String name : intent.getStringExtra("pictures").split(",")) {
            style.addMessage(new Notification.MessagingStyle.Message("사진", now, friend)
                    .setData("image/", Pictures.uri(name)));
        }
        Notification.Action seen = new Notification.Action.Builder(
                        Icon.createWithResource(context, android.R.drawable.ic_menu_view),
                        "읽음",
                        PendingIntent.getBroadcast(
                                context, 0, new Intent(context, Seen.class), PendingIntent.FLAG_IMMUTABLE))
                .build();
        manager.notify(ID, new Notification.Builder(context, "chat")
                .setSmallIcon(android.R.drawable.ic_dialog_email)
                .setStyle(style)
                .addAction(seen)
                .build());
    }
}
