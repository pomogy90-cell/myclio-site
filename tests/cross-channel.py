"""Isolated localhost integration tests. No production credentials, endpoints or data."""
import signal as process_signal
import concurrent.futures, datetime, http.cookiejar, json, os, pathlib, re, secrets, shutil, socket, subprocess, tempfile, time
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
    server=subprocess.Popen(["php","-S",f"127.0.0.1:{port}","-t",str(site)],env=os.environ|{"PHP_CLI_SERVER_WORKERS":"4","KLIO_STAGING_PUSH_ENABLED":"0"},start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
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
        # Real V4 account schema, private SQLite outside the document root.
        import hashlib, sqlite3
        private=site.parent/(".klio-client-"+hashlib.sha256(str(site/"api").encode()).hexdigest()[:16])
        private.mkdir(mode=0o700);store=private/"clients.sqlite"
        cid="a"*32;othercid="b"*32
        with sqlite3.connect(store) as db:
            db.executescript("CREATE TABLE clients(id TEXT PRIMARY KEY,phone TEXT UNIQUE NOT NULL,name TEXT NOT NULL,created INTEGER NOT NULL,consent_at INTEGER,birthday TEXT,reminders INTEGER,password_hash TEXT,login TEXT); CREATE TABLE client_gift_coupons(campaign TEXT,client_id TEXT,service TEXT,title TEXT,code TEXT UNIQUE,created_at INTEGER,expires TEXT,status TEXT,PRIMARY KEY(campaign,client_id,service));")
            db.executemany("INSERT INTO clients VALUES(?,?,?,?,?,?,?,?,?)",[(cid,"79000000001","Профиль А",1,1,"1990-01-01",1,"fixture-hash-A","fixture-login-A"),(othercid,"79000000002","Профиль Б",1,1,"",0,"fixture-hash-B","fixture-login-B")])
            db.executemany("INSERT INTO client_gift_coupons VALUES(?,?,?,?,?,?,?,?)",[("christmas-2026",cid,"pedicure","Скидка 20%","fixture-secret-code-A",1,"2099-01-01","active"),("christmas-2026",othercid,"massage","Скидка 15%","fixture-secret-code-B",1,"2099-01-01","active")])
        store_before=store.read_bytes()
        assert len(request("/api/masters.php")["masters"])==2
        date=(datetime.date.today()+datetime.timedelta(days=1)).isoformat()
        lead=request("/api/lead.php",{"type":"Запись","page":"/","fields":{"Имя":"Тестовый клиент","Телефон":"70000000001","Мастер":profiles[0]["name"],"ID мастера":profiles[0]["id"],"Направление":direction,"Услуга":service,"Желаемая дата":date,"Желаемое время":"11:00"}})
        assert lead["status"]=="accepted"; lid=lead["id"]
        # Only synthetic fixture: simulate a previously authenticated client ID.
        leadfile=data/"leads.jsonl";original=json.loads(leadfile.read_text().splitlines()[-1]);original["client_id"]=cid
        with leadfile.open("a") as f:f.write(json.dumps(original)+"\n")
        unrelated=dict(original,id="klio-unrelated-test",client_id=othercid,name="НЕ СВЯЗАННЫЙ КЛИЕНТ")
        guest=dict(original,id="klio-guest-test",client_id=None,name="ГОСТЕВАЯ ЗАЯВКА")
        with leadfile.open("a") as f:
            for item in (unrelated,guest):f.write(json.dumps(item)+"\n")
        def cp(t,kind="lead",id=lid,expect=200):
            return manage("client_profile",t,expect=expect,query="&kind="+kind+"&id="+id)
        for t in [owner,admin]:
            pr=cp(t)["profile"]
            assert pr["customer"]["name"]=="Профиль А" and pr["customer"]["id"]==cid
            assert {x["id"] for x in pr["requests"]}=={lid}
            assert len(pr["coupons"])==1 and pr["coupons"][0]["title"]=="Скидка 20%"
            assert "fixture-secret-code" not in json.dumps(pr) and "password_hash" not in json.dumps(pr) and "fixture-login" not in json.dumps(pr)
        cp(emp,expect=403);cp(other,expect=403);cp(None,expect=401)
        assert cp(admin,id="klio-guest-test")["profile"]["identity"]=="unlinked"
        assert len(cp(admin,id="klio-guest-test")["profile"]["requests"])==1
        assert "fixture-secret-code" not in panel("/admin/index.php?p=client&kind=lead&id="+lid)
        assert "Скидка 20%" in panel("/admin/index.php?p=client&kind=lead&id="+lid)
        assert store.read_bytes()==store_before
        print("PASS client profile uses stable ID only, exact V4 coupon schema, role isolation, no credential/code disclosure or database writes",flush=True)
        assert lid in lead_ids(owner) and lid in lead_ids(admin) and lid not in lead_ids(emp) and lid not in lead_ids(other)
        assert lid in panel("/admin/index.php?p=leads")
        livepath="/admin/index.php?p=leads&live=leads&st=new"
        request(livepath,expect=401)
        fragment=request(livepath,opener=browser)
        assert fragment["ok"] and lid in fragment["html"] and "data-confirm-lead" in fragment["html"]
        assert "klioManage" not in fragment["html"] and "<html" not in fragment["html"]
        unchanged=request(livepath+"&rev="+fragment["revision"],opener=browser)
        assert unchanged["revision"]==fragment["revision"] and "html" not in unchanged
        print("PASS authenticated filtered panel fragment, revision check and no token/full-page leakage",flush=True)
        assert not manage("employee_history",emp)["rows"]
        assert not manage("employee_notifications",emp)["rows"]
        print("PASS pending website lead visible to management only; no employee history or notifications",flush=True)
        path="/admin/index.php?p=leads"
        def panel_status(status,action="lead_status"):
            page=panel(path)
            return panel(path,{"action":action,"id":lid,"st":status,"back":"index.php?p=leads","csrf":csrf(page)})
        panel_status("called")
        assert lid in lead_ids(owner) and lid not in lead_ids(emp)
        panel_status("booked")
        assert lid in lead_ids(owner) and lid not in lead_ids(emp)
        panel_status("new")
        assert lid in lead_ids(owner) and lid not in lead_ids(emp)
        print("PASS marking a lead booked without an actual calendar entry cannot confirm it",flush=True)
        assert manage("cash_opening",owner,{"amount":0})["ok"]
        booking={"source_lead":lid,"client":"Тестовый клиент","phone":"70000000001","service":service,"dir":direction,"spec":profiles[0]["name"],"date":date,"start":"11:00","end":"12:00","price":1000}
        manage("save",emp,booking,expect=403)
        manage("lead_done",emp,{"id":lid},expect=403)
        x=manage("save",admin,booking)["item"];bid=x["id"]
        assert manage("save",owner,booking)["item"]["id"]==bid
        assert lid not in lead_ids(emp)
        assert bid in {z["id"] for z in manage("state",emp)["items"]}
        assert lid in lead_ids(owner,True) and lid in lead_ids(admin,True)
        assert bid in {z["id"] for z in manage("state",admin)["items"]}
        assert bid in {z["id"] for z in manage("state",owner)["items"]}
        assert bid not in {z["id"] for z in manage("state",other)["items"]}
        manage("save",other,dict(booking,id=bid),expect=403)
        stale_v=next(z["v"] for z in manage("state",emp)["items"] if z["id"]==bid)
        changed=manage("save",owner,dict(booking,id=bid,comment="Правка владельца",expected_v=stale_v))["item"]
        assert changed["v"]>stale_v
        manage("save",emp,dict(booking,id=bid,expected_v=stale_v,comment="Устаревшая правка"),expect=409)
        assert next(z for z in manage("state",emp)["items"] if z["id"]==bid)["comment"]=="Правка владельца"
        manage("save",emp,dict(booking,id=bid,expected_v=changed["v"],comment="Правка владельца",amount=1000,reward=400,pay="cash",done=True))
        print("PASS employee stale revision is rejected and current revision can record payment",flush=True)
        assert manage("state",owner)["cash"]["balance"]==600
        assert manage("state",admin)["cash"]["balance"]==600
        manage("save",owner,dict(booking,source_lead="",spec=profiles[1]["name"],start="13:00",end="14:00",amount=1000,reward=400,pay="qr",done=True))
        assert manage("state",owner)["cash"]["balance"]==600
        assert manage("employee_payments",emp)["totals"]["reward"]==400
        pr=cp(admin,"booking",bid)["profile"]
        assert pr["customer"]["id"]==cid and pr["summary"]["completed"]==1 and pr["summary"]["paid"]==1000
        assert len(pr["visits"])==1 and pr["visits"][0]["id"]==bid
        assert "reward" not in json.dumps(pr) and store.read_bytes()==store_before
        print("PASS profile from calendar includes exact linked completed visit and client payment, not master reward",flush=True)
        print("PASS employee booking, idempotency, role isolation, cash and noncash sync",flush=True)
        # Step 3: real HTTP routes, two staff accounts, isolated data, concurrent workers.
        def availability(mid=profiles[0]["id"],day=date,start="10:30"):
            q=urllib.parse.urlencode({"master_id":mid,"direction":direction,"service":service,"date":day,"time":start})
            return request("/api/availability.php?"+q)
        assert availability()["available"] is None
        assert availability(start="11:00")["reason"]=="slot_busy"
        m=manage("meta",owner)["meta"]
        for p in m["master_profiles"]:p["services"][0]["duration_minutes"]=60
        manage("save_meta",owner,{"master_profiles":m["master_profiles"],"meta_v":m["v"]})
        m=manage("meta",owner)["meta"]
        for p in m["master_profiles"]:p["services"][0].pop("duration_minutes")
        manage("save_meta",owner,{"master_profiles":m["master_profiles"],"meta_v":m["v"]})
        assert availability()["reason"]=="slot_busy" and availability()["duration_minutes"]==60
        assert availability(start="12:00")["available"] is True
        assert availability(start="20:30")["reason"]=="outside_shift"
        assert not availability(start="12:00")["reserved"]
        assert set(availability(start="12:00"))<={"ok","available","reason","schedule_basis","duration_minutes","end","reserved"}
        print("PASS public availability uses server duration, detects partial overlap, allows adjacent slots, preserves duration and exposes no client data",flush=True)
        nolead=dict(booking,source_lead="")
        for t in [owner,admin,emp]:
            manage("save",t,dict(nolead,start="10:30",end="11:30"),expect=409)
        assert manage("save",owner,dict(nolead,start="12:00",end="12:30"))["ok"]
        day=(datetime.date.today()+datetime.timedelta(days=2)).isoformat()
        (data/"employee-shifts.json").write_text(json.dumps({profiles[0]["id"]:[{"date":date,"working":True,"start":"10:00","end":"21:00"},{"date":day,"working":False}]}))
        assert availability(day=day)["reason"]=="outside_shift"
        for t in [owner,admin,emp]:manage("save",t,dict(nolead,date=day,start="14:00",end="15:00"),expect=422)
        assert manage("save",owner,dict(nolead,date=day,spec=profiles[1]["name"],start="14:00",end="15:00"))["ok"]
        manage("save",owner,dict(nolead,date="2027-02-30"),expect=400)
        print("PASS owner, administrator and employee share overlap and shift rules; independent masters and invalid date",flush=True)
        before=(data/"bookings.json").read_bytes()
        race=dict(nolead,start="15:00",end="16:00")
        def race_save(t):
            h={"X-Token":t,"Content-Type":"application/json"}
            req=urllib.request.Request(origin+"/api/manage.php",data=json.dumps(dict(race,action="save")).encode(),headers=h)
            try:
                with urllib.request.urlopen(req,timeout=10) as res:return res.status,json.loads(res.read())
            except urllib.error.HTTPError as e:return e.code,json.loads(e.read())
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            result=list(pool.map(race_save,[owner,admin,emp,owner,admin,emp,owner,admin]))
        assert [s for s,_ in result].count(200)==1 and [s for s,_ in result].count(409)==7,result
        winner=next(x["item"] for s,x in result if s==200)
        assert len([x for x in manage("state",owner)["items"] if x.get("start")=="15:00" and x.get("date")==date])==1
        manage("save",owner,dict(race,id=winner["id"],state="canceled"))
        replacement=manage("save",admin,race)["item"]
        manage("save",owner,dict(race,id=winner["id"]),expect=409)
        manage("save",owner,dict(race,id=replacement["id"],comment="Комментарий"))
        manage("delete",owner,{"id":replacement["id"]})
        assert availability(start="15:00")["available"] is True
        assert manage("save",emp,race)["ok"]
        print("PASS eight simultaneous confirmed saves: one success; cancellation/delete release; reopening rechecks; unchanged edits remain possible",flush=True)
        # Distinct public requests remain accepted at the same or already occupied time.
        leadfile=data/"leads.jsonl"
        oldrows=[json.loads(l) for l in leadfile.read_text().splitlines()]
        for row in oldrows:row["ts"]=1
        leadfile.write_text("".join(json.dumps(row)+"\n" for row in oldrows))
        oldbytes=leadfile.read_bytes()
        def public_request(i):
            payload={"type":"Запись","page":"app" if i%2 else "#page-zapis","fields":{"Имя":"Клиент "+str(i),"Телефон":"790000000"+str(10+i),"Мастер":profiles[0]["name"],"ID мастера":profiles[0]["id"],"Направление":direction,"Услуга":service,"Желаемая дата":date,"Желаемое время":"15:30"}}
            return request("/api/lead.php",payload)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            accepted=list(pool.map(public_request,range(8)))
        ids={x["id"] for x in accepted}
        assert len(ids)==8 and all(x["booking_state"]=="pending_confirmation" and x["callback_minutes"]==20 for x in accepted)
        assert leadfile.read_bytes().startswith(oldbytes)
        assert ids<=set(lead_ids(owner)) and ids<=set(lead_ids(admin)) and not ids&set(lead_ids(emp))
        assert all(i in panel("/admin/index.php?p=leads") for i in ids)
        assert not any("Клиент " in r["text"] for r in manage("employee_notifications",emp)["rows"])
        first=accepted[0]["id"]
        manage("save",emp,dict(nolead,source_lead=first,start="17:00",end="18:30"),expect=403)
        manage("save",admin,dict(nolead,source_lead=first,start="15:30",end="17:00"),expect=409)
        confirmed=manage("save",admin,dict(nolead,source_lead=first,start="17:00",end="18:30"))["item"]
        assert confirmed["source_lead"]==first and confirmed["client"]=="Клиент 0"
        assert first not in lead_ids(owner) and first in lead_ids(owner,True)
        pending=request("/admin/index.php?p=leads&live=leads&st=new",opener=browser)["html"]
        processed=request("/admin/index.php?p=leads&live=leads&st=booked",opener=browser)["html"]
        assert first not in pending and first in processed and "17:00–18:30" in processed and "Открыть запись" in processed
        print("PASS panel fragment updates confirmed status and exact interval while keeping filters",flush=True)
        assert ids-{first}<=set(lead_ids(owner)) and ids-{first}<=set(lead_ids(admin))
        assert confirmed["id"] in {x["id"] for x in manage("state",emp)["items"]}
        assert confirmed["id"] not in {x["id"] for x in manage("state",other)["items"]}
        assert manage("save",owner,dict(nolead,source_lead=first,start="17:00",end="18:30"))["item"]["id"]==confirmed["id"]
        print("PASS 8 distinct simultaneous requests at occupied time; all retained, management-only, confirmation assigns one actual interval and seven remain pending",flush=True)
        assert confirmed["confirmation"]["requested_time"]=="15:30" and confirmed["confirmation"]["by"]=="Тест Админ"
        assert lead_ids(owner,True)[first]["booking_id"]==confirmed["id"]
        assert lead_ids(admin,True)[first]["booking_state"]=="confirmed"
        before=leadfile.read_bytes()
        # Same request confirmed by two management accounts at competing intervals.
        second=accepted[1]["id"]
        def confirm_race(i):
            return manage("save",owner if i%2 else admin,dict(nolead,source_lead=second,start="10:00" if i%2 else "19:00",end="10:30" if i%2 else "19:30"))["item"]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(confirm_race,range(8)))
        assert len({x["id"] for x in results})==1
        assert len({x["start"] for x in results})==1
        linked=results[0]
        assert linked["source_lead"]==second
        hist=lambda:[json.loads(l) for l in (data/"manage-history.jsonl").read_text().splitlines()]
        assert len([e for e in hist() if e.get("event_key")=="lead-confirmation:"+second])==1
        assert leadfile.read_bytes()==before
        print("PASS concurrent confirmations across owner and administrator create exactly one linked booking and one audit event",flush=True)
        # Cancel/reopen and delete preserve original association. A retry cannot
        # recreate the deleted calendar entry or overwrite a different client.
        manage("save",owner,dict(nolead,id=linked["id"],source_lead=first,client=linked["client"],phone=linked["phone"],start=linked["start"],end=linked["end"],state="canceled"))
        assert lead_ids(owner,True)[second]["booking_state"]=="canceled"
        manage("save",admin,dict(nolead,id=linked["id"],client=linked["client"],phone=linked["phone"],start=linked["start"],end=linked["end"]))
        assert lead_ids(owner,True)[second]["booking_state"]=="confirmed"
        manage("delete",owner,{"id":linked["id"]})
        assert lead_ids(owner,True)[second]["booking_state"]=="deleted"
        assert lead_ids(owner,True)[second]["booking_id"]==linked["id"]
        manage("save",owner,dict(nolead,source_lead=second,start="19:00",end="19:30"),expect=409)
        assert leadfile.read_bytes()==before
        print("PASS cancellation, reopening, deletion and stale retries retain source identity; deleted booking cannot be recreated",flush=True)
        # Actual interrupted status/event storage, not mocked response. Restore
        # the synthetic fixture after confirmation, then recover via state poll.
        third=accepted[2]["id"];mapfile=data/"manage-leads.json";eventfile=data/"manage-events.json"
        prior_map=mapfile.read_bytes();prior_event=eventfile.read_bytes()
        # A directory target blocks atomic status rename while raw status reads
        # would fail, so test event outage separately from projection recovery.
        eventfile.write_text("{invalid")
        deferred=manage("save",admin,dict(nolead,source_lead=third,start="19:30",end="20:00"))["item"]
        assert deferred["source_lead"]==third and deferred.get("confirmation_event")
        assert not [e for e in hist() if e.get("event_key")=="lead-confirmation:"+third]
        # Simulate loss of the derived status checkpoint after a committed booking.
        mapfile.write_bytes(prior_map)
        assert third in lead_ids(owner,True) and third not in lead_ids(admin)
        assert third in panel("/admin/index.php?p=leads")
        eventfile.write_bytes(prior_event)
        manage("state",owner)
        assert len([e for e in hist() if e.get("event_key")=="lead-confirmation:"+third])==1
        assert manage("save",owner,dict(nolead,source_lead=third,start="19:30",end="20:00"))["item"]["id"]==deferred["id"]
        assert len([e for e in hist() if e.get("event_key")=="lead-confirmation:"+third])==1
        assert leadfile.read_bytes()==before
        print("PASS committed booking survives missing status checkpoint and event outage; later poll restores event exactly once",flush=True)
        # Recover a history append that completed before the ring update.
        oldring=eventfile.read_bytes()
        fourth=accepted[3]["id"]
        fourth_booking=manage("save",owner,dict(nolead,source_lead=fourth,start="20:00",end="20:30"))["item"]
        bkfile=data/"bookings.json";bdata=json.loads(bkfile.read_text())
        e=next(e for e in hist() if e.get("event_key")=="lead-confirmation:"+fourth)
        for row in bdata["items"]:
            if row["id"]==fourth_booking["id"]:row["confirmation_event"]={k:v for k,v in e.items() if k!="seq"}
        bkfile.write_text(json.dumps(bdata));eventfile.write_bytes(oldring)
        manage("state",owner)
        assert len([x for x in hist() if x.get("event_key")==e["event_key"]])==1
        assert json.loads(eventfile.read_text())["seq"]>=e["seq"]
        assert not any("confirmation_event" in row for row in json.loads(bkfile.read_text())["items"])
        print("PASS recovery after history append but before ring checkpoint does not duplicate event and repairs sequence",flush=True)
        bookfile=data/"bookings.json";saved=bookfile.read_bytes()
        bookfile.write_text("{invalid")
        manage("save",owner,dict(nolead,start="18:00",end="19:00"),expect=503)
        q=urllib.parse.urlencode({"master_id":profiles[0]["id"],"direction":direction,"service":service,"date":date,"time":"18:00"})
        request("/api/availability.php?"+q,expect=503)
        assert bookfile.read_text()=="{invalid"
        bookfile.write_bytes(saved)
        print("PASS corrupted calendar fails closed without overwriting records",flush=True)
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
        if os.environ.get("KLIO_STAGE9")=="1":
            import uuid, sqlite3, hashlib
            call2=str(uuid.uuid4()); unrelated=str(uuid.uuid4())
            signal(emp,o["me"],"answer",{"call":unrelated,"sdp":"unexpected"},404)
            first=signal(owner,e["me"],"offer",{"call":call2,"sdp":"offer fixture"})
            dup=signal(owner,e["me"],"offer",{"call":call2,"sdp":"offer fixture"})
            assert first["id"]==dup["id"] and dup["replayed"]
            signal(admin,e["me"],"offer",{"call":str(uuid.uuid4()),"sdp":"busy"},409)
            signal(admin,e["me"],"end",{"call":call2},403)
            signal(owner,e["me"],"answer",{"call":call2,"sdp":"wrong direction"},409)
            signal(emp,o["me"],"ice",{"call":call2,"candidate":{"candidate":"before answer"}},409)
            signal(emp,o["me"],"answer",{"call":call2,"sdp":"valid answer"})
            assert contacts(emp)["active_calls"][call2]=="answered"
            signal(emp,o["me"],"heartbeat",{"call":call2})
            signal(emp,o["me"],"end",{"call":call2})
            signal(owner,e["me"],"ice",{"call":call2,"candidate":{"candidate":"late"}},409)
            signal(owner,e["me"],"heartbeat",{"call":call2},409)
            assert call2 not in contacts(emp)["active_calls"]
            expired=str(uuid.uuid4())
            signal(owner,e["me"],"offer",{"call":expired,"sdp":"expired"})
            dbpath=site.parent/(".clio-comms-staging-"+hashlib.sha256(str(site/"api").encode()).hexdigest()[:16])/"messages.sqlite"
            with sqlite3.connect(dbpath) as d:d.execute("UPDATE calls_v18 SET expires=? WHERE call_id=?",(int(time.time())-1,expired))
            signal(emp,o["me"],"answer",{"call":expired,"sdp":"late"},409)
            assert expired not in contacts(emp)["active_calls"]
            racing=[(owner,o["me"],e["me"]),(admin,a["me"],e["me"])]
            def race(entry):
                tok,src,dest=entry;cid=str(uuid.uuid4())
                try:return (tok,dest,cid,signal(tok,dest,"offer",{"call":cid,"sdp":"race"}))
                except AssertionError as ex:
                    assert ex.args[0][1]==409;return None
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                rs=list(pool.map(race,racing))
            assert sum(v is not None for v in rs)==1
            tok,dest,cid,_=next(v for v in rs if v)
            signal(tok,dest,"end",{"call":cid})
            print("PASS stage9 call state: duplicate, foreign call, busy, wrong answer, late signals, expiry, heartbeat, concurrent offer",flush=True)

        # Exercise the actual application JS and the real localhost signaling API.
        # The receiver is closed until the call has already been placed.
        if os.environ.get("KLIO_BROWSER_COMMS")=="1":
            from playwright.sync_api import sync_playwright, expect
            with sync_playwright() as pw:
                br=pw.chromium.launch(headless=True,args=["--no-sandbox","--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--autoplay-policy=no-user-gesture-required"])
                def open_app(token,role):
                    ctx=br.new_context(permissions=["microphone"])
                    ctx.route("**/*",lambda route: route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
                    relay=os.environ.get("KLIO_RELAY_ONLY")=="1"
                    ctx.add_init_script("""window.__klioPeers=[];const Native=window.RTCPeerConnection;
                    window.RTCPeerConnection=class extends Native{constructor(config){super(RELAY?{...config,iceTransportPolicy:'relay',iceServers:config.iceServers.filter(x=>String(x.urls).startsWith('turn:'))}:{...config,iceServers:[]});window.__klioPeers.push(this);}};""".replace("RELAY","true" if relay else "false"))
                    ctx.add_init_script("sessionStorage.setItem('klio_employee_token',"+json.dumps(token)+");" if role=="employee" else "localStorage.setItem('klio_manage',"+json.dumps(json.dumps({"token":token,"name":"Тест Владелец"}))+");")
                    page=ctx.new_page()
                    page.goto(origin+("/employee/index.html" if role=="employee" else "/app/manage.html") + "?src=app&open=comms")
                    return ctx,page
                def ready(page,contact):
                    expect(page.locator("#klioComms")).to_be_visible(timeout=15000)
                    page.wait_for_function("(id)=>!!document.querySelector('#klioComms select option[value='+CSS.escape(id)+']')",arg=contact,timeout=15000)
                    page.locator("#klioComms select").select_option(contact)
                def stream_ok(page):
                    page.wait_for_function("""async()=>{const pc=window.__klioPeers.at(-1);if(!pc||pc.connectionState!=='connected')return false;
                    let input=0,output=0;for(const r of (await pc.getStats()).values()){if(r.kind!=='audio')continue;if(r.type==='inbound-rtp')input+=r.bytesReceived||0;if(r.type==='outbound-rtp')output+=r.bytesSent||0;}return input>0&&output>0;}""",timeout=25000)
                    if os.environ.get("KLIO_RELAY_ONLY")=="1":
                        page.wait_for_function("""async()=>{const s=await window.__klioPeers.at(-1).getStats();for(const t of s.values())if(t.type==='transport'&&t.selectedCandidatePairId){const pair=s.get(t.selectedCandidatePairId);return s.get(pair.localCandidateId)?.candidateType==='relay'&&s.get(pair.remoteCandidateId)?.candidateType==='relay';}return false;}""",timeout=10000)

                oc,op=open_app(owner,"owner")
                ready(op,e["me"])
                op.locator('#klioComms [data-act="dial"]').click()
                expect(op.locator("#klioComms aside")).to_contain_text("Соединение")
                op.wait_for_function("()=>window.__klioPeers.length>0 && !!window.__klioPeers.at(-1).localDescription",timeout=15000)
                # Do not open the recipient before a persisted offer exists.
                for attempt in range(30):
                    if any(row["kind"]=="offer" and row["sender"]==o["me"] for row in contacts(emp)["events"]):break
                    time.sleep(.2)
                else:raise AssertionError("Owner offer was not persisted")
                ec,ep=open_app(emp,"employee")
                ready(ep,o["me"])
                expect(ep.locator('#klioComms [data-act="accept"]')).to_be_visible(timeout=15000)
                ep.locator('#klioComms [data-act="accept"]').click()
                stream_ok(op);stream_ok(ep)
                if os.environ.get("KLIO_ACCEPTANCE_SCREENSHOTS"):
                    dest=pathlib.Path(os.environ["KLIO_ACCEPTANCE_SCREENSHOTS"]);dest.mkdir(parents=True,exist_ok=True)
                    ep.screenshot(path=str(dest/"07-employee-call.png"),full_page=True,animations="disabled")
                ep.locator('#klioComms [data-act="mute"]').click()
                expect(ep.locator('#klioComms [data-act="mute"]')).to_have_text("Включить микрофон")
                ep.locator('#klioComms [data-act="end"]').click()
                expect(op.locator('#klioComms [data-act="end"]')).to_have_count(0,timeout=15000)
                print("PASS real owner-to-employee WebRTC audio both directions; receiver opens after offer; mute and hangup",flush=True)
                ready(ep,o["me"]);ready(op,e["me"])
                ep.locator('#klioComms [data-act="dial"]').click()
                expect(op.locator('#klioComms [data-act="accept"]')).to_be_visible(timeout=15000)
                op.locator('#klioComms [data-act="accept"]').click()
                stream_ok(op);stream_ok(ep)
                op.locator('#klioComms [data-act="end"]').click()
                expect(ep.locator('#klioComms [data-act="end"]')).to_have_count(0,timeout=15000)
                print("PASS real employee-to-owner WebRTC audio both directions and remote hangup",flush=True)
                if os.environ.get("KLIO_RELAY_ONLY")=="1":print("PASS TURN relay-only selected candidate pairs with bidirectional audio",flush=True)
                oc.close();ec.close();br.close()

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
        assert set(t)=={devices["owner"],devices["admin"]}
        t=targets({"obj":"booking","type":"create","oid":confirmed["id"],"spec_id":"test-master-a","seq":51})
        assert set(t)=={devices["owner"],devices["admin"],devices["employee"]}
        assert t[devices["employee"]]["role"]=="employee"
        assert set(targets({"obj":"cash","type":"cash_payout","seq":51}))=={devices["owner"]}
        assert set(targets({"obj":"booking","type":"spec_change","spec_id":"test-master-b","previous_spec_id":"test-master-a","seq":52}))==set(devices.values())
        t=targets({"obj":"comms","type":"call_offer","recipient":e["me"],"oid":"53","call_id":call,"t":int(time.time()),"info":"secret test content"})
        assert set(t)=={devices["employee"]} and t[devices["employee"]]["kind"]=="call" and t[devices["employee"]]["call_id"]==call
        assert "secret test content" not in json.dumps(t) and t[devices["employee"]]["open"]=="comms"
        assert set(targets({"obj":"comms","type":"message","recipient":o["me"],"oid":"54"}))=={devices["owner"]}
        if os.environ.get("KLIO_STAGE9")=="1":
            # Exercise the production queue and envelope using only a synthetic HTTP transport.
            fixture=r"""
            require 'api/fcm-push.php';
            $v=json_decode(stream_get_contents(STDIN),true);$db=kp_outbox_db();$now=time();
            $assert=function($ok,$label){if(!$ok)throw new RuntimeException($label);};
            $ev=['obj'=>'comms','type'=>'message','recipient'=>$v['owner'],'oid'=>'90001','t'=>$now,'info'=>'private content'];
            $assert(kp_outbox_enqueue($db,$ev,$now)===1,'enqueue');
            $assert(kp_outbox_enqueue($db,$ev,$now)===0,'dedupe');
            $send=function($token,$p,$clock)use($v,$assert){
                $m=fcm_envelope($token,$p,$clock)['message'];
                $assert($token===$v['device'],'recipient');
                $assert($m['data']['role']==='owner'&&!isset($m['notification'])&&$m['android']['priority']==='HIGH','envelope');
                $assert(strpos(json_encode($m),'private content')===false,'private payload');
                $assert((int)$m['android']['ttl']>0,'ttl');
                return [503,''];
            };
            $a=kp_outbox_drain($db,$send,$now);$assert($a['retry']===1,'retry');
            $a=kp_outbox_drain($db,function(){throw new RuntimeException('early retry');},$now);$assert(array_sum($a)===0,'backoff');
            $a=kp_outbox_drain($db,fn($t,$p,$n)=>[200,'synthetic provider accepted'],$now+6);
            $assert($a['accepted']===1,'accept');
            $assert(kp_outbox_enqueue($db,$ev,$now+7)===0,'no duplicate accepted');
            $ev['oid']='90002';kp_outbox_enqueue($db,$ev,$now);
            $a=kp_outbox_drain($db,fn()=>[400,'invalid'],$now+8);$assert($a['failed']===1,'permanent failure');
            $ev['oid']='90003';$ev['type']='call_end';$ev['call_id']='12345678-1234-1234-1234-123456789abc';$ev['t']=$now-56;
            $assert(kp_outbox_enqueue($db,$ev,$now)===0,'expired call end');
            $ev['oid']='90004';$ev['type']='call_offer';$ev['t']=$now;$ev['recipient']=$v['employee'];
            $assert(kp_outbox_enqueue($db,$ev,$now)===1,'queued ended offer');
            $a=kp_outbox_drain($db,function(){throw new RuntimeException('stale offer sent');},$now);$assert($a['expired']===1,'ended call suppressed');
            $ev=['obj'=>'comms','type'=>'message','recipient'=>$v['employee'],'oid'=>'90005','t'=>$now];
            kp_outbox_enqueue($db,$ev,$now);
            echo "PASS stage9 FCM mock: envelope, private payload, retry and backoff, deduplication, permanent failure, expired and canceled calls\n";
            """;
            out=subprocess.check_output(["php","-r",fixture],cwd=site,input=json.dumps({"owner":o["me"],"employee":e["me"],"device":devices["owner"]}).encode())
            print(out.decode().strip(),flush=True)

        assert manage("push_unregister",other,{"fcm":devices["employee"]})["ok"]
        assert devices["employee"] in targets({"obj":"comms","type":"message","recipient":e["me"],"oid":"55"})
        assert manage("push_register",other,{"fcm":devices["employee"]})["ok"]
        assert not targets({"obj":"comms","type":"message","recipient":e["me"],"oid":"56"})
        if os.environ.get("KLIO_STAGE9")=="1":
            fixture="require 'api/fcm-push.php'; $s=kp_outbox_drain(kp_outbox_db(),function(){throw new RuntimeException('revoked delivery');},time()+10); if($s['revoked']!==1)exit(1); echo 'PASS stage9 outbox revalidates device binding before retry';"
            print(subprocess.check_output(["php","-r",fixture],cwd=site).decode(),flush=True)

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
        os.killpg(server.pid,process_signal.SIGTERM);server.wait(timeout=5)
