"""Package owner and employee test clients with the original owner home screen."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import zipfile

root = Path(__file__).resolve().parents[1]
out = Path(os.environ['APK_OUTPUT']).resolve()
out.mkdir(parents=True, exist_ok=True)
sdk = Path(os.environ['ANDROID_BUILD_TOOLS'])
source = root/'android/src/ru/myclio/mobile/SalonActivity.java'
host = b'https://test.ca904736.tw1.ru'
def run(*command, **kwargs):
    subprocess.run(command, check=True, **kwargs)

with tempfile.TemporaryDirectory() as temp:
    tmp = Path(temp)
    classes = tmp/'classes'
    classes.mkdir()
    if os.environ.get('ECJ_JAR'):
        run('java','-jar',os.environ['ECJ_JAR'],'-1.6','-proc:none','-cp',os.environ['ANDROID_JAR'],'-d',classes,source)
        run('java','-cp',os.environ['DX_JAR'],'com.android.dx.command.Main','--dex','--output='+str(tmp/'classes.dex'),classes)
    else:
        run('javac','-source','8','-target','8','-cp',os.environ['ANDROID_JAR'],'-d',classes,source)
        run(sdk/'d8','--lib',os.environ['ANDROID_JAR'],'--min-api','26','--output',tmp,*classes.rglob('*.class'))
    for role,label in [('owner','Владелец'),('employee','Сотрудник')]:
        build=tmp/role
        assets=build/'assets'
        assets.mkdir(parents=True)
        for folder in (['comms','manage'] if role=='owner' else ['comms','employee']):
            shutil.copytree(root/folder,assets/folder)
        if role=='owner':
            with zipfile.ZipFile(root/'app/klio.apk') as original:
                for item in original.namelist():
                    if item.startswith('assets/app/') and not item.endswith('/'):
                        p=build/item
                        p.parent.mkdir(exist_ok=True,parents=True)
                        body=original.read(item)
                        if p.suffix=='.html':
                            body=body.replace(b'https://myclio.ru',host)
                        p.write_bytes(body)
            shutil.copyfile(root/'app/manage.html',assets/'app/manage.html')
        res=build/'res/drawable'
        res.mkdir(parents=True)
        shutil.copyfile(root/'app/icon-192.png',res/'icon.png')
        manifest=build/'AndroidManifest.xml'
        manifest.write_text(f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="ru.myclio.{role}.preview" android:versionCode="2" android:versionName="1.1-test">
<uses-sdk android:minSdkVersion="26" android:targetSdkVersion="32"/>
<uses-permission android:name="android.permission.INTERNET"/><uses-permission android:name="android.permission.RECORD_AUDIO"/><uses-permission android:name="android.permission.MODIFY_AUDIO_SETTINGS"/>
<application android:label="КЛИО · {label} (тест)" android:allowBackup="false" android:usesCleartextTraffic="false" android:icon="@drawable/icon" android:theme="@android:style/Theme.Material.Light.NoActionBar"><activity android:name="ru.myclio.mobile.SalonActivity" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity></application></manifest>''')
        raw=build/'raw.apk'
        run(sdk/'aapt','package','-f','-M',manifest,'-I',os.environ['ANDROID_RES'],'-S',res.parent,'-A',assets,'-F',raw)
        with zipfile.ZipFile(raw,'a') as archive:
            archive.write(tmp/'classes.dex','classes.dex')
        aligned=build/'aligned.apk'
        run(sdk/'zipalign','-f','4',raw,aligned)
        apk=out/f'Klio-{role.capitalize()}-Test-v2.apk'
        signer=['java','-cp',os.environ['APK_SIGNER_CP'],'com.android.apksigner.ApkSignerTool'] if 'APK_SIGNER_CP' in os.environ else [sdk/'apksigner']
        run(*signer,'sign','--ks',os.environ['APK_KEYSTORE'],'--ks-pass','file:'+os.environ['APK_PASSFILE'],'--out',apk,aligned)
        run(*signer,'verify','--verbose',apk)
