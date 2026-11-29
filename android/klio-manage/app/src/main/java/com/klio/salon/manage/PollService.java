package com.klio.salon.manage;

import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.IBinder;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/* Резервный канал: опрос сервера каждые ~45 секунд.
   Работает, пока не настроен Firebase, и страхует на случай проблем с Google Play Services.
   Дубликаты отсекаются общим реестром показанных seq (Notify.markShown). */
public class PollService extends Service {
    private volatile boolean run = false;
    private Thread worker;

    public static Intent intent(Context c) { return new Intent(c, PollService.class); }

    public static void startIfReady(Context c) {
        SharedPreferences p = c.getSharedPreferences("klio_staff", Context.MODE_PRIVATE);
        if (p.getString("token", "").length() < 20) return;
        try {
            if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(intent(c));
            else c.startService(intent(c));
        } catch (Throwable ignored) {}
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        startForeground(1, Notify.syncNotification(this));
        if (worker == null || !worker.isAlive()) {
            run = true;
            worker = new Thread(this::loop, "klio-poll");
            worker.start();
        }
        return START_STICKY;
    }

    private void loop() {
        /* небольшая пауза после старта, чтобы сеть успела подняться */
        sleep(15000);
        while (run) {
            try { pollOnce(); } catch (Throwable ignored) {}
            sleep(45000);
        }
    }

    private void pollOnce() throws Exception {
        SharedPreferences p = getSharedPreferences("klio_staff", Context.MODE_PRIVATE);
        String tok = p.getString("token", "");
        if (tok.length() < 20) { stopSelf(); return; }
        long since = p.getLong("last_seq", -1);
        if (since < 0) {
            /* первый запуск: запоминаем текущую позицию, чтобы не завалить старыми событиями */
            long seq = fetchSeq(tok);
            if (seq >= 0) p.edit().putLong("last_seq", seq).apply();
            return;
        }
        HttpURLConnection con = (HttpURLConnection) new URL(
                "https://myclio.ru/api/manage.php?action=events&since=" + since).openConnection();
        con.setConnectTimeout(8000);
        con.setReadTimeout(8000);
        con.setRequestProperty("X-Token", tok);
        if (con.getResponseCode() != 200) { con.disconnect(); return; }
        String json = readAll(con.getInputStream());
        con.disconnect();
        JSONObject j = new JSONObject(json);
        if (!j.optBoolean("ok")) return;
        long seq = j.optLong("seq", since);
        JSONArray items = j.optJSONArray("items");
        if (items != null) {
            int shown = 0;
            for (int i = 0; i < items.length() && shown < 5; i++) {
                JSONObject ev = items.optJSONObject(i);
                if (ev == null) continue;
                String sSeq = ev.optString("seq", "");
                if (!Notify.markShown(this, sSeq)) continue;
                String title = ev.optString("title", "КЛИО");
                String body = ev.optString("info", "");
                String user = ev.optString("user", "");
                if (user.length() > 0 && !"Сайт".equals(user)) body += (body.length() > 0 ? "\n" : "") + "Кто: " + user;
                String open = "lead".equals(ev.optString("obj")) ? "lead:" + ev.optString("oid") : ev.optString("oid");
                String type = ev.optString("type", "");
                if ("delete".equals(type) || "lead_delete".equals(type)) open = "hist";
                showNow(this, title, body, open, sSeq);
                shown++;
            }
        }
        if (seq > since) p.edit().putLong("last_seq", seq).apply();
    }

    /* показать без повторной проверки дедупликации (она уже сделана выше) */
    private static void showNow(Context c, String title, String body, String open, String seq) {
        /* markShown уже проставлен: используем прямой показ */
        Notify.showRaw(c, title, body, open, seq);
    }

    private long fetchSeq(String tok) {
        try {
            HttpURLConnection con = (HttpURLConnection) new URL(
                    "https://myclio.ru/api/manage.php?action=events&since=2147483647").openConnection();
            con.setConnectTimeout(8000);
            con.setReadTimeout(8000);
            con.setRequestProperty("X-Token", tok);
            if (con.getResponseCode() != 200) { con.disconnect(); return -1; }
            String json = readAll(con.getInputStream());
            con.disconnect();
            return new JSONObject(json).optLong("seq", -1);
        } catch (Exception e) { return -1; }
    }

    private static String readAll(InputStream in) throws Exception {
        BufferedReader r = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8));
        StringBuilder sb = new StringBuilder();
        String line;
        while ((line = r.readLine()) != null) sb.append(line);
        r.close();
        return sb.toString();
    }

    private static void sleep(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException ignored) {}
    }

    @Override
    public void onDestroy() {
        run = false;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) { return null; }
}
