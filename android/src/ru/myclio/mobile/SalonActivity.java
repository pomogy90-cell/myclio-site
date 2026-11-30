package ru.myclio.mobile;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.DialogInterface;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.webkit.*;
import android.widget.*;
import java.io.InputStream;

public class SalonActivity extends Activity {
    private static final String HOST="test.ca904736.tw1.ru";
    private WebView web;
    private PermissionRequest microphone;
    private boolean employee;
    private boolean trusted(Uri uri) {
        return "https".equals(uri.getScheme()) && HOST.equals(uri.getHost()) && (uri.getPort()==-1 || uri.getPort()==443);
    }
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        employee=getPackageName().contains("employee");
        web=new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.getSettings().setMediaPlaybackRequiresUserGesture(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view,String url) {
                Uri uri=Uri.parse(url);
                if("tel".equals(uri.getScheme()) && uri.getSchemeSpecificPart().matches("[+0-9 ()-]{3,24}")) {
                    Intent i=new Intent(Intent.ACTION_DIAL,uri); try{startActivity(i);}catch(android.content.ActivityNotFoundException missing){Toast.makeText(SalonActivity.this,"На устройстве нет приложения для звонков",Toast.LENGTH_LONG).show();}
                }
                return !trusted(uri);
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest req) {
                Uri uri=req.getUrl();
                if(!trusted(uri)) return new WebResourceResponse("text/plain","UTF-8",null);
                String path=uri.getPath();
                if(!"GET".equals(req.getMethod()) || path==null || path.contains("..") || !path.matches("/(employee|app|comms|manage)/[a-zA-Z0-9_./-]+"))return null;
                try{
                    InputStream in=getAssets().open(path.substring(1));
                    String mime=path.endsWith(".js")?"application/javascript":path.endsWith(".css")?"text/css":path.endsWith(".png")?"image/png":path.endsWith(".webp")?"image/webp":path.endsWith(".jpg")?"image/jpeg":"text/html";
                    return new WebResourceResponse(mime,"UTF-8",in);
                }catch(java.io.IOException missing){return null;}
            }
            @Override public void onReceivedHttpAuthRequest(WebView v,final HttpAuthHandler handler,String host,String realm){
                if(!HOST.equals(host)){handler.cancel();return;}
                final EditText user=new EditText(SalonActivity.this), pass=new EditText(SalonActivity.this);
                user.setHint("Логин стенда");pass.setHint("Пароль стенда");pass.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
                LinearLayout fields=new LinearLayout(SalonActivity.this);fields.setOrientation(1);fields.addView(user);fields.addView(pass);
                new AlertDialog.Builder(SalonActivity.this).setTitle("Доступ к тестовому стенду").setView(fields)
                    .setPositiveButton("Войти",new DialogInterface.OnClickListener(){public void onClick(DialogInterface d,int w){handler.proceed(user.getText().toString(),pass.getText().toString());}})
                    .setNegativeButton("Отмена",new DialogInterface.OnClickListener(){public void onClick(DialogInterface d,int w){handler.cancel();}}).setOnCancelListener(new DialogInterface.OnCancelListener(){public void onCancel(DialogInterface d){handler.cancel();}}).show();
            }
        });
        web.setWebChromeClient(new WebChromeClient(){
            @Override public void onPermissionRequest(PermissionRequest request){
                if(!trusted(request.getOrigin()) || !java.util.Arrays.asList(request.getResources()).contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)){request.deny();return;}
                if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED){request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});return;}
                if(microphone!=null)microphone.deny();microphone=request;requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},7);
            }
            @Override public void onPermissionRequestCanceled(PermissionRequest request){if(microphone==request)microphone=null;}
        });
        setContentView(web);web.loadUrl("https://"+HOST+(employee?"/employee/index.html":"/app/index.html"));
    }
    @Override public void onRequestPermissionsResult(int code,String[] perms,int[] grants){
        super.onRequestPermissionsResult(code,perms,grants);
        if(code==7 && microphone!=null){if(grants.length>0 && grants[0]==PackageManager.PERMISSION_GRANTED)microphone.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});else microphone.deny();microphone=null;}
    }
    @Override public void onBackPressed(){if(web.canGoBack())web.goBack();else super.onBackPressed();}
}
