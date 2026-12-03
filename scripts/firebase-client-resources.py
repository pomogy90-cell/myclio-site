"""Generate Android staging resources for exactly one package, never log API keys.
No service account file belongs here; no runtime network call is made."""
import json, os, pathlib, re, sys, xml.etree.ElementTree as ET
role,project,package=sys.argv[1:]
roles={"owner":"com.klio.salon.manage.ownerpreview","employee":"com.klio.salon.employee.preview","client":"com.klio.salon.client.preview"}
if roles.get(role)!=package:raise SystemExit("Role/package mismatch")
raw=os.environ.get("KLIO_STAGING_"+role.upper()+"_GOOGLE_SERVICES_JSON","") or os.environ.get("KLIO_STAGING_GOOGLE_SERVICES_JSON","")
expected=os.environ.get("KLIO_STAGING_FIREBASE_PROJECT_ID","") or ("klio-test-f6099" if raw else "")
if expected and expected!="klio-test-f6099":raise SystemExit("Unexpected staging Firebase project")
required=os.environ.get("KLIO_REQUIRE_STAGING_FCM","0")=="1"
dest=pathlib.Path(project)/"app/src/main/res/values/klio_staging_firebase.xml"
if not raw or not expected:
    if required or raw or expected:raise SystemExit("Incomplete staging Firebase configuration for "+role)
    if dest.exists():dest.unlink()
    print("FCM NOT CONFIGURED:",role);sys.exit(0)
if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]",expected):raise SystemExit("Invalid project ID")
try:
    j=json.loads(raw);info=j["project_info"];num=str(info["project_number"])
    if info["project_id"]!=expected or not re.fullmatch(r"\d{6,20}",num):raise ValueError()
    matches=[c for c in j["client"] if c["client_info"]["android_client_info"]["package_name"]==package]
    if len(matches)!=1:raise ValueError()
    c=matches[0];aid=c["client_info"]["mobilesdk_app_id"];key=c["api_key"][0]["current_key"]
    if not re.fullmatch(r"1:"+num+r":android:[a-fA-F0-9]+",aid) or not re.fullmatch(r"[A-Za-z0-9_-]{20,100}",key):raise ValueError()
except (KeyError,IndexError,TypeError,ValueError):
    raise SystemExit("Invalid Firebase Android configuration for "+role)
root=ET.Element("resources")
for k,v in {"google_app_id":aid,"gcm_defaultSenderId":num,"project_id":expected,"google_api_key":key}.items():
    ET.SubElement(root,"string",name=k,translatable="false").text=v
dest.parent.mkdir(parents=True,exist_ok=True)
ET.ElementTree(root).write(dest,encoding="utf-8",xml_declaration=True)
print("FCM staging Android resources configured:",role)
