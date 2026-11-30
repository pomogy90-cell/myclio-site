package ru.klio.push;

import android.content.Context;
import android.content.SharedPreferences;
import android.util.Log;
import com.google.firebase.FirebaseApp;
import com.google.firebase.messaging.FirebaseMessaging;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;
import org.json.JSONObject;

public final class PushClient {
    private static final String ORIGIN="https://ca904736.tw1.ru";
    private static final ExecutorService queue=Executors.newSingleThreadExecutor();
    private PushClient(){}
    private static SharedPreferences prefs(Context c){return c.getSharedPreferences("klio_scoped_push",Context.MODE_PRIVATE);}
    public static String role(Context c){return c.getPackageName().contains("employee")?"employee":"owner";}
    public static String token(Context c){return prefs(c).getString("session","");}
    public static String digest(String s){
        try{
            byte[] d=MessageDigest.getInstance("SHA-256").digest(s.getBytes(StandardCharsets.UTF_8));
            StringBuilder b=new StringBuilder();for(byte v:d)b.append(String.format(java.util.Locale.US,"%02x",v&255));return b.toString();
        }catch(Exception e){return "";}
    }
    public static boolean valid(String t){return t!=null&&t.matches("[a-f0-9]{64}");}
    public static void bind(Context context,String token){
        Context c=context.getApplicationContext();
        if(!valid(token))return;
        if(!token.equals(token(c))){
            prefs(c).edit().putString("session",token).apply();
            KlioPushService.clearNotifications(c);
        }
        try{
            if(FirebaseApp.getApps(c).isEmpty()){Log.i("KlioPush","Staging Firebase configuration not installed");return;}
            FirebaseMessaging.getInstance().getToken().addOnSuccessListener(fcm->register(c,fcm));
        }catch(Exception ex){Log.w("KlioPush","Registration unavailable");}
    }
    public static void register(Context context,String fcm){
        Context c=context.getApplicationContext();
        queue.execute(()->{
            String tok=token(c);
            if(!valid(tok)||fcm==null||fcm.isEmpty())return;
            post(tok,"push_register",fcm);
        });
    }
    public static void clear(Context context){
        Context c=context.getApplicationContext();String old=token(c);
        prefs(c).edit().remove("session").apply();KlioPushService.clearNotifications(c);
        // API logout revokes the binding. Unregister also handles local logout before the request.
        if(valid(old)&&!FirebaseApp.getApps(c).isEmpty()){
            try{FirebaseMessaging.getInstance().getToken().addOnSuccessListener(fcm->queue.execute(()->post(old,"push_unregister",fcm)));}catch(Exception ignored){}
        }
    }
    private static void post(String tok,String action,String fcm){
        HttpURLConnection conn=null;
        try{
            conn=(HttpURLConnection)new URL(ORIGIN+"/api/manage.php").openConnection();
            conn.setInstanceFollowRedirects(false);conn.setConnectTimeout(8000);conn.setReadTimeout(8000);
            conn.setRequestMethod("POST");conn.setDoOutput(true);conn.setRequestProperty("Content-Type","application/json");
            conn.setRequestProperty("X-Token",tok);
            byte[] body=new JSONObject().put("action",action).put("fcm",fcm).toString().getBytes(StandardCharsets.UTF_8);
            try(java.io.OutputStream out=conn.getOutputStream()){out.write(body);}
            int code=conn.getResponseCode();
            if(code!=200)Log.w("KlioPush","Device registration HTTP "+code);
        }catch(Exception ignored){Log.w("KlioPush","Device registration network error");}
        finally{if(conn!=null)conn.disconnect();}
    }
}
