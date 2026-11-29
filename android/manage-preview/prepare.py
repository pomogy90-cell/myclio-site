from pathlib import Path
import base64,gzip,json,hashlib,zipfile,shutil,re
ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
OUT=HERE/'project'
HOST='ca904736.tw1.ru'
ORIGIN='https://'+HOST
sha=lambda b:hashlib.sha256(b).hexdigest()
raw=gzip.decompress(base64.b64decode((HERE/'original-source.json.gz.b64').read_text()))
assert sha(raw)=='009a97b648530daab8ce16f88ddb74c9f703298c693838567b179a23f8a2544f','Original Android source archive differs'
assert not OUT.exists()
OUT.mkdir()
for name,body in json.loads(raw).items():
    p=OUT/name
    assert p.resolve().is_relative_to(OUT.resolve())
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(body,encoding='utf-8')
def replace(p,old,new):
    p=OUT/p
    s=p.read_text()
    assert s.count(old)==1,(str(p),old,s.count(old))
    p.write_text(s.replace(old,new),encoding='utf-8')
apk=(ROOT/'app/klio.apk').read_bytes()
assert hashlib.sha1(b'blob '+str(len(apk)).encode()+b'\0'+apk).hexdigest()=='45a87a0e8b3471a4f631a68dc9691ca196077dca','Baseline APK differs'
AS=OUT/'app/src/main/assets'
with zipfile.ZipFile(ROOT/'app/klio.apk') as z:
    for name in z.namelist():
        if name.startswith('assets/app/') and not name.endswith('/'):
            p=OUT/'app/src/main'/name
            assert p.resolve().is_relative_to(AS.resolve())
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(z.read(name))
    icon=AS/'app/icon-192.png'
    assert icon.is_file()
    shutil.copyfile(icon,OUT/'app/src/main/res/drawable/ic_launcher.png')
home=AS/'app/index.html'
original=home.read_bytes()
assert sha(original)=='43cc6fc5771b385fff689e5db9b3ae26c537279c94834ae386d1f970d3af9713','Original home mismatch'
# The exact original HTML (including every CSS rule, text and navigation)
# is retained. Only the server origin is changed for isolation.
home.write_bytes(original.replace(b'https://myclio.ru',ORIGIN.encode()))
assert home.read_bytes().replace(ORIGIN.encode(),b'https://myclio.ru')==original
# The original splash is replaced only for the manage route by the integrated
# server-rendered CRM frontend, which has no custom visual redesign.
for name in ['app/manage.html','manage/manage.js','manage/manage.css','manage/finance.js','manage/finance.css','comms/comms.js','comms/comms.css','app/photo.js','app/profile.css','booking-catalog.js','img/klio-logo-200.jpg']:
    source=ROOT/name
    assert source.is_file(),name
    dest=AS/name
    dest.parent.mkdir(parents=True,exist_ok=True)
    body=source.read_bytes()
    if source.suffix in ('.js','.html','.css'):
        body=body.replace(b'https://www.myclio.ru',ORIGIN.encode()).replace(b'https://myclio.ru',ORIGIN.encode())
    dest.write_bytes(body)
assert (AS/'manage/manage.css').read_bytes()==(ROOT/'manage/manage.css').read_bytes()
p=AS/'manage/manage.js'
s=p.read_text()
# Keep all four original bottom tabs; put new modules in the existing menu.
lines=s.splitlines(keepends=True)
nav=[i for i,l in enumerate(lines) if "S.role==='owner'" in l and 'data-v="finance"' in l]
assert len(nav)==1
del lines[nav[0]]
s=''.join(lines)
anchor="""    '<button class="mng-menurow" data-klio-comms>'+IC.bell+'Сообщения и звонки</button>' +"""
assert s.count(anchor)==1
s=s.replace(anchor,anchor+"""
    (S.role==='owner' ? '<button class="mng-menurow" id="mshFinance">'+IC.bal+'Финансовый учёт</button>' +
      '<button class="mng-menurow" id="mshSite">'+IC.menu+'Управление сайтом</button>' : '') +""")
anchor="""  document.getElementById('mshSpec').onclick = function(){ sh.remove(); S.view = 'spec'; renderShell(); };"""
assert s.count(anchor)==1
s=s.replace(anchor,anchor+"""
  var f = document.getElementById('mshFinance');
  if(f) f.onclick=function(){sh.remove();S.view='finance';renderShell();};
  var site = document.getElementById('mshSite');
  if(site) site.onclick=function(){sh.remove();location.href='/admin/';};""")
# close the original menu when the existing communications dialog opens
start=s.index('function menuSheet(){')
end=s.index('/* нижняя навигация',start)
old="sh.onclick = function(e){ if (e.target === sh) sh.remove(); };"
assert s[start:end].count(old)==1
s=s[:start]+s[start:end].replace(old,"sh.onclick = function(e){ if (e.target === sh || e.target.closest('[data-klio-comms]')) sh.remove(); };")+s[end:]
p.write_text(s)
# The test build does not use any production Firebase configuration or keys.
replace('build.gradle',"    id 'com.google.gms.google-services' version '4.4.2' apply false\n",'')
replace('app/build.gradle',"    id 'com.google.gms.google-services'\n",'')
replace('app/build.gradle','applicationId "com.klio.salon.manage"','applicationId "com.klio.salon.manage.ownerpreview"')
replace('app/build.gradle','versionCode 7','versionCode 18')
replace('app/build.gradle','versionName "2.4"','versionName "2.4-v18-preview"')
replace('app/build.gradle',"    implementation 'com.google.firebase:firebase-messaging'","    implementation 'com.google.firebase:firebase-messaging'\n    implementation 'androidx.webkit:webkit:1.12.1'")
replace('app/src/main/AndroidManifest.xml','    <application\n','    <uses-permission android:name="android.permission.RECORD_AUDIO"/>\n    <uses-permission android:name="android.permission.MODIFY_AUDIO_SETTINGS"/>\n\n    <application\n')
replace('app/src/main/AndroidManifest.xml','android:label="КЛИО · Управление"','android:label="КЛИО · Владелец (тест)"')
replace('app/src/main/AndroidManifest.xml','android:allowBackup="true"','android:allowBackup="false"\n        android:usesCleartextTraffic="false"')
J=OUT/'app/src/main/java/com/klio/salon/manage'
for p in J.glob('*.java'):
    t=p.read_text()
    t=t.replace('https://myclio.ru',ORIGIN)
    if p.name in ['PollService.java','KlioFirebaseService.java']:
        t=t.replace('con.setConnectTimeout(8000);','con.setInstanceFollowRedirects(false);\n        con.setConnectTimeout(8000);')
    p.write_text(t)
# Only the existing Activity is extended, preserving lifecycle, home/back navigation,
# notification service and original PushBridge implementation.
p=J/'MainActivity.java'
t=p.read_text()
t=t.replace('import android.webkit.WebViewClient;','''import android.webkit.WebViewClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebResourceError;
import android.webkit.WebChromeClient;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.SslErrorHandler;
import android.net.http.SslError;
import android.app.AlertDialog;
import android.widget.Toast;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import java.util.Collections;
import java.util.Arrays;
import java.io.InputStream;
import java.io.ByteArrayInputStream;
import org.json.JSONObject;''')
t=t.replace('    private WebView web;','''    private WebView web;
    private static final String ORIGIN = "https://ca904736.tw1.ru";
    private static final String HOST = "ca904736.tw1.ru";
    private static final String HOME = ORIGIN + "/app/index.html";
    private static final String CRM = ORIGIN + "/app/manage.html";
    private PermissionRequest microphone;
    private ValueCallback<Uri[]> fileCb;
    private boolean errorShowing;
    private static final int REQ_MIC=43, REQ_FILE=44;

    private boolean trusted(Uri u) {
        return u!=null && "https".equals(u.getScheme()) && HOST.equals(u.getHost())
            && (u.getPort()==-1 || u.getPort()==443) && u.getUserInfo()==null;
    }
    private boolean trustedPage() { return web!=null && web.getUrl()!=null && trusted(Uri.parse(web.getUrl())); }
    private boolean trustedCrm() {
        if (!trustedPage()) return false;
        String p=Uri.parse(web.getUrl()).getPath();
        return "/app/manage.html".equals(p) || (p!=null && p.startsWith("/admin/"));
    }
    private boolean navigate(Uri u) {
        if (trusted(u)) {
            if ("/app/manage.html".equals(u.getPath()) && u.getQueryParameter("src")==null) {
                web.loadUrl(u.buildUpon().appendQueryParameter("src","app").build().toString());
                return true;
            }
            return false;
        }
        try {
            if ("tel".equals(u.getScheme()) && u.getSchemeSpecificPart().matches("[+0-9 ()-]{3,24}")) {
                startActivity(new Intent(Intent.ACTION_DIAL,u));
            } else if ("https".equals(u.getScheme())) {
                startActivity(new Intent(Intent.ACTION_VIEW,u));
            }
        } catch (Exception e) { Toast.makeText(this,"Не удалось открыть ссылку",Toast.LENGTH_SHORT).show(); }
        return true;
    }
    private WebResourceResponse blocked() {
        return new WebResourceResponse("text/plain","UTF-8",403,"Forbidden",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
    }
    private WebResourceResponse local(Uri u,String method) {
        String host=u.getHost();
        if (!trusted(u)) {
            // Keep the original fonts, but no production API or other embedded origins.
            if ("https".equals(u.getScheme()) && ("fonts.googleapis.com".equals(host)||"fonts.gstatic.com".equals(host))) return null;
            return blocked();
        }
        String p=u.getPath();
        if (p==null || !"GET".equals(method)) return null;
        if (p.contains("..") || p.contains("\\\\")) return blocked();
        // The APK controls its own asset cache; a stale service worker must not override CRM.
        if ("/app/sw.js".equals(p)) return blocked();
        // Always use the current isolated communication signaling client.
        if (p.startsWith("/comms/")) return null;
        if (!(p.matches("/app/(index\\\\.html|manage\\\\.html|photo\\\\.js|profile\\\\.css|icon-[0-9]+\\\\.png|apple-touch-icon\\\\.png|manifest\\\\.webmanifest|img/[A-Za-z0-9_.-]+)") ||
              p.matches("/(manage|comms)/[A-Za-z0-9_.-]+") ||
              p.matches("/img/[A-Za-z0-9_.-]+") || p.equals("/booking-catalog.js"))) return null;
        String asset=p.substring(1);
        InputStream in;
        try {
            try { in=getAssets().open(asset); }
            catch(java.io.IOException missing) {
                if(!p.startsWith("/img/")) return null;
                in=getAssets().open("app"+p);
            }
            String mime=p.endsWith(".html")?"text/html":p.endsWith(".js")?"application/javascript":p.endsWith(".css")?"text/css":
                p.endsWith(".jpg")?"image/jpeg":p.endsWith(".webp")?"image/webp":p.endsWith(".png")?"image/png":
                p.endsWith(".webmanifest")?"application/manifest+json":"application/octet-stream";
            return new WebResourceResponse(mime,"UTF-8",200,"OK",Collections.singletonMap("Cache-Control","no-store"),in);
        } catch (java.io.IOException missing) { return null; }
    }
    private void connectionError(String url,String detail) {
        if(errorShowing || isFinishing())return;
        errorShowing=true;
        new AlertDialog.Builder(this).setTitle("КЛИО · тестовый сервер")
          .setMessage(detail+"\\\\nРабочий сайт не используется.")
          .setPositiveButton("Повторить",(d,w)->web.loadUrl(url))
          .setNegativeButton("На главную",(d,w)->goHome())
          .setOnDismissListener(d->errorShowing=false).show();
    }
    private void installBridge() {
        if(!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER) ||
           !WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) return;
        PushBridge bridge=new PushBridge(this);
        WebViewCompat.addWebMessageListener(web,"KlioNative",Collections.singleton(ORIGIN),(v,msg,origin,main,reply)->{
            if(!main || !trusted(origin) || !trustedCrm())return;
            try{
                JSONObject j=new JSONObject(msg.getData());
                String op=j.optString("op");
                if("setToken".equals(op)) bridge.setToken(j.optString("token"),j.optString("name"));
                else if("clearToken".equals(op)) bridge.clearToken();
                else if("goHome".equals(op)) bridge.goHome();
            }catch(Exception ignored){}
        });
        WebViewCompat.addDocumentStartJavaScript(web,
            "if(window===window.top){window.KlioPush={setToken:function(t,n){KlioNative.postMessage(JSON.stringify({op:'setToken',token:t,name:n}));},clearToken:function(){KlioNative.postMessage(JSON.stringify({op:'clearToken'}));},goHome:function(){KlioNative.postMessage(JSON.stringify({op:'goHome'}));}};}",
            Collections.singleton(ORIGIN));
    }''')
old='''        s.setAllowFileAccess(true);
        s.setAllowUniversalAccessFromFileURLs(true);
        web.setWebViewClient(new WebViewClient());
        web.addJavascriptInterface(new PushBridge(this), "KlioPush");'''
assert t.count(old)==1
t=t.replace(old,'''        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);
        s.setAllowUniversalAccessFromFileURLs(false);
        s.setAllowFileAccessFromFileURLs(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setMediaPlaybackRequiresUserGesture(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r) {
                if(!r.isForMainFrame())return !trusted(r.getUrl());
                return navigate(r.getUrl());
            }
            @Override public boolean shouldOverrideUrlLoading(WebView w,String url) { return navigate(Uri.parse(url)); }
            @Override public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest r) { return local(r.getUrl(),r.getMethod()); }
            @Override public void onReceivedSslError(WebView w,SslErrorHandler h,SslError e) {
                h.cancel();
                if(e.getUrl()!=null && e.getUrl().equals(w.getUrl()) && !HOME.equals(e.getUrl()))
                    connectionError(e.getUrl(),"Сертификат HTTPS тестового сервера не прошёл проверку.");
            }
            @Override public void onReceivedError(WebView w,WebResourceRequest r,WebResourceError e) {
                if(r.isForMainFrame() && trusted(r.getUrl()) && !HOME.equals(r.getUrl().toString()))
                    connectionError(r.getUrl().toString(),"Нет соединения с тестовым сервером.");
            }
        });
        web.setWebChromeClient(new WebChromeClient(){
            @Override public void onPermissionRequest(PermissionRequest r) {
                if(!trusted(r.getOrigin()) || !trustedCrm() ||
                   !Arrays.asList(r.getResources()).contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) {r.deny();return;}
                if(checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED){
                    r.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});return;}
                if(microphone!=null){r.deny();return;}
                microphone=r;
                requestPermissions(new String[]{android.Manifest.permission.RECORD_AUDIO},REQ_MIC);
            }
            @Override public void onPermissionRequestCanceled(PermissionRequest r){if(microphone==r)microphone=null;}
            @Override public boolean onShowFileChooser(WebView w,ValueCallback<Uri[]> cb,FileChooserParams params){
                if(!trustedCrm()){cb.onReceiveValue(null);return true;}
                if(fileCb!=null)fileCb.onReceiveValue(null);
                fileCb=cb;
                try{startActivityForResult(params.createIntent(),REQ_FILE);}catch(Exception e){fileCb.onReceiveValue(null);fileCb=null;}
                return true;
            }
        });
        installBridge();''')
t=t.replace('"file:///android_asset/app/manage.html?open=" + Uri.encode(open)','CRM + "?src=app&open=" + Uri.encode(open)')
t=t.replace('"file:///android_asset/app/index.html"','HOME')
t=t.replace('        KlioFirebaseService.registerFcm(this);','        // Firebase requires a separate test registration; the original fallback remains.')
t=t.replace('    @Override\n    protected void onSaveInstanceState', '''    @Override public void onRequestPermissionsResult(int req,String[] permissions,int[] grants) {
        super.onRequestPermissionsResult(req,permissions,grants);
        if(req==REQ_MIC && microphone!=null){
            PermissionRequest r=microphone;microphone=null;
            if(grants.length>0 && grants[0]==PackageManager.PERMISSION_GRANTED && trustedCrm() && trusted(r.getOrigin()))
                r.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
            else r.deny();
        }
    }
    @Override protected void onActivityResult(int req,int res,Intent data){
        super.onActivityResult(req,res,data);
        if(req==REQ_FILE && fileCb!=null){
            fileCb.onReceiveValue(trustedCrm()?WebChromeClient.FileChooserParams.parseResult(res,data):null);
            fileCb=null;
        }
    }
    @Override protected void onDestroy(){
        if(microphone!=null){microphone.deny();microphone=null;}
        if(fileCb!=null){fileCb.onReceiveValue(null);fileCb=null;}
        super.onDestroy();
    }
    @Override
    protected void onSaveInstanceState''')
assert 'file:///android_asset' not in t
p.write_text(t)
# No production FCM traffic, even when original bridge receives a token.
p=J/'PushBridge.java'
t=p.read_text().replace('        KlioFirebaseService.registerFcm(app);','        // Separate Firebase test project must be configured before registering FCM.')
p.write_text(t)
# No credentials, copied API state, or original production endpoints.
assert not (OUT/'app/google-services.json').exists()
for p in list(J.glob('*.java'))+list(AS.rglob('*.js'))+list(AS.rglob('*.html')):
    assert 'https://myclio.ru' not in p.read_text(),p
print('Verified original source SHA256:',sha(raw))
print('Verified original home SHA256:',sha(original))
print('Original home changed only in test URL, all images from original APK.')
