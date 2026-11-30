"""Extend the generated, verified original V17 owner project; do not alter original home."""
from pathlib import Path
import re
p=Path("android/manage-preview/project")
j=p/"app/src/main/java/com/klio/salon/manage"
m=p/"app/src/main/AndroidManifest.xml"
t=m.read_text()
assert ".KlioFirebaseService" in t
t=t.replace('android:name=".KlioFirebaseService"','android:name="ru.klio.push.KlioPushService"')
t=re.sub(r'<service\s+android:name="\.PollService"[^>]*/>','',t)
t=re.sub(r'<receiver\s+android:name="\.BootReceiver"[\s\S]*?</receiver>','',t)
assert ".PollService" not in t and ".BootReceiver" not in t
m.write_text(t)
a=j/"MainActivity.java";t=a.read_text()
t=t.replace("        PollService.startIfReady(this);","        ru.klio.push.KlioPushService.channels(this);")
assert "PollService.startIfReady(this)" not in t
a.write_text(t)
(j/"PushBridge.java").write_text('''package com.klio.salon.manage;
import android.webkit.JavascriptInterface;
import ru.klio.push.PushClient;
public class PushBridge {
    private final MainActivity act;
    public PushBridge(MainActivity c){act=c;}
    @JavascriptInterface public void setToken(String token,String name){PushClient.bind(act,token);}
    @JavascriptInterface public void clearToken(){PushClient.clear(act);}
    @JavascriptInterface public void goHome(){act.goHome();}
}
''')
g=p/"app/build.gradle";t=g.read_text()
assert 'versionCode 18' in t
g.write_text(t.replace('versionCode 18','versionCode 19').replace('2.4-v18-preview','2.5-v18-push-calls'))
