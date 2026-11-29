package com.klio.salon.manage;

import android.content.Context;
import android.content.SharedPreferences;

import com.google.firebase.messaging.FirebaseMessaging;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;

import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Map;

/* Приём FCM-сообщений (работает при закрытом приложении и выключенном экране)
   и регистрация FCM-токена устройства на сервере салона. */
public class KlioFirebaseService extends FirebaseMessagingService {

    @Override
    public void onMessageReceived(RemoteMessage msg) {
        Map<String, String> d = msg.getData();
        if (d == null || d.isEmpty()) return;
        Notify.showEvent(this, d.get("title"), d.get("body"), d.get("open"), d.get("seq"));
    }

    @Override
    public void onNewToken(String token) {
        registerOnServer(getApplicationContext(), token);
    }

    /* получить FCM-токен и зарегистрировать на сервере (если сотрудник уже входил) */
    public static void registerFcm(final Context c) {
        try {
            FirebaseMessaging.getInstance().getToken().addOnCompleteListener(task -> {
                if (!task.isSuccessful() || task.getResult() == null) return;
                registerOnServer(c.getApplicationContext(), task.getResult());
            });
        } catch (Throwable ignored) { /* Firebase ещё не настроен — работает PollService */ }
    }

    static void registerOnServer(Context c, String fcm) {
        SharedPreferences p = c.getSharedPreferences("klio_staff", Context.MODE_PRIVATE);
        String tok = p.getString("token", "");
        if (tok.length() < 20) return;
        String known = p.getString("fcm_reg", "");
        if (fcm.equals(known)) return;
        new Thread(() -> {
            try {
                HttpURLConnection con = (HttpURLConnection) new URL("https://myclio.ru/api/manage.php").openConnection();
                con.setRequestMethod("POST");
                con.setConnectTimeout(8000);
                con.setReadTimeout(8000);
                con.setDoOutput(true);
                con.setRequestProperty("Content-Type", "application/json");
                con.setRequestProperty("X-Token", tok);
                byte[] body = ("{\"action\":\"push_register\",\"fcm\":\"" + fcm + "\"}").getBytes(StandardCharsets.UTF_8);
                OutputStream os = con.getOutputStream();
                os.write(body);
                os.close();
                int code = con.getResponseCode();
                con.disconnect();
                if (code == 200) {
                    p.edit().putString("fcm_reg", fcm).apply();
                }
            } catch (Exception ignored) {}
        }).start();
    }
}
