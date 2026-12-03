package com.klio.salon.client.preview;
import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;
import java.util.Map;

public final class ClientPushService extends FirebaseMessagingService {
    private static final String CHANNEL="klio_client_booking_v18",PREF="klio_client_push",SEEN="klio_client_seen";
    private static SharedPreferences prefs(Context c){return c.getSharedPreferences(PREF,MODE_PRIVATE);}
    public static String deviceToken(Context c){return prefs(c).getString("device","");}
    public static synchronized void storeToken(Context c,String fcm){if(fcm!=null&&fcm.matches("[A-Za-z0-9_:\\-]{20,300}"))prefs(c).edit().putString("device",fcm).apply();}
    public static synchronized void bind(Context c,String binding){
        if(binding==null||!binding.matches("[a-f0-9]{64}"))return;
        if(!binding.equals(prefs(c).getString("binding",""))){clear(c);prefs(c).edit().putString("binding",binding).commit();}
    }
    public static synchronized void clear(Context c){
        prefs(c).edit().remove("binding").commit();c.getSharedPreferences(SEEN,MODE_PRIVATE).edit().clear().commit();
        NotificationManager nm=c.getSystemService(NotificationManager.class);if(nm!=null)nm.cancelAll();
    }
    @Override public void onNewToken(String token){storeToken(this,token);}
    @Override public void onMessageReceived(RemoteMessage message){
        synchronized(ClientPushService.class){
            Map<String,String> p=message.getData();String binding=prefs(this).getString("binding","");
            if(binding.isEmpty()||!binding.equals(p.get("binding"))||!"client".equals(p.get("role"))||!"event".equals(p.get("kind"))||!"account".equals(p.get("open")))return;
            long now=System.currentTimeMillis()/1000L,expires;
            try{expires=Long.parseLong(p.get("expires"));}catch(Exception e){return;}
            String event=p.get("event_id");if(expires<=now||event==null||!event.matches("(event:[0-9]+|reminder:[a-f0-9]{64})"))return;
            if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)return;
            NotificationManager nm=getSystemService(NotificationManager.class);if(nm==null||!nm.areNotificationsEnabled())return;
            SharedPreferences seen=getSharedPreferences(SEEN,MODE_PRIVATE);SharedPreferences.Editor edit=seen.edit();
            for(Map.Entry<String,?> e:seen.getAll().entrySet())if(e.getValue() instanceof Long&&(Long)e.getValue()<=now)edit.remove(e.getKey());
            if(seen.getLong(event,0)>now)return;
            if(Build.VERSION.SDK_INT>=26){NotificationChannel channel=new NotificationChannel(CHANNEL,"КЛИО · Мои записи",NotificationManager.IMPORTANCE_DEFAULT);channel.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);nm.createNotificationChannel(channel);}
            Intent i=new Intent(this,MainActivity.class).putExtra("open","account").addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP|Intent.FLAG_ACTIVITY_SINGLE_TOP);
            PendingIntent pi=PendingIntent.getActivity(this,event.hashCode(),i,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
            Notification.Builder b=Build.VERSION.SDK_INT>=26?new Notification.Builder(this,CHANNEL):new Notification.Builder(this);
            b.setSmallIcon(android.R.drawable.ic_dialog_info).setContentTitle("КЛИО · Мои записи").setContentText("Откройте личный кабинет для просмотра.").setVisibility(Notification.VISIBILITY_PRIVATE).setContentIntent(pi).setAutoCancel(true).setOnlyAlertOnce(true);
            nm.notify(event,19,b.build());edit.putLong(event,expires).commit();
        }
    }
}
