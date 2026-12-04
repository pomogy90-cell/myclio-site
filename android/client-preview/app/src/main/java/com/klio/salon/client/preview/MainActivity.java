package com.klio.salon.client.preview;
import android.app.Activity;
import android.Manifest;
import android.os.Build;
import android.content.pm.PackageManager;
import android.webkit.JavascriptInterface;
import com.google.firebase.FirebaseApp;
import com.google.firebase.messaging.FirebaseMessaging;
import android.content.Intent;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.webkit.CookieManager;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;
import java.io.ByteArrayInputStream;
import java.util.Collections;

public final class MainActivity extends Activity {
    private static final String HOST="klio-test.tw1.ru";
    private static final String HOME="https://"+HOST+"/app/index.html";
    private WebView web;
    private boolean openAccount(Intent i){return i!=null&&"account".equals(i.getStringExtra("open"));}
    private void refreshFcm(){if(!FirebaseApp.getApps(this).isEmpty())try{FirebaseMessaging.getInstance().getToken().addOnSuccessListener(t->ClientPushService.storeToken(this,t));}catch(Exception ignored){}}
    private final class ClientBridge {
        @JavascriptInterface public String token(){return ClientPushService.deviceToken(MainActivity.this);}
        @JavascriptInterface public void bind(String binding){ClientPushService.bind(MainActivity.this,binding);}
        @JavascriptInterface public void clear(){ClientPushService.clear(MainActivity.this);}
        @JavascriptInterface public void enable(){runOnUiThread(()->{if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},91);refreshFcm();});}
    }
    private boolean trusted(Uri u){
        return u!=null && "https".equals(u.getScheme()) && HOST.equals(u.getHost())
            && (u.getPort()==-1||u.getPort()==443)&&u.getUserInfo()==null;
    }
    private boolean clientPage(Uri u){
        if(!trusted(u))return false;
        String path=u.getPath();
        return path!=null&&(path.equals("/app/")||path.equals("/app/index.html"));
    }
    private WebResourceResponse deny(){return new WebResourceResponse("text/plain","UTF-8",403,"Forbidden",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));}
    @Override public void onCreate(Bundle state){
        super.onCreate(state);web=new WebView(this);setContentView(web);
        WebSettings s=web.getSettings();s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);
        s.setAllowFileAccess(false);s.setAllowContentAccess(false);s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setJavaScriptCanOpenWindowsAutomatically(false);
        CookieManager.getInstance().setAcceptCookie(true);CookieManager.getInstance().setAcceptThirdPartyCookies(web,false);
        web.addJavascriptInterface(new ClientBridge(),"KlioClientPush");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r){
                if(!r.isForMainFrame())return !trusted(r.getUrl());
                Uri u=r.getUrl();if(clientPage(u))return false;
                if("tel".equals(u.getScheme())&&u.getSchemeSpecificPart().matches("[+0-9 ()-]{3,24}")){
                    try{startActivity(new Intent(Intent.ACTION_DIAL,u));}catch(Exception e){Toast.makeText(MainActivity.this,"Нет приложения телефона",Toast.LENGTH_SHORT).show();}
                }else if("https".equals(u.getScheme())&&("wa.me".equals(u.getHost())||"yandex.ru".equals(u.getHost())||"maps.yandex.ru".equals(u.getHost()))){
                    try{startActivity(new Intent(Intent.ACTION_VIEW,u));}catch(Exception ignored){}
                }
                return true;
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest r){
                if(r.isForMainFrame()&&!clientPage(r.getUrl()))return deny();
                return trusted(r.getUrl())?null:deny();
            }
            @Override public void onReceivedSslError(WebView w,SslErrorHandler h,SslError e){h.cancel();}
            @Override public void onReceivedError(WebView w,WebResourceRequest r,WebResourceError e){if(r.isForMainFrame())Toast.makeText(MainActivity.this,"Тестовый сервер недоступен",Toast.LENGTH_LONG).show();}
        });
        refreshFcm();web.loadUrl(HOME+(openAccount(getIntent())?"?open=account":""));
    }
    @Override protected void onNewIntent(Intent intent){super.onNewIntent(intent);setIntent(intent);if(openAccount(intent)&&web!=null)web.loadUrl(HOME+"?open=account");}
    @Override protected void onResume(){super.onResume();refreshFcm();}
    @Override protected void onPause(){CookieManager.getInstance().flush();super.onPause();}
    @Override protected void onDestroy(){if(web!=null){web.stopLoading();web.destroy();web=null;}super.onDestroy();}
    @Override public void onBackPressed(){if(web.canGoBack())web.goBack();else super.onBackPressed();}
}
