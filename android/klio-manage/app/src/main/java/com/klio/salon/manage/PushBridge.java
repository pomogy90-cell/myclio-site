package com.klio.salon.manage;

import android.content.Context;
import android.content.SharedPreferences;
import android.webkit.JavascriptInterface;

/* Мост между модулем управления (JS) и нативными уведомлениями.
   manage.js вызывает KlioPush.setToken(token, имя) после входа. */
public class PushBridge {
    private final Context app;
    private final MainActivity act;

    public PushBridge(MainActivity c) { this.app = c.getApplicationContext(); this.act = c; }

    @JavascriptInterface
    public void setToken(String token, String name) {
        if (token == null || token.length() < 20) return;
        SharedPreferences p = app.getSharedPreferences("klio_staff", Context.MODE_PRIVATE);
        p.edit().putString("token", token).putString("name", name == null ? "" : name).apply();
        PollService.startIfReady(app);
        KlioFirebaseService.registerFcm(app);
    }

    @JavascriptInterface
    public void clearToken() {
        SharedPreferences p = app.getSharedPreferences("klio_staff", Context.MODE_PRIVATE);
        p.edit().remove("token").remove("name").apply();
        app.stopService(PollService.intent(app));
    }

    /* кнопка «← назад» в шапке модуля управления (manage.js): возврат на главный экран приложения */
    @JavascriptInterface
    public void goHome() {
        if (act != null) act.goHome();
    }
}
