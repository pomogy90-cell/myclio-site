"""Install only a staging project's Android client resources from CI env.
Without config the APK compiles, but native FCM is deliberately inactive."""
import json, os, pathlib, sys, xml.etree.ElementTree as ET
role, project, package = sys.argv[1:]
dest=pathlib.Path(project)/"app/src/main"
raw=os.environ.get("KLIO_STAGING_"+role.upper()+"_GOOGLE_SERVICES_JSON","")
if not raw:
    print("FCM NOT CONFIGURED:",role)
else:
    j=json.loads(raw)
    expected=os.environ.get("KLIO_STAGING_FIREBASE_PROJECT_ID","")
    info=j["project_info"]
    if not expected or info["project_id"]!=expected:raise SystemExit("Unexpected Firebase project; refusing configuration")
    matches=[c for c in j["client"] if c["client_info"]["android_client_info"]["package_name"]==package]
    if len(matches)!=1:raise SystemExit("Staging Android app package not configured")
    c=matches[0]
    values={"google_app_id":c["client_info"]["mobilesdk_app_id"],"gcm_defaultSenderId":info["project_number"],"project_id":info["project_id"],"google_api_key":c["api_key"][0]["current_key"]}
    root=ET.Element("resources")
    for k,v in values.items():ET.SubElement(root,"string",name=k,translatable="false").text=str(v)
    p=dest/"res/values/klio_staging_firebase.xml";p.parent.mkdir(parents=True,exist_ok=True)
    ET.ElementTree(root).write(p,encoding="utf-8",xml_declaration=True)
    print("FCM staging client configured:",role)
import shutil
target=dest/"java/ru/klio/push";target.mkdir(parents=True,exist_ok=True)
for p in pathlib.Path(__file__).parent.glob("*.java"):shutil.copyfile(p,target/p.name)
