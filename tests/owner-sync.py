"""Stage 6: owner and admin in independent Chromium sessions, synthetic data only."""
import datetime,hashlib,json,os,pathlib,secrets,shutil,socket,sqlite3,subprocess,tempfile,time,urllib.request
from playwright.sync_api import sync_playwright,expect
ROOT=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="klio-owner-sync-") as tmp:
    site=pathlib.Path(tmp)/"site"
    shutil.copytree(ROOT,site,ignore=shutil.ignore_patterns(".git","data","content.json"))
    data=site/"api/data";data.mkdir()
    master="Тест Мастер";mid="fixture-master";service="Педикюр тест";direction="Педикюр"
    (site/"api/content.json").write_text(json.dumps({"prices":[{"cat":direction,"rows":[[service,"3500"]]}]},ensure_ascii=False))
    (data/"manage-meta.json").write_text(json.dumps({"master_profiles":[{"id":mid,"name":master,"active":True,"configured":True,"services":[{"dir":direction,"name":service}]}],"specialists":[master],"v":1},ensure_ascii=False))
    cid="a"*32;cookie=secrets.token_hex(32)
    private=site.parent/(".klio-client-"+hashlib.sha256(str(site/"api").encode()).hexdigest()[:16]);private.mkdir(mode=0o700)
    with sqlite3.connect(private/"clients.sqlite") as db:
        db.executescript("CREATE TABLE clients(id TEXT PRIMARY KEY,phone TEXT,name TEXT,created INTEGER,consent_at INTEGER,password_hash TEXT);CREATE TABLE sessions(token_hash TEXT PRIMARY KEY,client_id TEXT,expires INTEGER);CREATE TABLE client_gift_coupons(campaign TEXT,client_id TEXT,service TEXT,title TEXT,code TEXT,created_at INTEGER,expires TEXT,status TEXT,PRIMARY KEY(campaign,client_id,service));")
        db.execute("INSERT INTO clients VALUES(?,?,?,?,?,?)",(cid,"79000000001","Клиент со скидкой",1,1,"fixture"))
        db.execute("INSERT INTO sessions VALUES(?,?,?)",(hashlib.sha256(cookie.encode()).hexdigest(),cid,int(time.time())+3600))
        db.execute("INSERT INTO client_gift_coupons VALUES(?,?,?,?,?,?,?,?)",("christmas-2026",cid,"pedicure","Скидка 20%","private-demo",1,"2099-01-01","active"))
    password=secrets.token_urlsafe(25);adminpass=secrets.token_urlsafe(25)
    subprocess.run(["php","-r",'''define('KLIO_ACCESS',true);require 'api/access.php';$o=ka_bootstrap('owner-fixture',getenv('FIX_OWNER'),'Владелец тест');ka_create($o,['login'=>'admin-fixture','password'=>getenv('FIX_ADMIN'),'name'=>'Админ тест','role'=>'administrator']);'''],cwd=site,env=os.environ|{"FIX_OWNER":password,"FIX_ADMIN":adminpass},check=True)
    with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
    origin=f"http://127.0.0.1:{port}"
    server=subprocess.Popen(["php","-S",f"127.0.0.1:{port}","-t",str(site)],env=os.environ|{"KLIO_CLIENT_TEST":"1","KLIO_LOYALTY_TEST":"1","KLIO_STAGING_PUSH_ENABLED":"0"},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:urllib.request.urlopen(origin+"/",timeout=1).close();break
            except OSError:time.sleep(.1)
        day=(datetime.date.today()+datetime.timedelta(days=2)).isoformat()
        def lead(i,registered=False):
            p={"schema_version":1,"source":"app" if registered else "site","request_id":"owner-sync-"+str(i).zfill(8),"booking":{"name":"Клиент тест "+str(i),"phone":"790000000"+str(10+i),"master_name":master,"master_id":mid,"direction":direction,"service":service,"date":day,"time":"10:00"}}
            h={"Content-Type":"application/json","Origin":origin,"Sec-Fetch-Site":"same-origin"}
            if registered:h["Cookie"]="klio_client_session="+cookie
            req=urllib.request.Request(origin+"/api/lead.php",data=json.dumps(p).encode(),headers=h)
            with urllib.request.urlopen(req,timeout=10) as r:return json.load(r)
        def book():return json.loads((data/"bookings.json").read_text())
        with sync_playwright() as pw:
            b=pw.chromium.launch(headless=True,args=["--no-sandbox"])
            oc=b.new_context(viewport={"width":430,"height":932});owner=oc.new_page()
            ac=b.new_context();admin=ac.new_page()
            owner.goto(origin+"/app/manage.html?src=app")
            owner.locator("#mngName").fill("owner-fixture");owner.locator("#mngCode").fill(password);owner.locator("#mngGo").click()
            expect(owner.locator('[data-v="finance"]')).to_be_visible(timeout=12000)
            owner.locator('[data-v="leads"]').click()
            expect(owner.get_by_text("Новых заявок нет.",exact=False)).to_be_visible(timeout=12000)
            admin.goto(origin+"/admin/index.php")
            admin.locator('[name=login]').fill("admin-fixture");admin.locator('[name=password]').fill(adminpass)
            admin.locator('button[type=submit],form button').first.click()
            admin.goto(origin+"/admin/index.php?p=leads&st=new")
            first=lead(1,True);second=lead(2)
            assert first["loyalty"]["total"]==2800
            row=owner.locator(".mng-lead[data-lead]").filter(has_text="Клиент со скидкой")
            expect(row).to_be_visible(timeout=15000)
            expect(owner.locator(".mng-lead[data-lead]")).to_have_count(2)
            expect(admin.locator('[data-lead-id="'+first["id"]+'"]')).to_be_visible(timeout=15000)
            row.get_by_role("button",name="Открыть").click()
            owner.locator("#mngOvl [data-client-profile]").click()
            expect(owner.locator("#mcpBody")).to_contain_text("Клиент со скидкой")
            expect(owner.locator("[data-profile-coupons]")).to_contain_text("Скидка 20%")
            assert "private-demo" not in owner.locator("#mcpBody").inner_text()
            owner.locator("#mcpClose").click()
            print("PASS owner app: incoming site/app leads synchronize; real profile and private coupon projection",flush=True)
            owner.locator("#mlBook").click()
            expect(owner.locator("#mcDur")).to_have_value("")
            owner.locator("#mcSave").click()
            assert not (data/"bookings.json").exists()
            owner.locator("#mcDur").select_option("90")
            owner.locator("#mcSave").click()
            expect(owner.locator("#mcSave")).to_have_count(0,timeout=12000)
            it=book()["items"][0]
            assert it["source_lead"]==first["id"] and it["start"]=="10:00" and it["end"]=="11:30" and it["price"]==2800
            bid=it["id"]
            expect(admin.locator('[data-lead-id="'+first["id"]+'"]')).to_have_count(0,timeout=15000)
            expect(owner.locator(".mng-lead[data-lead]")).to_have_count(1,timeout=12000)
            done=owner.locator(".mng-lead[data-done]").filter(has_text="Клиент со скидкой")
            expect(done).to_be_visible()
            done.get_by_role("button",name="Открыть").click();owner.locator("#mlLinked").click()
            expect(owner.locator("[data-booking-loyalty]")).to_contain_text("2 800")
            print("PASS owner confirms only explicit duration; admin pending list updates; linked record retains server discount",flush=True)
            # Administrator changes same record while owner has an unsaved draft.
            owner.locator("#mcEditBtn").click();owner.locator("#mcComm").fill("Черновик владельца")
            admin.goto(origin+"/admin/index.php?p=salon&open="+bid)
            expect(admin.locator("#mcEditBtn")).to_be_visible(timeout=12000)
            admin.locator("#mcEditBtn").click();admin.locator("#mcComm").fill("Правка администратора")
            admin.locator("#mcSave").click();expect(admin.locator("#mcSave")).to_have_count(0,timeout=12000)
            expect(owner.locator("#mcComm")).to_have_value("Черновик владельца")
            owner.locator("#mcSave").click()
            expect(owner.locator(".mng-toast").filter(has_text="Запись изменена другим пользователем")).to_be_visible(timeout=12000)
            assert book()["items"][0]["comment"]=="Правка администратора"
            expect(owner.locator("#mcComm")).to_have_value("Черновик владельца")
            owner.locator("#mcX").click()
            owner.goto(origin+"/app/manage.html?src=app&open="+bid)
            expect(owner.locator("#mcEditBtn")).to_be_visible(timeout=12000)
            owner.locator("#mcEditBtn").click()
            expect(owner.locator("#mcComm")).to_have_value("Правка администратора")
            print("PASS independent management sessions: stale owner edit cannot overwrite admin commit",flush=True)
            owner.locator("#mngOvl [data-client-profile]").click()
            expect(owner.locator("#mcpBody")).to_contain_text("10:00–11:30")
            expect(owner.locator("[data-profile-coupons]")).to_contain_text("Закреплён за записью")
            owner.locator("#mcpClose").click()
            owner.locator("#mcDone").check();owner.locator("#mcAmount").fill("2800")
            owner.locator('input[name="mcPay"][value="cash"]').check()
            owner.locator("#mcReward").fill("500")
            owner.locator("#mcSave").click();expect(owner.locator("#mcSave")).to_have_count(0,timeout=12000)
            assert book()["items"][0]["loyalty"]["status"]=="used"
            owner.goto(origin+"/app/manage.html?src=app&open="+bid)
            expect(owner.locator("#mngOvl [data-client-profile]")).to_be_visible(timeout=12000)
            owner.locator("#mngOvl [data-client-profile]").click()
            expect(owner.locator("[data-profile-coupons]")).to_contain_text("Использован")
            print("PASS owner completion records payment and coupon usage, profile reflects used state",flush=True)
            if os.environ.get("KLIO_ACCEPTANCE_SCREENSHOTS"):
                dest=pathlib.Path(os.environ["KLIO_ACCEPTANCE_SCREENSHOTS"]);dest.mkdir(parents=True,exist_ok=True)
                owner.screenshot(path=str(dest/"03-owner-client-profile.png"),full_page=True,animations="disabled")
            if os.environ.get("KLIO_ACCEPTANCE")=="1":
                from zoneinfo import ZoneInfo
                today=datetime.datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()
                owner_token=json.loads(owner.evaluate("localStorage.getItem('klio_manage')"))["token"]
                def fin(action,body=None,query=""):
                    headers={"X-Token":owner_token}
                    result=oc.request.get(origin+"/api/manage.php?action="+action+query,headers=headers) if body is None else oc.request.post(origin+"/api/manage.php",headers=headers,data={"action":action}|body)
                    assert result.ok,(action,result.status,result.text())
                    return result.json()
                fin("finance_tax_setting",{"op":"acceptance-usn","mode":"usn_income","entity":"ip","start":today,"name":"ИП Тест","inn":"770000000001","oktmo":"45300000","ifns":"7701","region":"Москва","basis":"Тестовый режим","rate":"6","rate_basis":"Тестовая ставка"})
                q="&from="+today+"&to="+today
                m=fin("finance_report",query=q)
                assert m["summary"]["crm_income"]==280000
                report=fin("finance_tax_report",query=q)
                c=next(x for x in report["review"] if x["id"]=="booking:"+bid+":income")
                assert c["amount"]==280000 and c["channel"]=="cash"
                fin("finance_tax_entry",{"op":"acceptance-payment","date":today,"regime":"usn_income","kind":"income","amount":"2800","channel":"cash","document":"fixture-check-1","document_date":today,"source":c["id"],"fingerprint":c["fingerprint"],"basis":"Синтетический чек","label":"Оплата услуги"})
                report=fin("finance_tax_report",query=q)
                assert report["totals"]["net_income"]==280000 and not report["official_ready"]
                assert not any(x["id"]==c["id"] for x in report["review"])
                fin("finance_tax_generate",{"op":"acceptance-report","from":today,"to":today})
                package=fin("finance_tax_package",query="&id=acceptance-report")["package"]
                assert package["totals"]["net_income"]==280000
                assert package["estimates"][0]["quarters"][-1]["gross_tax"]==16800
                print("PASS stage10 complete lead to CRM appointment to paid discounted service to management accounts and reconciled tax archive",flush=True)

            # Verify the same owner identity and record through the full web panel.
            wc=b.new_context(viewport={"width":1280,"height":900});web_owner=wc.new_page()
            web_owner.goto(origin+"/admin/index.php")
            web_owner.locator('[name=login]').fill("owner-fixture")
            web_owner.locator('[name=password]').fill(password)
            web_owner.locator('button[type=submit],form button').first.click()
            web_owner.goto(origin+"/admin/index.php?p=salon&open="+bid)
            expect(web_owner.locator('[data-v="finance"]')).to_be_visible(timeout=12000)
            expect(web_owner.locator("#mngOvl [data-client-profile]")).to_be_visible(timeout=12000)
            web_owner.locator("#mngOvl [data-client-profile]").click()
            expect(web_owner.locator("#klioClientCoupons")).to_contain_text("Использован")
            expect(web_owner.locator("#klioClientProfile")).to_contain_text("Клиент со скидкой")
            assert "private-demo" not in web_owner.locator("#klioClientCoupons").inner_text()
            if os.environ.get("KLIO_ACCEPTANCE_SCREENSHOTS"):
                dest=pathlib.Path(os.environ["KLIO_ACCEPTANCE_SCREENSHOTS"]);dest.mkdir(parents=True,exist_ok=True)
                web_owner.screenshot(path=str(dest/"04-web-admin-profile.png"),full_page=True,animations="disabled")
            for section in ("dashboard","salon","specialists","leads","content","cards","users","password"):
                response=web_owner.goto(origin+"/admin/index.php?p="+section)
                assert response and response.status==200,section
                expect(web_owner.locator('a.nav[href="index.php?p='+section+'"]')).to_have_class("nav on")
            admin.goto(origin+"/admin/index.php?p=salon")
            expect(admin.locator('[data-v="cal"]')).to_be_visible(timeout=12000)
            expect(admin.locator('[data-v="finance"]')).to_have_count(0)
            for section in ("users","password"):
                response=admin.goto(origin+"/admin/index.php?p="+section)
                assert response and response.status==403,section
            print("PASS same owner in full web panel sees completed coupon and owner-only navigation; administrator denied protected pages and finance UI",flush=True)
            wc.close()
            b.close()
    finally:
        server.terminate();server.wait(timeout=5)
