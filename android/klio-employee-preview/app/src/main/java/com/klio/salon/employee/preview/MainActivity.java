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
public class MainActivity extends Activity {
 private static final String HOST="ca904736.tw1.ru";
 private static final String HOME="https://"+HOST+"/employee/";
 private WebView web;
 private PermissionRequest mic;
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
  web.loadUrl(HOME);
 }
 @Override protected void onDestroy(){if(mic!=null){mic.deny();mic=null;}if(web!=null){web.stopLoading();web.destroy();web=null;}super.onDestroy();
 }
 @Override public void onRequestPermissionsResult(int code,String[] p,int[] grants){super.onRequestPermissionsResult(code,p,grants);if(code==43&&mic!=null){if(grants.length>0&&grants[0]==PackageManager.PERMISSION_GRANTED&&web.getUrl()!=null&&employeePage(Uri.parse(web.getUrl())))mic.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});else mic.deny();mic=null;}}
 @Override public void onBackPressed(){if(web.canGoBack())web.goBack();else super.onBackPressed();}
}
