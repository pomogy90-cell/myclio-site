package com.klio.salon.manage;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

public class MainActivity extends Activity {
    private WebView web;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(true);
        s.setAllowUniversalAccessFromFileURLs(true);
        web.setWebViewClient(new WebViewClient());
        web.addJavascriptInterface(new PushBridge(this), "KlioPush");
        setContentView(web);

        askNotificationPermission();

        if (savedInstanceState == null) {
            web.loadUrl(urlForIntent(getIntent()));
        }
        /* если код доступа уже вводился — поднимаем фоновой канал уведомлений */
        PollService.startIfReady(this);
        KlioFirebaseService.registerFcm(this);
    }

    private String urlForIntent(Intent i) {
        String open = i != null ? i.getStringExtra("open") : null;
        if (open != null && open.length() > 0) {
            return "file:///android_asset/app/manage.html?open=" + Uri.encode(open);
        }
        return "file:///android_asset/app/index.html";
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        String open = intent != null ? intent.getStringExtra("open") : null;
        if (open != null && web != null) {
            web.loadUrl("file:///android_asset/app/manage.html?open=" + Uri.encode(open));
        }
    }

    private void askNotificationPermission() {
        if (Build.VERSION.SDK_INT >= 33) {
            if (checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 42);
            }
        }
    }

    /* Возврат на главный экран приложения. Вызывается из manage.js через KlioPush.goHome()
       и системной кнопкой «назад», когда открыт модуль управления (он грузится с сервера
       и не может сам уйти на file://). */
    public void goHome() {
        runOnUiThread(new Runnable() {
            @Override public void run() {
                web.loadUrl("file:///android_asset/app/index.html");
            }
        });
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) { web.goBack(); return; }
        String u = web != null ? web.getUrl() : null;
        if (u != null && u.contains("manage.html")) { goHome(); return; }
        super.onBackPressed();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onRestoreInstanceState(Bundle in) {
        super.onRestoreInstanceState(in);
        web.restoreState(in);
    }
}
