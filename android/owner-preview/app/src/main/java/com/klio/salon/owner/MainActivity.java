package com.klio.salon.owner;

import android.Manifest;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;
import java.util.Arrays;

public class MainActivity extends Activity {
    private WebView web;
    private ValueCallback<Uri[]> fileCb;
    private PermissionRequest microphone;
    private static final int REQ_FILE = 21, REQ_MIC = 22;
    private static final String HOST = "test.ca904736.tw1.ru";
    private static final String START = "file:///android_asset/app/owner.html";

    private boolean trusted(Uri uri) {
        return uri != null && "https".equals(uri.getScheme()) && HOST.equals(uri.getHost())
            && (uri.getPort() == -1 || uri.getPort() == 443) && uri.getUserInfo() == null;
    }
    private boolean trustedPage() {
        return web != null && web.getUrl() != null && trusted(Uri.parse(web.getUrl()));
    }
    private boolean navigate(Uri uri) {
        if (trusted(uri)) return false;
        String scheme = uri.getScheme();
        try {
            if ("tel".equals(scheme) && uri.getSchemeSpecificPart().matches("[+0-9 ()-]{3,24}")) {
                startActivity(new Intent(Intent.ACTION_DIAL, uri));
            } else if ("https".equals(scheme)) {
                startActivity(new Intent(Intent.ACTION_VIEW, uri));
            }
        } catch (Exception e) {
            Toast.makeText(this, "Не удалось открыть ссылку", Toast.LENGTH_SHORT).show();
        }
        return true;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);
        s.setAllowUniversalAccessFromFileURLs(false);
        s.setAllowFileAccessFromFileURLs(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setMediaPlaybackRequiresUserGesture(false);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView w, WebResourceRequest request) {
                if (!request.isForMainFrame()) return !trusted(request.getUrl());
                return navigate(request.getUrl());
            }
            @Override
            public boolean shouldOverrideUrlLoading(WebView w, String url) {
                return navigate(Uri.parse(url));
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView w, ValueCallback<Uri[]> cb, FileChooserParams p) {
                if (!trustedPage()) { cb.onReceiveValue(null); return true; }
                if (fileCb != null) { fileCb.onReceiveValue(null); }
                fileCb = cb;
                Intent i = p.createIntent();
                try { startActivityForResult(i, REQ_FILE); }
                catch (Exception e) { fileCb.onReceiveValue(null); fileCb = null; }
                return true;
            }
            @Override
            public void onPermissionRequest(PermissionRequest request) {
                if (!trusted(request.getOrigin()) || !trustedPage()
                    || !Arrays.asList(request.getResources()).contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) {
                    request.deny(); return;
                }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE}); return;
                }
                if (microphone != null) { request.deny(); return; }
                microphone = request;
                requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_MIC);
            }
            @Override
            public void onPermissionRequestCanceled(PermissionRequest request) {
                if (microphone == request) microphone = null;
            }
        });
        web.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String ua, String cd, String mime, long len) {
                Uri uri = Uri.parse(url);
                if (!trusted(uri) || !trustedPage()) return;
                try {
                    DownloadManager.Request r = new DownloadManager.Request(uri);
                    String cookie = CookieManager.getInstance().getCookie(url);
                    if (cookie != null) r.addRequestHeader("Cookie", cookie);
                    if (ua != null) r.addRequestHeader("User-Agent", ua);
                    String name = android.webkit.URLUtil.guessFileName(url, cd, mime);
                    name = name.replaceAll("[/\\\\]", "_");
                    r.setTitle(name);
                    r.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                    r.setDestinationInExternalFilesDir(MainActivity.this, Environment.DIRECTORY_DOWNLOADS, name);
                    ((DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE)).enqueue(r);
                } catch (Exception e) {
                    Toast.makeText(MainActivity.this, "Не удалось загрузить файл", Toast.LENGTH_LONG).show();
                }
            }
        });
        setContentView(web);
        if (savedInstanceState == null) web.loadUrl(START);
    }

    @Override
    public void onRequestPermissionsResult(int req, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(req, permissions, grants);
        if (req == REQ_MIC && microphone != null) {
            PermissionRequest pending = microphone;
            microphone = null;
            if (grants.length > 0 && grants[0] == PackageManager.PERMISSION_GRANTED
                && trusted(pending.getOrigin()) && trustedPage()) {
                pending.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
            } else pending.deny();
        }
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        super.onActivityResult(req, res, data);
        if (req == REQ_FILE && fileCb != null) {
            Uri[] out = null;
            if (res == RESULT_OK && data != null && trustedPage()) {
                String ds = data.getDataString();
                if (data.getClipData() != null) {
                    int n = data.getClipData().getItemCount();
                    out = new Uri[n];
                    for (int i = 0; i < n; i++) out[i] = data.getClipData().getItemAt(i).getUri();
                } else if (ds != null) out = new Uri[]{Uri.parse(ds)};
            }
            fileCb.onReceiveValue(out);
            fileCb = null;
        }
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) { web.goBack(); return; }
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
        if (web.restoreState(in) == null) web.loadUrl(START);
    }
    @Override
    protected void onDestroy() {
        if (microphone != null) { microphone.deny(); microphone = null; }
        if (fileCb != null) { fileCb.onReceiveValue(null); fileCb = null; }
        if (web != null) { web.stopLoading(); web.destroy(); web = null; }
        super.onDestroy();
    }
}
