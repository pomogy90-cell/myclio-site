package com.klio.salon.manage;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import java.util.HashSet;
import java.util.Set;

/* Каналы, дедупликация и показ системных уведомлений */
public class Notify {
    public static final String CH_EVENTS = "klio_events";
    public static final String CH_SYNC = "klio_sync";

    public static void channels(Context c) {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        NotificationChannel ev = new NotificationChannel(CH_EVENTS, "КЛИО · события салона", NotificationManager.IMPORTANCE_HIGH);
        ev.setDescription("Записи, заявки, оплаты и вознаграждения");
        ev.enableVibration(true);
        ev.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
        nm.createNotificationChannel(ev);
        NotificationChannel sync = new NotificationChannel(CH_SYNC, "КЛИО · фоновая синхронизация", NotificationManager.IMPORTANCE_MIN);
        sync.setDescription("Служебный канал: держит связь с сервером, чтобы уведомления приходили всегда");
        nm.createNotificationChannel(sync);
    }

    /* true — событие новое, можно показывать; false — уже показано */
    public static synchronized boolean markShown(Context c, String seq) {
        if (seq == null || seq.length() == 0 || "0".equals(seq)) return true;
        SharedPreferences p = c.getSharedPreferences("klio_staff", Context.MODE_PRIVATE);
        Set<String> seen = new HashSet<>(p.getStringSet("shown", new HashSet<String>()));
        if (seen.contains(seq)) return false;
        seen.add(seq);
        if (seen.size() > 120) { /* держим только хвост */
            Set<String> trimmed = new HashSet<>();
            long min = Long.MAX_VALUE;
            for (String s : seen) { try { min = Math.min(min, Long.parseLong(s)); } catch (Exception ignored) {} }
            for (String s : seen) { try { if (Long.parseLong(s) > min + 40) trimmed.add(s); } catch (Exception ignored) {} }
            seen = trimmed;
        }
        p.edit().putStringSet("shown", seen).apply();
        return true;
    }

    public static void showEvent(Context c, String title, String body, String open, String seq) {
        if (!markShown(c, seq)) return;
        showRaw(c, title, body, open, seq);
    }

    /* показ без проверки дедупликации (для PollService, где она уже выполнена) */
    public static void showRaw(Context c, String title, String body, String open, String seq) {
        if (title == null || title.length() == 0) title = "КЛИО";
        if (body == null) body = "";
        channels(c);

        Intent i = new Intent(c, MainActivity.class);
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        if (open != null && open.length() > 0) i.putExtra("open", open);
        int req = 7000;
        try { req += (int) (Long.parseLong(seq) % 1000); } catch (Exception ignored) {}
        PendingIntent pi = PendingIntent.getActivity(c, req, i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        Notification.Builder b = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(c, CH_EVENTS)
                : new Notification.Builder(c).setPriority(Notification.PRIORITY_HIGH).setDefaults(Notification.DEFAULT_ALL);
        b.setSmallIcon(R.drawable.ic_stat_klio)
         .setContentTitle(title)
         .setContentText(body)
         .setStyle(new Notification.BigTextStyle().bigText(body))
         .setContentIntent(pi)
         .setAutoCancel(true)
         .setShowWhen(true)
         .setVisibility(Notification.VISIBILITY_PUBLIC);
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        int id = 1000;
        try { id += (int) (Long.parseLong(seq) % 100000); } catch (Exception ignored) {}
        nm.notify(id, b.build());
    }

    public static Notification syncNotification(Context c) {
        channels(c);
        Notification.Builder b = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(c, CH_SYNC)
                : new Notification.Builder(c).setPriority(Notification.PRIORITY_MIN);
        b.setSmallIcon(R.drawable.ic_stat_klio)
         .setContentTitle("КЛИО · уведомления активны")
         .setContentText("Связь с сервером поддерживается")
         .setOngoing(true)
         .setShowWhen(false);
        return b.build();
    }
}
