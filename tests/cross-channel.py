"""Isolated localhost integration tests. No production credentials, endpoints or data."""
import datetime, http.cookiejar, json, os, pathlib, re, secrets, shutil, socket, subprocess, tempfile, time
import urllib.request, urllib.error, urllib.parse
root=pathlib.Path(__file__).resolve().parents[1]
passwords={x:secrets.token_urlsafe(24) for x in ("owner","admin","employee","other")}
with tempfile.TemporaryDirectory(prefix="klio-cross-") as temp:
    site=pathlib.Path(temp)/"htdocs"
    shutil.copytree(root,site,ignore=shutil.ignore_patterns(".git","data","content.json"))
    data=site/"api/data"; data.mkdir()
    service="Тестовая услуга"; direction="Маникюр"
    profiles=[{"id":mid,"name":name,"active":True,"configured":True,"services":[{"dir":direction,"name":service}]} for mid,name in (("test-master-a","Тест Мастер А"),("test-master-b","Тест Мастер Б"))]
    (site/"api/content.json").write_text(json.dumps({"prices":[{"cat":direction,"rows":[[service,"1000"]]}]},ensure_ascii=False))
    (data/"manage-meta.json").write_text(json.dumps({"master_profiles":profiles,"specialists":[p["name"] for p in profiles],"v":1},ensure_ascii=False))
    fixture=r'''
define('KLIO_ACCESS',true); require 'api/access.php';
$o=ka_bootstrap('owner-fixture',getenv('FIX_OWNER'),'Тест Владелец');
ka_create($o,['login'=>'admin-fixture','password'=>getenv('FIX_ADMIN'),'name'=>'Тест Админ','role'=>'administrator']);
ka_create($o,['login'=>'employee-fixture','password'=>getenv('FIX_EMPLOYEE'),'name'=>'Тест Мастер А','role'=>'employee','master_id'=>'test-master-a']);
ka_create($o,['login'=>'other-fixture','password'=>getenv('FIX_OTHER'),'name'=>'Тест Мастер Б','role'=>'employee','master_id'=>'test-master-b']);
'''
    subprocess.run(["php","-r",fixture],cwd=site,env=os.environ|{"FIX_"+k.upper():v for k,v in passwords.items()},check=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0)); port=sock.getsockname()[1]
    origin=f"http://127.0.0.1:{port}"
    server=subprocess.Popen(["php","-S",f"127.0.0.1:{port}","-t",str(site)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def request(path,payload=None,token=None,expect=200,opener=None,form=False,parse=True):
        headers={}
        if token: headers["X-Token"]=token
        body=None
        if payload is not None:
            body=(urllib.parse.urlencode(payload) if form else json.dumps(payload,ensure_ascii=False)).encode()
            headers["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
        req=urllib.request.Request(origin+path,data=body,headers=headers)
        try:
            with (opener or urllib.request).open(req,timeout=10) as res: status,raw=res.status,res.read()
        except AttributeError:
            try:
                with urllib.request.urlopen(req,timeout=10) as res: status,raw=res.status,res.read()
            except urllib.error.HTTPError as e: status,raw=e.code,e.read()
        except urllib.error.HTTPError as e: status,raw=e.code,e.read()
        assert status==expect,(path,status,expect,raw[:200])
        return json.loads(raw) if parse else raw.decode()
    def manage(action,token=None,body=None,expect=200,query=""):
        path="/api/manage.php"
        return request(path+"?action="+action+query if body is None else path,None if body is None else dict(body,action=action),token,expect)
    def login(role,aud):
        r=manage("login",body={"login":role+"-fixture","password":passwords[role],"audience":aud})
        assert r["ok"]
        return r["token"]
    def panel(path="/admin/index.php",payload=None):
        return request(path,payload,opener=browser,form=payload is not None,parse=False)
    def csrf(html):
        return re.search(r'name="csrf" value="([^"]+)"',html).group(1)
    def lead_ids(token,done=False):
        return {x["id"]:x for x in manage("leads",token,query="&done=1" if done else "")["leads"]}
    def contacts(token):
        return request("/api/comms.php",token=token)
    def signal(token,to,kind,payload,expect=200):
        return request("/api/comms.php",{"to":to,"kind":kind,"data":payload},token,expect)
    try:
        for i in range(50):
            try: urllib.request.urlopen(origin+"/",timeout=1).close();break
            except OSError: time.sleep(.1)
        owner=login("owner","management"); emp=login("employee","employee"); other=login("other","employee")
        browser=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        panel(payload={"action":"login","login":"admin-fixture","password":passwords["admin"],"csrf":csrf(panel())})
        h=panel("/admin/index.php?p=salon")
        admin=re.search(r'id="klioManage" data-token="([^"]+)"',h).group(1)
        assert manage("whoami",admin)["role"]=="administrator"
        assert manage("whoami",emp)["role"]=="employee"
        manage("state",expect=401);manage("access_list",emp,expect=403);manage("access_list",admin,expect=403)
        print("PASS login, real panel session and role boundaries",flush=True)
        assert len(request("/api/masters.php")["masters"])==2
        date=(datetime.date.today()+datetime.timedelta(days=1)).isoformat()
        lead=request("/api/lead.php",{"type":"Запись","page":"/","fields":{"Имя":"Тестовый клиент","Телефон":"70000000001","Мастер":profiles[0]["name"],"ID мастера":profiles[0]["id"],"Направление":direction,"Услуга":service,"Желаемая дата":date,"Желаемое время":"11:00"}})
        assert lead["status"]=="accepted"; lid=lead["id"]
        assert lid in lead_ids(owner) and lid in lead_ids(admin) and lid in lead_ids(emp) and lid not in lead_ids(other)
        assert lid in panel("/admin/index.php?p=leads")
        assert any(x["text"] for x in manage("employee_history",emp)["rows"])
        print("PASS website lead -> owner, admin panel and assigned employee only",flush=True)
        path="/admin/index.php?p=leads"
        def panel_status(status,action="lead_status"):
            page=panel(path)
            return panel(path,{"action":action,"id":lid,"st":status,"back":"index.php?p=leads","csrf":csrf(page)})
        panel_status("called")
        assert lid in lead_ids(owner) and lead_ids(emp)[lid]["status"]=="new"
        panel_status("booked")
        assert lid not in lead_ids(owner) and lid in lead_ids(owner,True) and lead_ids(emp)[lid]["status"]=="done"
        panel_status("new")
        assert lid in lead_ids(owner) and lead_ids(emp)[lid]["status"]=="new"
        print("PASS panel lead status changes and reopening propagate to both apps",flush=True)
        assert manage("cash_opening",owner,{"amount":0})["ok"]
        booking={"source_lead":lid,"client":"Тестовый клиент","phone":"70000000001","service":service,"dir":direction,"spec":profiles[0]["name"],"date":date,"start":"11:00","end":"12:00","price":1000}
        x=manage("save",emp,booking)["item"];bid=x["id"]
        assert manage("save",emp,booking)["item"]["id"]==bid
        assert manage("lead_done",emp,{"id":lid})["ok"]
        assert lid in lead_ids(owner,True) and lid in lead_ids(admin,True)
        assert bid in {z["id"] for z in manage("state",admin)["items"]}
        assert bid in {z["id"] for z in manage("state",owner)["items"]}
        assert bid not in {z["id"] for z in manage("state",other)["items"]}
        manage("save",other,dict(booking,id=bid),expect=403)
        manage("save",emp,dict(booking,id=bid,amount=1000,reward=400,pay="cash",done=True))
        assert manage("state",owner)["cash"]["balance"]==600
        assert manage("state",admin)["cash"]["balance"]==600
        manage("save",owner,dict(booking,source_lead="",spec=profiles[1]["name"],start="13:00",end="14:00",amount=1000,reward=400,pay="qr",done=True))
        assert manage("state",owner)["cash"]["balance"]==600
        assert manage("employee_payments",emp)["totals"]["reward"]==400
        print("PASS employee booking, idempotency, role isolation, cash and noncash sync",flush=True)
        o,a,e,b=[contacts(t) for t in (owner,admin,emp,other)]
        assert {o["me"],a["me"]}=={x["id"] for x in e["contacts"]}
        assert e["me"] in {x["id"] for x in a["contacts"]}
        assert signal(admin,e["me"],"message","Тест админ -> сотрудник")["ok"]
        assert signal(emp,a["me"],"message","Тест сотрудник -> админ")["ok"]
        assert signal(owner,e["me"],"message","Тест владелец -> сотрудник")["ok"]
        assert len([x for x in contacts(emp)["events"] if x["kind"]=="message"])==3
        assert contacts(other)["events"]==[]
        signal(emp,b["me"],"message","Недопустимый контакт",403)
        call="12345678-1234-1234-1234-123456789abc"
        assert signal(admin,e["me"],"offer",{"call":call,"sdp":"test-offer"})["ok"]
        assert signal(emp,a["me"],"answer",{"call":call,"sdp":"test-answer"})["ok"]
        assert signal(admin,e["me"],"ice",{"call":call,"candidate":{"candidate":"test"}})["ok"]
        assert signal(emp,a["me"],"end",{"call":call})["ok"]
        assert {"offer","answer","ice","end"}<={x["kind"] for x in contacts(admin)["events"]}
        print("PASS bidirectional messages and call signaling (not actual audio)",flush=True)
        devices={r:"fixture-token-"+r+"-"+"a"*32 for r in ("owner","admin","employee","other")}
        for role,token in zip(devices,(owner,admin,emp,other)):
            response=manage("push_register",token,{"fcm":devices[role]})
            assert response=={"ok":True,"delivery_enabled":False}
        manage("push_register",emp,{"fcm":"bad"},expect=400)
        manage("push_register",body={"fcm":devices["employee"]},expect=401)
        def targets(ev):
            code="define('KLIO_ACCESS',true); require 'api/access.php'; require 'api/push-routing.php'; echo json_encode(kp_targets(json_decode(stream_get_contents(STDIN),true)));"
            out=subprocess.check_output(["php","-r",code],cwd=site,input=json.dumps(ev).encode())
            return json.loads(out)
        t=targets({"obj":"lead","type":"lead_new","oid":lid,"spec_id":"test-master-a","seq":50})
        assert set(t)=={devices["owner"],devices["admin"],devices["employee"]}
        assert t[devices["employee"]]["role"]=="employee"
        assert set(targets({"obj":"cash","type":"cash_payout","seq":51}))=={devices["owner"]}
        assert set(targets({"obj":"booking","type":"spec_change","spec_id":"test-master-b","previous_spec_id":"test-master-a","seq":52}))==set(devices.values())
        t=targets({"obj":"comms","type":"call_offer","recipient":e["me"],"oid":"53","call_id":call,"t":int(time.time()),"info":"secret test content"})
        assert set(t)=={devices["employee"]} and t[devices["employee"]]["kind"]=="call" and t[devices["employee"]]["call_id"]==call
        assert "secret test content" not in json.dumps(t) and t[devices["employee"]]["open"]=="comms"
        assert set(targets({"obj":"comms","type":"message","recipient":o["me"],"oid":"54"}))=={devices["owner"]}
        assert manage("push_unregister",other,{"fcm":devices["employee"]})["ok"]
        assert devices["employee"] in targets({"obj":"comms","type":"message","recipient":e["me"],"oid":"55"})
        assert manage("push_register",other,{"fcm":devices["employee"]})["ok"]
        assert not targets({"obj":"comms","type":"message","recipient":e["me"],"oid":"56"})
        assert manage("logout",other,{})["ok"]
        assert not targets({"obj":"comms","type":"message","recipient":b["me"],"oid":"57"})
        print("PASS FCM routing by role and master, direct call recipient, logout, device rebinding, private payload",flush=True)
        before=(data/"leads.jsonl").read_bytes()
        panel_status("deleted","lead_delete")
        assert (data/"leads.jsonl").read_bytes()==before
        assert lid not in lead_ids(owner) and lid not in lead_ids(owner,True) and lid not in lead_ids(emp)
        assert lid not in panel(path)
        hist=[json.loads(line) for line in (data/"manage-history.jsonl").read_text().splitlines()]
        assert any(x["oid"]==lid and x["type"]=="lead_delete" for x in hist)
        seq=[x["seq"] for x in hist]
        assert seq==sorted(set(seq))
        print("PASS soft deletion, append-only lead and event history, monotonic sequence",flush=True)
    finally:
        server.terminate();server.wait(timeout=5)
