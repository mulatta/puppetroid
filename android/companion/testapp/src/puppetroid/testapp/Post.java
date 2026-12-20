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

public final class Post extends BroadcastReceiver {
    static final String TITLE = "퍼펫로이드 시험";
    static final String TEXT = "안녕하세요, 답장해 주세요";

    @Override
    public void onReceive(Context context, Intent intent) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        manager.createNotificationChannel(
                new NotificationChannel("chat", "chat", NotificationManager.IMPORTANCE_DEFAULT));
        Person friend = new Person.Builder().setName("친구").build();
        Notification.MessagingStyle style = new Notification.MessagingStyle(new Person.Builder().setName("나").build())
                .setConversationTitle(TITLE)
                .addMessage(TEXT, System.currentTimeMillis(), friend);
        PendingIntent reply = PendingIntent.getBroadcast(
                context,
                0,
                new Intent(context, Reply.class),
                PendingIntent.FLAG_MUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Action action = new Notification.Action.Builder(
                        Icon.createWithResource(context, android.R.drawable.ic_menu_send), "답장", reply)
                .addRemoteInput(new RemoteInput.Builder(Reply.KEY).setLabel("답장").build())
                .build();
        manager.notify(1, new Notification.Builder(context, "chat")
                .setSmallIcon(android.R.drawable.ic_dialog_email)
                .setContentTitle(TITLE)
                .setContentText(TEXT)
                .setStyle(style)
                .addAction(action)
                .build());
    }
}
