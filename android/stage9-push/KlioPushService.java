package ru.klio.push;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;
import java.util.Map;

public final class KlioPushService extends FirebaseMessagingService {
    private static final String CALL="klio_calls_v18",MSG="klio_messages_v18",EVENT="klio_events_v18";
    private static final int ID=18;
    public static void clearNotifications(Context c){
        NotificationManager n=c.getSystemService(NotificationManager.class);if(n!=null)n.cancelAll();
        c.getSharedPreferences("klio_call_end",MODE_PRIVATE).edit().clear().apply();
        c.getSharedPreferences("klio_push_seen",MODE_PRIVATE).edit().clear().commit();
    }
    public static void channels(Context c){
        if(Build.VERSION.SDK_INT<26)return;
        NotificationManager nm=c.getSystemService(NotificationManager.class);
        if(nm==null)return;
        NotificationChannel calls=new NotificationChannel(CALL,"КЛИО · Входящие звонки",NotificationManager.IMPORTANCE_HIGH);
        calls.enableVibration(true);calls.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        android.media.AudioAttributes audio=new android.media.AudioAttributes.Builder().setUsage(android.media.AudioAttributes.USAGE_NOTIFICATION_RINGTONE).build();
        calls.setSound(android.media.RingtoneManager.getDefaultUri(android.media.RingtoneManager.TYPE_RINGTONE),audio);
        NotificationChannel messages=new NotificationChannel(MSG,"КЛИО · Сообщения",NotificationManager.IMPORTANCE_HIGH);
        messages.enableVibration(true);messages.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        NotificationChannel events=new NotificationChannel(EVENT,"КЛИО · События",NotificationManager.IMPORTANCE_DEFAULT);
        events.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        nm.createNotificationChannel(calls);nm.createNotificationChannel(messages);nm.createNotificationChannel(events);
    }
    @Override public void onNewToken(String fcm){PushClient.register(this,fcm);}
    @Override public synchronized void onMessageReceived(RemoteMessage message){
        Map<String,String> p=message.getData();String token=PushClient.token(this);
        if(!PushClient.valid(token)||!PushClient.role(this).equals(p.get("role"))||!PushClient.digest(token).equals(p.get("binding")))return;
        long expires;try{expires=Long.parseLong(p.get("expires"));}catch(Exception e){return;}
        long seconds=System.currentTimeMillis()/1000L;
        if(expires<seconds)return;
        String kind=p.get("kind"),event=p.get("event_id"),call=p.get("call_id");
        if(kind==null||event==null)return;
        NotificationManager nm=getSystemService(NotificationManager.class);if(nm==null)return;
        if("call_end".equals(kind)){
            if(call!=null&&call.matches("[0-9a-f-]{36}")){
                android.content.SharedPreferences ended=getSharedPreferences("klio_call_end",MODE_PRIVATE);
                android.content.SharedPreferences.Editor edit=ended.edit();
                for(Map.Entry<String,?> entry:ended.getAll().entrySet())if(entry.getValue() instanceof Long&&(Long)entry.getValue()<seconds-120)edit.remove(entry.getKey());
                edit.putLong(call,seconds).apply();nm.cancel("call:"+call,ID);
            }return;
        }
        boolean incoming="call".equals(kind);
        if(incoming&&(call==null||!call.matches("[0-9a-f-]{36}")||getSharedPreferences("klio_call_end",MODE_PRIVATE).contains(call)))return;
        if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)return;
        if(!nm.areNotificationsEnabled()||event.length()>128)return;
        android.content.SharedPreferences seen=getSharedPreferences("klio_push_seen",MODE_PRIVATE);
        if(seen.getLong(event,0)>seconds)return;
        android.content.SharedPreferences.Editor mark=seen.edit();
        for(Map.Entry<String,?> entry:seen.getAll().entrySet())if(entry.getValue() instanceof Long&&(Long)entry.getValue()<=seconds)mark.remove(entry.getKey());
        channels(this);
        String tag=incoming?"call:"+call:event;
        Intent launch=getPackageManager().getLaunchIntentForPackage(getPackageName());if(launch==null)return;
        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK|Intent.FLAG_ACTIVITY_CLEAR_TOP|Intent.FLAG_ACTIVITY_SINGLE_TOP);
        launch.putExtra("open",p.get("open"));
        PendingIntent pi=PendingIntent.getActivity(this,tag.hashCode(),launch,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
        String channel=incoming?CALL:("message".equals(kind)?MSG:EVENT);
        Notification.Builder b=Build.VERSION.SDK_INT>=26?new Notification.Builder(this,channel):new Notification.Builder(this).setPriority(incoming?Notification.PRIORITY_MAX:Notification.PRIORITY_HIGH).setDefaults(Notification.DEFAULT_ALL);
        b.setSmallIcon(android.R.drawable.ic_dialog_info).setContentTitle(p.get("title")).setContentText(p.get("body")).setContentIntent(pi)
         .setAutoCancel(true).setVisibility(Notification.VISIBILITY_PRIVATE).setOnlyAlertOnce(true);
        if(incoming){b.setCategory(Notification.CATEGORY_CALL);if(Build.VERSION.SDK_INT>=26)b.setTimeoutAfter(Math.max(1000L,(expires-seconds)*1000L));}
        nm.notify(tag,ID,b.build());mark.putLong(event,expires).commit();
    }
}
