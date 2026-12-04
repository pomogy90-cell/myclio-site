"""Stage 8: real client account API, two independent browser sessions and CRM.
Only synthetic customers and private temporary SQLite. No live endpoints."""
import datetime,hashlib,json,os,pathlib,secrets,shutil,socket,sqlite3,subprocess,tempfile,time,urllib.request
from playwright.sync_api import sync_playwright,expect
ROOT=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="klio-client-sync-") as tmp:
    site=pathlib.Path(tmp)/"site"
    shutil.copytree(ROOT,site,ignore=shutil.ignore_patterns(".git","data","content.json"))
    data=site/"api/data";data.mkdir()
    master="Тест Мастер";mid=("a"*32 if os.environ.get("KLIO_MASTER_RENAME")=="1" else "fixture-master");service="Педикюр тест";direction="Ногтевой сервис"
    prices=[{"cat":direction,"rows":[[service,"3500"]]}]
    if os.environ.get("KLIO_MASTER_RENAME")=="1":prices += [{"cat":"Косметология","rows":[["Чистка лица тест","2000"]]},{"cat":"Визаж","rows":[["Макияж тест","3000"]]},{"cat":"Массаж и СПА","rows":[["Массаж спины тест","2500"]]},{"cat":"Ногтевой сервис","rows":[["Маникюр тест","1500"],["Снятие покрытия","300"]]}]
    (site/"api/content.json").write_text(json.dumps({"prices":prices},ensure_ascii=False))
    (data/"manage-meta.json").write_text(json.dumps({"master_profiles":[{"id":mid,"name":master,"active":True,"configured":True,"services":[{"dir":direction,"name":service}]}],"specialists":[master],"v":1},ensure_ascii=False))
    pwd=secrets.token_urlsafe(24);ownerpw=secrets.token_urlsafe(24)
    subprocess.run(["php","-r","define('KLIO_ACCESS',true);require 'api/access.php';ka_bootstrap('owner-fixture',getenv('FIX_OWNER'),'Владелец тест');"],cwd=site,env=os.environ|{"FIX_OWNER":ownerpw},check=True)
    with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
    origin=f"http://127.0.0.1:{port}"
    server=subprocess.Popen(["php","-S",f"127.0.0.1:{port}","-t",str(site)],env=os.environ|{"KLIO_CLIENT_TEST":"1","KLIO_LOYALTY_TEST":"1","KLIO_STAGING_PUSH_ENABLED":"0"},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:urllib.request.urlopen(origin+"/",timeout=1).close();break
            except OSError:time.sleep(.1)
        day=(datetime.date.today()+datetime.timedelta(days=2)).isoformat()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,args=["--no-sandbox"])
            def ctx():
                c=browser.new_context(viewport={"width":430,"height":932},service_workers="block")
                c.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin+"/") else r.abort())
                return c
            web=ctx();app=ctx();other=ctx()
            def request(c,path,body,status=200,headers=None):
                r=c.request.post(origin+path,data=body,headers={"Origin":origin,"Sec-Fetch-Site":"same-origin"}|(headers or {}))
                assert r.status==status,(path,r.status,status,r.text()[:300])
                return r.json()
            def account(c,action,status=200,**kw):return request(c,"/api/client-account.php",{"action":action}|kw,status)
            w=web.new_page();w.goto(origin+"/#page-account")
            box=w.locator("#klio-client-account")
            expect(box.get_by_role("button",name="Регистрация",exact=True)).to_be_visible(timeout=15000)
            box.get_by_role("button",name="Регистрация",exact=True).click()
            box.locator('[name=name]').fill("Клиент А")
            box.locator('[name=phone]').fill("9000000001")
            box.locator('[name=login]').fill("client-fixture-a")
            box.locator('[name=password]').fill(pwd);box.locator('[name=consent]').check()
            box.get_by_role("button",name="Создать личный кабинет").click()
            expect(box.get_by_text("Здравствуйте, Клиент А")).to_be_visible(timeout=15000)
            me=account(web,"me");cid=me["client"]["id"]
            assert me["client"]["phone"]=="+79000000001" and me["history_status"]=="available"
            assert web.cookies()[0] # session is checked by exact name below
            cookie=next(x for x in web.cookies() if x["name"]=="klio_client_session");assert cookie["httpOnly"] and cookie["sameSite"]=="Lax"
            a=app.new_page();a.goto(origin+"/app/index.html")
            a.locator('.nav [data-go="s-more"]').click()
            a.locator('#s-more [data-go="s-account"]').click()
            ab=a.locator("#klio-client-account")
            expect(ab.locator('[name=login]')).to_be_visible(timeout=15000)
            ab.locator('[name=login]').fill("client-fixture-a");ab.locator('[name=password]').fill(pwd)
            ab.get_by_role("button",name="Войти",exact=True).click()
            expect(ab.get_by_text("Здравствуйте, Клиент А")).to_be_visible(timeout=15000)
            assert account(app,"me")["client"]["id"]==cid
            assert account(other,"register",201,name="Клиент Б",phone="+79000000002",login="client-fixture-b",password=pwd,consent=True)["client"]["id"]!=cid
            account(other,"register",409,name="Дубль",phone="+79000000001",login="another-fixture",password=pwd,consent=True)
            account(other,"register",409,name="Дубль",phone="+79000000003",login="CLIENT-FIXTURE-A",password=pwd,consent=True)
            request(other,"/api/client-account.php",{"action":"me"},403,{"Origin":"https://example.invalid"})
            print("PASS actual site registration, independent client app login, same stable ID, duplicate and foreign origin rejection",flush=True)
            if os.environ.get("KLIO_ACCEPTANCE_SCREENSHOTS"):
                dest=pathlib.Path(os.environ["KLIO_ACCEPTANCE_SCREENSHOTS"]);dest.mkdir(parents=True,exist_ok=True)
                w.screenshot(path=str(dest/"01-site-account.png"),full_page=True,animations="disabled")
            if os.environ.get("KLIO_ACCEPTANCE_SCREENSHOTS"):
                dest=pathlib.Path(os.environ["KLIO_ACCEPTANCE_SCREENSHOTS"]);dest.mkdir(parents=True,exist_ok=True)
                a.screenshot(path=str(dest/"02-client-account.png"),full_page=True,animations="disabled")
            # Test V4 gift issuance and exact projection through existing loyalty ledger.
            dbpath=site.parent/(".klio-client-"+hashlib.sha256(str(site/"api").encode()).hexdigest()[:16])/"clients.sqlite"
            with sqlite3.connect(dbpath) as d:
                d.execute("INSERT INTO client_gift_coupons VALUES(?,?,?,?,?,?,?,?)",("christmas-2026",cid,"pedicure","Скидка 20%","fixture-private",1,"2099-01-01","active"))
            g=account(web,"gift_state");assert len(g["prizes"])==1 and g["prizes"][0]["status"]=="active"
            assert not account(other,"gift_state")["prizes"]
            assert request(app,"/api/loyalty-quote.php",{"direction":direction,"service":service,"date":day})["quote"]["total"]==2800
            # Both user-facing pages submit using their actual controls.
            w.goto(origin+"/#page-zapis")
            expect(w.locator("#zapisName")).to_have_value("Клиент А",timeout=15000)
            expect(w.locator("#zapisPhone")).to_have_value("+79000000001")
            w.locator("#zapisService").select_option("Педикюр")
            w.locator("#zapisForm .kl-service-trigger").click()
            w.locator("#zapisDetail-panel .kl-service-option").filter(has_text=service).click()
            assert json.loads(w.locator("#zapisDetail").input_value())==[direction,service]
            w.locator("#zapisDateD").fill(day);w.locator("#zapisDateT").fill("10:00");w.locator("#zapisPd").check()
            w.locator("#zapisForm button[type=submit]").click();expect(w.locator("#zapisOk")).to_be_visible(timeout=15000)
            a.locator('.nav [data-go="s-book"]').click()
            expect(a.locator("#bName")).to_have_value("Клиент А")
            a.locator('#bChips [data-n="Педикюр"]').click()
            a.locator("#bDetail").select_option(label=service+" · 3500")
            a.locator("#bDate").fill(day);a.locator("#bTime").select_option("10:00")
            a.locator("#bSend").click()
            expect(a.locator("#s-success")).to_have_class("screen active",timeout=15000)
            leads=[json.loads(x) for x in (data/"leads.jsonl").read_text().splitlines()]
            assert len(leads)==2 and {x["source"] for x in leads}=={"site","app"}
            assert all(x["client_id"]==cid and x["name"]=="Клиент А" and x["request_id"] for x in leads)
            assert not (data/"bookings.json").exists()
            assert len(account(web,"me")["requests"])==2 and not account(app,"me")["visits"]
            assert not account(other,"me")["requests"]
            if os.environ.get("KLIO_STAGE9")=="1":
                device_a="fixture-client-a-"+"a"*32;device_b="fixture-client-b-"+"b"*32
                binding=account(app,"push_register",fcm=device_a)
                assert binding["ok"] and not binding["delivery_enabled"]
                assert account(other,"push_register",fcm=device_b)["binding"]!=binding["binding"]
                request(app,"/api/client-account.php",{"action":"push_register","fcm":"bad"},400)
                def client_targets(ev):
                    code="require 'api/fcm-push.php'; echo json_encode(kp_targets(json_decode(stream_get_contents(STDIN),true)));"
                    return json.loads(subprocess.check_output(["php","-r",code],cwd=site,input=json.dumps(ev).encode()))
                base_event={"obj":"booking","type":"create","seq":9001,"t":int(time.time()),"client_id":cid,"oid":"fixture-booking","info":"private name"}
                t=client_targets(base_event)
                assert set(t)=={device_a} and t[device_a]["role"]=="client" and t[device_a]["open"]=="account" and "private name" not in json.dumps(t)
                for typ in ("cancel","delete","reschedule","return"):
                    assert set(client_targets(base_event|{"type":typ}))=={device_a}
                for typ in ("reward_change","pay_new","price_change","edit"):
                    assert not client_targets(base_event|{"type":typ})
                for obj in ("lead","cash","finance","access","comms"):
                    assert not client_targets(base_event|{"obj":obj,"recipient":cid})
                assert not client_targets(base_event|{"client_id":None,"phone":"79000000001"})
                assert set(client_targets(base_event|{"client_id":account(other,"me")["client"]["id"]}))=={device_b}
                print("PASS stage9 client push routing: authenticated device, own booking status, no staff/finance/call/phone linking",flush=True)

            print("PASS actual site and app submissions share identity, independent requests at same time, pending history and account isolation",flush=True)
            # Request retry, spoofed IDs and phone cannot access another customer.
            fields={"Имя":"Подмена","Телефон":"+79000000002","client_id":"b"*32,"Услуга":service,"Направление":direction,"Желаемая дата":day,"Желаемое время":"14:00"}
            payload={"type":"Запись","page":"app","fields":fields,"request_id":"fixture-client-retry-0001"}
            x=request(app,"/api/lead.php",payload);y=request(app,"/api/lead.php",payload)
            assert x["id"]==y["id"] and y["replayed"]
            last=json.loads((data/"leads.jsonl").read_text().splitlines()[-1]);assert last["client_id"]==cid and last["phone"]=="79000000001"
            staff=ctx()
            token=request(staff,"/api/manage.php",{"action":"login","login":"owner-fixture","password":ownerpw,"audience":"management"})["token"]
            def save(**kw):return request(staff,"/api/manage.php",{"action":"save","source_lead":leads[0]["id"],"client":"Клиент А","phone":"79000000001","spec":master,"dir":direction,"service":service,"date":day,"start":"10:00","end":"11:30","price":3500}|kw,headers={"X-Token":token})["item"]
            booking=save()
            assert booking["price"]==2800
            j=account(app,"me");assert len(j["visits"])==1 and j["visits"][0]["status"]=="confirmed" and j["visits"][0]["end"]=="11:30"
            assert account(web,"gift_state")["prizes"][0]["status"]=="reserved"
            if os.environ.get("KLIO_STAGE9")=="1":
                from zoneinfo import ZoneInfo
                start=(datetime.datetime.now(ZoneInfo("Europe/Moscow"))+datetime.timedelta(hours=4)).replace(second=0,microsecond=0)
                # Use a separate temporary confirmed booking record; restore original immediately.
                p=data/"bookings.json";original=p.read_bytes()
                fixture=json.loads(original)
                reminder_item=dict(fixture["items"][0],id="fixture-reminder",date=start.date().isoformat(),start=start.strftime("%H:%M"),client_id=cid)
                fixture["items"].append(reminder_item);p.write_text(json.dumps(fixture))
                def remind():
                    code="require 'api/fcm-push.php'; echo kp_enqueue_reminders(kp_outbox_db(),time());"
                    return int(subprocess.check_output(["php","-r",code],cwd=site))
                try:
                    assert remind()==0
                    account(web,"update_profile",name="Клиент А",birthday="",reminders=True)
                    assert remind()==1 and remind()==0
                    # Revocation after enqueue is revalidated before mock delivery.
                    account(web,"update_profile",name="Клиент А",birthday="",reminders=False)
                    code="require 'api/fcm-push.php'; $s=kp_outbox_drain(kp_outbox_db(),fn()=>[200,'synthetic'],time()); if($s['revoked']!==1)exit(1);"
                    subprocess.run(["php","-r",code],cwd=site,check=True)
                finally:p.write_bytes(original)
                print("PASS stage9 opt-in reminder window, deduplication and revocation before delivery",flush=True)

            save(id=booking["id"],done=True,amount=2800,pay="cash",reward=500)
            assert account(web,"me")["visits"][0]["status"]=="completed"
            assert account(app,"gift_state")["prizes"][0]["status"]=="used"
            assert not account(other,"me")["visits"]
            assert "reward" not in json.dumps(account(web,"me"))
            a.locator('.nav [data-go="s-more"]').click();a.locator('#s-more [data-go="s-account"]').click()
            ab.get_by_role("button",name="Посещения",exact=True).click()
            expect(ab.get_by_text("Услуга оказана",exact=True)).to_be_visible(timeout=15000)
            ab.get_by_role("button",name="Подарки и скидки").click()
            expect(ab.get_by_text("Использован",exact=True)).to_be_visible(timeout=15000)
            print("PASS CRM confirmation, discount reservation and consumption, client app history and coupon view",flush=True)
            if os.environ.get("KLIO_ACCEPTANCE_SCREENSHOTS"):
                dest=pathlib.Path(os.environ["KLIO_ACCEPTANCE_SCREENSHOTS"]);dest.mkdir(parents=True,exist_ok=True)
                a.screenshot(path=str(dest/"05-client-wallet.png"),full_page=True,animations="disabled")

            if os.environ.get("KLIO_MASTER_RENAME")=="1":
                # Real owner editor, not an API-only rename: the card save must also
                # persist the name and services. Customer/employee remain independent.
                def mg(action,body=None,query=""):
                    if body is not None:return request(staff,"/api/manage.php",{"action":action}|body,headers={"X-Token":token})
                    r=staff.request.get(origin+"/api/manage.php?action="+action+query,headers={"X-Token":token})
                    assert r.ok,(action,r.status,r.text()[:200])
                    return r.json()
                epw=secrets.token_urlsafe(24)
                user=mg("access_create",{"login":"employee-fixture","password":epw,"name":master,"role":"employee","master_id":mid})["user"]
                employee=ctx();e=employee.new_page();e.goto(origin+"/employee/index.html")
                e.locator("#mngName").fill("employee-fixture");e.locator("#mngCode").fill(epw);e.locator("#mngGo").click()
                expect(e.get_by_text(master,exact=True).first).to_be_visible(timeout=15000)
                emp_token=request(staff,"/api/manage.php",{"action":"login","login":"employee-fixture","password":epw,"audience":"employee"})["token"]
                # Simulate an APK shell with a stale/missing booking-catalog asset
                # and an older WebView without structuredClone. The management
                # editor must still render and save the exact same assignments.
                oc=ctx()
                oc.route("**/booking-catalog.js*",lambda route:route.fulfill(status=200,content_type="application/javascript",body="window.KlioBooking={refresh:function(){return Promise.resolve(true);}};"))
                oc.add_init_script("window.structuredClone=undefined")
                o=oc.new_page();o.goto(origin+"/app/manage.html?open=specialists")
                o.locator("#mngName").fill("owner-fixture");o.locator("#mngCode").fill(ownerpw);o.locator("#mngGo").click()
                expect(o.locator("#spRows .staff-save").first).to_be_visible(timeout=15000)
                assert o.evaluate("typeof KlioBooking.groups")=="undefined"
                print("PASS stale Android booking asset and older WebView: specialist screen and professional editor render",flush=True)
                # New card: choose a service, fill a profile, save via the card button.
                o.locator("#spAdd").click()
                new=o.locator("#spRows > section").last
                new.locator(".sp-name").fill("Новый специалист")
                new.locator("details summary").first.click()
                new.locator(".sp-all").first.check()
                new.locator("[name=specialty]").fill("Педикюр")
                new.locator(".staff-save").click()
                expect(o.locator(".mng-toast").filter(has_text="Имя, услуги и карточки сохранены")).to_be_visible(timeout=15000)
                m=mg("meta")["meta"]
                created=next(p for p in m["master_profiles"] if p["name"]=="Новый специалист")
                assert created["id"]!=mid and created["services"][0]["name"]==service
                r=staff.request.get(origin+"/api/master-card.php?id="+created["id"]);assert r.ok and r.json()["specialty"]=="Педикюр"
                new_mid=created["id"]
                expect(o.locator("#spRows > section").filter(has=o.locator(".sp-name[value='Новый специалист']")).locator(".sp-publication")).to_contain_text("Виден клиентам: 1 услуг",timeout=15000)
                print("PASS editor publication status verified against actual client API after saving",flush=True)
                w.goto(origin+"/#page-zapis");w.reload();w.locator("#zapisService").select_option("Педикюр")
                w.locator("#zapisForm .kl-service-trigger").click();w.locator("#zapisDetail-panel .kl-service-option").filter(has_text=service).click()
                expect(w.locator("#zapisMaster option[value='"+new_mid+"']")).to_have_text("Новый специалист",timeout=15000)
                w.locator("#zapisForm [data-master-profile='"+new_mid+"']").click()
                expect(w.get_by_role("dialog",name="Карточка мастера")).to_contain_text("Педикюр")
                w.get_by_role("button",name="Закрыть",exact=True).click()
                a.locator('.nav [data-go="s-book"]').click();a.locator('#bChips [data-n="Педикюр"]').click()
                a.locator("#bDetail").select_option(label=service+" · 3500")
                expect(a.locator("#bMasters [data-id='"+new_mid+"']")).to_contain_text("Новый специалист",timeout=15000)
                a.locator("#bMasters [data-master-profile='"+new_mid+"']").click()
                expect(a.get_by_role("dialog",name="Карточка мастера")).to_contain_text("Педикюр")
                a.get_by_role("button",name="Закрыть",exact=True).click()
                a.locator('#bChips [data-n="Маникюр"]').click()
                expect(a.locator("#bMasters [data-id='"+new_mid+"']")).to_have_count(0)
                print("PASS owner category assignment automatically publishes new master and profile to independent website and app; unrelated category excludes master",flush=True)
                # Rename an existing master, preserving bookings, history, and account IDs.
                o.reload();expect(o.locator("#spRows .staff-save").first).to_be_visible(timeout=15000)
                original=next(p for p in mg("meta")["meta"]["master_profiles"] if p["id"]==mid)
                before={n:(data/n).read_bytes() for n in ("bookings.json","leads.jsonl","manage-history.jsonl")}
                renamed="Тест Мастер новое имя"
                row=o.locator("#spRows > section").first
                row.locator(".sp-name").fill(renamed);row.locator(".staff-save").click()
                expect(o.locator(".mng-toast").filter(has_text="Имя, услуги и карточки сохранены")).to_be_visible(timeout=15000)
                m=mg("meta")["meta"];current=next(p for p in m["master_profiles"] if p["id"]==mid)
                assert current["name"]==renamed and current["services"]==original["services"] and master in current["aliases"]
                assert all((data/n).read_bytes()==v for n,v in before.items())
                assert next(x for x in mg("state")["items"] if x["id"]==booking["id"])["spec"]==renamed
                assert next(x for x in mg("access_list")["users"] if x["id"]==user["id"])["name"]==renamed
                emp=staff.request.get(origin+"/api/manage.php?action=state",headers={"X-Token":emp_token}).json()
                assert emp["name"]==renamed and emp["items"][0]["spec"]==renamed
                expect(e.get_by_text(renamed,exact=True).first).to_be_visible(timeout=15000)
                contacts=staff.request.get(origin+"/api/comms.php",headers={"X-Token":token}).json()["contacts"]
                assert next(x for x in contacts if x["id"]==user["id"])["name"]==renamed
                assert account(web,"me")["visits"][0]["master"]==renamed
                assert account(app,"me")["visits"][0]["master"]==renamed
                report=mg("finance_report",query="&from="+(datetime.date.today()-datetime.timedelta(days=1)).isoformat()+"&to="+day)
                assert renamed in report["summary"]["by_master"] and master not in report["summary"]["by_master"]
                assert report["summary"]["crm_income"]==280000
                assert mg("client_profile",query="&kind=booking&id="+booking["id"])["profile"]["visits"][0]["master"]==renamed
                w.goto(origin+"/#page-zapis");w.reload();w.locator("#zapisService").select_option("Педикюр")
                w.locator("#zapisForm .kl-service-trigger").click();w.locator("#zapisDetail-panel .kl-service-option").filter(has_text=service).click()
                expect(w.locator("#zapisMaster option[value='"+mid+"']")).to_have_text(renamed,timeout=15000)
                a.locator('.nav [data-go="s-book"]').click();a.locator('#bChips [data-n="Педикюр"]').click()
                expect(a.locator("#bMasters [data-id='"+mid+"']")).to_contain_text(renamed,timeout=15000)
                # Old name cannot be transferred to a different employee with historical rows.
                bad=m["master_profiles"]+[{"id":"","name":master,"active":True,"services":current["services"]}]
                request(staff,"/api/manage.php",{"action":"save_meta","meta_v":m["v"],"master_profiles":bad},409,{"X-Token":token})
                print("PASS stable ID rename: live employee, CRM, customer site/app, contacts and finance; original history and payments unchanged",flush=True)
                # Administrator (not owner) can create a cosmetic master in the real web editor.
                adminpw=secrets.token_urlsafe(24)
                mg("access_create",{"login":"admin-fixture","password":adminpw,"name":"Администратор тест","role":"administrator"})
                admctx=ctx();adm=admctx.new_page();adm.goto(origin+"/admin/index.php")
                adm.locator('[name=login]').fill("admin-fixture");adm.locator('[name=password]').fill(adminpw)
                adm.locator('button[type=submit],form button').first.click()
                adm.goto(origin+"/admin/index.php?p=specialists")
                expect(adm.locator("#spRows .staff-save").first).to_be_visible(timeout=15000)
                # Both client sessions are already open at the cosmetic category.
                w.locator("#zapisService").select_option("Косметология")
                a.locator('#bChips [data-n="Косметология"]').click()
                adm.locator("#spAdd").click();r=adm.locator("#spRows > section").last
                r.locator(".sp-name").fill("Косметолог тестовый")
                r.locator("details").filter(has_text="Косметология").locator("summary").click()
                r.locator("details").filter(has_text="Косметология").locator(".sp-all").check()
                r.locator("[name=specialty]").fill("Косметолог")
                r.locator(".staff-save").click()
                expect(adm.locator(".mng-toast").filter(has_text="Имя, услуги и карточки сохранены")).to_be_visible(timeout=15000)
                cos=next(p for p in mg("meta")["meta"]["master_profiles"] if p["name"]=="Косметолог тестовый");cosid=cos["id"]
                expect(w.locator("#zapisMaster option[value='"+cosid+"']")).to_have_text("Косметолог тестовый",timeout=22000)
                expect(a.locator("#bMasters [data-id='"+cosid+"']")).to_contain_text("Косметолог тестовый",timeout=22000)
                a.locator("#bDetail").select_option(label="Чистка лица тест · 2000")
                a.locator("#bMasters [data-id='"+cosid+"']").click()
                a.locator("#bDate").fill(day);a.locator("#bTime").select_option("12:00")
                a.locator("#bSend").click()
                expect(a.locator("#s-success")).to_have_class("screen active",timeout=15000)
                rec=json.loads((data/"leads.jsonl").read_text().splitlines()[-1])
                assert rec["master_id"]==cosid and rec["fields"]["Услуга"]=="Чистка лица тест" and rec["source"]=="app"
                assert any(x["master_id"]==cosid for x in mg("leads")["leads"])
                adm.reload();expect(adm.locator("#spRows .staff-save").first).to_be_visible(timeout=15000)
                r=adm.locator("#spRows > section").last;r.locator(".sp-active").uncheck();r.locator(".staff-save").click()
                expect(adm.locator(".mng-toast").filter(has_text="Имя, услуги и карточки сохранены")).to_be_visible(timeout=15000)
                expect(w.locator("#zapisMaster option[value='"+cosid+"']")).to_have_count(0,timeout=22000)
                assert staff.request.get(origin+"/api/master-card.php?id="+cosid).status==404
                assert json.loads((data/"leads.jsonl").read_text().splitlines()[-1])["master_id"]==cosid
                print("PASS administrator creates cosmetic master; already-open clients refresh automatically; real selected-master lead reaches CRM; disabling hides master without deleting history",flush=True)
                adm.close();o.close();e.close()
                a.locator('.nav [data-go="s-more"]').click();a.locator('#s-more [data-go="s-account"]').click()
            # Fail closed when CRM is temporarily corrupted without losing account.
            p=data/"bookings.json";old=p.read_bytes();p.write_text("{invalid")
            assert account(web,"me")["history_status"]=="unavailable"
            p.write_bytes(old)
            # Logout app only: web session remains independently authenticated.
            ab.get_by_role("button",name="Выйти",exact=True).click()
            expect(ab.locator('[name=login]')).to_be_visible(timeout=15000)
            a.locator('.nav [data-go="s-book"]').click()
            expect(a.locator("#bName")).to_have_value("")
            expect(a.locator("#bPhone")).to_have_value("")
            account(app,"me",401);assert account(web,"me")["client"]["id"]==cid
            if os.environ.get("KLIO_STAGE9")=="1":
                assert not client_targets(base_event)
                print("PASS stage9 client logout revokes push binding",flush=True)

            assert a.evaluate("localStorage.getItem('klio_prof')") is None
            print("PASS unavailable history distinct from empty, app logout clears personal fields and leaves web session intact",flush=True)
            browser.close()
    finally:
        server.terminate();server.wait(timeout=5)
