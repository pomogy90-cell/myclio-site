package com.klio.salon.employee.preview;
import android.app.Activity;
import android.os.Bundle;
import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.net.http.SslError;
import android.webkit.*;
import android.widget.Toast;
import java.io.ByteArrayInputStream;
import java.util.Collections;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import ru.klio.push.PushClient;
import ru.klio.push.KlioPushService;
import org.json.JSONObject;
public class MainActivity extends Activity {
 private static final String HOST="ca904736.tw1.ru";
 private static final String HOME="https://"+HOST+"/employee/";
 private WebView web;
 private PermissionRequest mic;
 private void installPush(){
  if(!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)||!WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT))return;
  WebViewCompat.addWebMessageListener(web,"KlioNative",Collections.singleton("https://"+HOST),(view,msg,origin,main,reply)->{
   if(!main||!trusted(origin)||web.getUrl()==null||!employeePage(Uri.parse(web.getUrl())))return;
   try{JSONObject j=new JSONObject(msg.getData());String op=j.optString("op");
    if("setToken".equals(op))PushClient.bind(this,j.optString("token"));
    else if("clearToken".equals(op))PushClient.clear(this);
    else if("restore".equals(op))reply.postMessage(new JSONObject().put("token",PushClient.token(this)).toString());
   }catch(Exception ignored){}
  });
  WebViewCompat.addDocumentStartJavaScript(web,"if(window===window.top){let done;KlioNative.onmessage=e=>{if(done){done(JSON.parse(e.data).token);done=null;}};window.KlioPush={setToken:t=>KlioNative.postMessage(JSON.stringify({op:'setToken',token:t})),clearToken:()=>KlioNative.postMessage(JSON.stringify({op:'clearToken'})),restoreToken:()=>new Promise(r=>{done=r;KlioNative.postMessage(JSON.stringify({op:'restore'}));setTimeout(()=>{if(done){done('');done=null;}},1500);})};}",Collections.singleton("https://"+HOST));
 }
 private void open(Intent intent){String target=intent==null?null:intent.getStringExtra("open");if(target!=null&&target.matches("[A-Za-z0-9:_-]{1,100}")){if("comms".equals(target)&&web.getUrl()!=null&&employeePage(Uri.parse(web.getUrl()))){web.evaluateJavascript("window.dispatchEvent(new Event('klio-open-comms'))",null);return;}web.loadUrl(HOME+"?open="+Uri.encode(target));}else web.loadUrl(HOME);}
 @Override protected void onNewIntent(Intent i){super.onNewIntent(i);setIntent(i);open(i);}
 private boolean trusted(Uri u){return u!=null && "https".equals(u.getScheme()) && HOST.equals(u.getHost()) && (u.getPort()==-1||u.getPort()==443) && u.getUserInfo()==null;}
 private boolean employeePage(Uri u){return trusted(u)&&u.getPath()!=null&&u.getPath().startsWith("/employee/");}
 private WebResourceResponse deny(){return new WebResourceResponse("text/plain","UTF-8",403,"Forbidden",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));}
 @Override public void onCreate(Bundle b){
  super.onCreate(b);
  web=new WebView(this);setContentView(web);
  WebSettings s=web.getSettings();s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);s.setAllowFileAccess(false);s.setAllowContentAccess(false);s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);s.setMediaPlaybackRequiresUserGesture(false);
  web.setWebViewClient(new WebViewClient(){
   @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r){Uri u=r.getUrl();if(employeePage(u))return false;if("tel".equals(u.getScheme())&&u.getSchemeSpecificPart().matches("[+0-9 ()-]{3,24}")){try{startActivity(new Intent(Intent.ACTION_DIAL,u));}catch(Exception e){Toast.makeText(MainActivity.this,"Нет приложения телефона",Toast.LENGTH_SHORT).show();}}return true;}
   @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest r){return trusted(r.getUrl())?null:deny();}
   @Override public void onReceivedSslError(WebView w,SslErrorHandler h,SslError e){h.cancel();}
   @Override public void onReceivedError(WebView w,WebResourceRequest r,WebResourceError e){if(r.isForMainFrame())Toast.makeText(MainActivity.this,"Нет соединения с тестовым сервером",Toast.LENGTH_LONG).show();}
  });
  web.setWebChromeClient(new WebChromeClient(){
   @Override public void onPermissionRequest(PermissionRequest r){runOnUiThread(()->{
    if(!trusted(r.getOrigin())||web.getUrl()==null||!employeePage(Uri.parse(web.getUrl()))||r.getResources().length!=1||!PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r.getResources()[0])){r.deny();return;}
    if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED)r.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});else{if(mic!=null)mic.deny();mic=r;requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},43);}
   });}
   @Override public void onPermissionRequestCanceled(PermissionRequest r){if(mic==r)mic=null;}
  });
  installPush();KlioPushService.channels(this);
  if(android.os.Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},42);
  open(getIntent());
 }
 @Override protected void onDestroy(){if(mic!=null){mic.deny();mic=null;}if(web!=null){web.stopLoading();web.destroy();web=null;}super.onDestroy();
 }
 @Override public void onRequestPermissionsResult(int code,String[] p,int[] grants){super.onRequestPermissionsResult(code,p,grants);if(code==43&&mic!=null){if(grants.length>0&&grants[0]==PackageManager.PERMISSION_GRANTED&&web.getUrl()!=null&&employeePage(Uri.parse(web.getUrl())))mic.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});else mic.deny();mic=null;}}
 @Override public void onBackPressed(){if(web.canGoBack())web.goBack();else super.onBackPressed();}
}
