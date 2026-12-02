"""Real Chromium and PHP; all data and credentials are isolated fixtures."""
import datetime, json, os, pathlib, secrets, shutil, socket, subprocess, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright, expect
ROOT=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="klio-panel-") as tmp:
    site=pathlib.Path(tmp)/"site"
    shutil.copytree(ROOT,site,ignore=shutil.ignore_patterns(".git","data","content.json"))
    data=site/"api/data";data.mkdir()
    name="Тест Мастер"; mid="fixture-master"; service="Маникюр тест"; direction="Маникюр"
    (site/"api/content.json").write_text(json.dumps({"prices":[{"cat":direction,"rows":[[service,"1000"]]}]},ensure_ascii=False))
    (data/"manage-meta.json").write_text(json.dumps({"master_profiles":[{"id":mid,"name":name,"active":True,"configured":True,"services":[{"dir":direction,"name":service}]}],"specialists":[name],"v":1},ensure_ascii=False))
    password=secrets.token_urlsafe(25);adminpass=secrets.token_urlsafe(25)
    subprocess.run(["php","-r",'''define('KLIO_ACCESS',true);require 'api/access.php';$o=ka_bootstrap('owner-fixture',getenv('FIX_OWNER'),'Владелец тест');ka_create($o,['login'=>'admin-fixture','password'=>getenv('FIX_ADMIN'),'name'=>'Админ тест','role'=>'administrator']);'''],cwd=site,env=os.environ|{"FIX_OWNER":password,"FIX_ADMIN":adminpass},check=True)
    with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
    origin=f"http://127.0.0.1:{port}"
    server=subprocess.Popen(["php","-S",f"127.0.0.1:{port}","-t",str(site)],env=os.environ|{"KLIO_STAGING_PUSH_ENABLED":"0"},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:urllib.request.urlopen(origin+"/",timeout=1).close();break
            except OSError:time.sleep(.1)
        day=(datetime.date.today()+datetime.timedelta(days=2)).isoformat()
        def lead(i):
            p={"type":"Запись","page":"app" if i%2 else "#page-zapis","fields":{"Имя":"Клиент тест "+str(i),"Телефон":"790000000"+str(10+i),"Мастер":name,"ID мастера":mid,"Направление":direction,"Услуга":service,"Желаемая дата":day,"Желаемое время":"10:00"}}
            req=urllib.request.Request(origin+"/api/lead.php",data=json.dumps(p).encode(),headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(req,timeout=10) as r:return json.load(r)["id"]
        with sync_playwright() as pw:
            b=pw.chromium.launch(headless=True,args=["--no-sandbox"])
            # Independent real management sessions.
            ctx=b.new_context();page=ctx.new_page()
            page.goto(origin+"/admin/index.php")
            page.locator('[name=login]').fill("admin-fixture");page.locator('[name=password]').fill(adminpass)
            page.locator('button[type=submit],form button').first.click()
            page.goto(origin+"/admin/index.php?p=leads&st=new")
            expect(page.locator("#klioPanelLive")).to_be_visible()
            first=lead(1); second=lead(2)
            row=page.locator('[data-lead-id="'+first+'"]')
            expect(row).to_be_visible(timeout=12000)
            expect(page.locator('[data-lead-id="'+second+'"]')).to_be_visible(timeout=12000)
            assert "st=new" in page.url
            print("PASS Chromium: two new leads appear without page reload, active filter retained",flush=True)
            row.locator("[data-client-profile]").click()
            expect(page.locator("#klioClientProfile")).to_contain_text("Клиент тест 1")
            expect(page.locator("#klioClientRequests")).to_contain_text("10:00")
            expect(page.locator("#klioClientCoupons")).to_contain_text("Нет привязки")
            page.go_back()
            row=page.locator('[data-lead-id="'+first+'"]')
            row.locator("[data-confirm-lead]").click()
            print("PASS Chromium: open customer profile from incoming lead without linking unrelated guests",flush=True)
            expect(page.locator("#mcDur")).to_be_visible(timeout=12000)
            expect(page.locator("#mcDur")).to_have_value("")
            page.locator("#mcSave").click()
            expect(page.locator("#mcDur")).to_be_visible()
            assert not (data/"bookings.json").exists()
            page.locator("#mcDur").select_option("90")
            page.locator("#mcSave").click()
            expect(page.locator("#mcSave")).to_have_count(0,timeout=12000)
            book=json.loads((data/"bookings.json").read_text())
            assert len(book["items"])==1
            it=book["items"][0];assert it["source_lead"]==first and it["start"]=="10:00" and it["end"]=="11:30"
            print("PASS Chromium: direct schedule link, explicit manual duration and actual confirmed booking",flush=True)
            page.goto(origin+"/admin/index.php?p=leads&st=new")
            expect(page.locator('[data-lead-id="'+second+'"]')).to_be_visible()
            expect(page.locator('[data-lead-id="'+first+'"]')).to_have_count(0)
            page.goto(origin+"/admin/index.php?p=leads&st=booked")
            row=page.locator('[data-lead-id="'+first+'"]')
            expect(row).to_contain_text("10:00–11:30")
            expect(row).to_contain_text("Подтверждена")
            expect(row.get_by_text("Открыть запись")).to_be_visible()
            row.get_by_text("Открыть запись").click()
            expect(page.locator("#mngOvl [data-client-profile]")).to_be_visible(timeout=12000)
            page.locator("#mngOvl [data-client-profile]").click()
            expect(page.locator("#klioClientVisits")).to_contain_text("10:00–11:30")
            page.goto(origin+"/admin/index.php?p=leads&st=booked")
            print("PASS Chromium: open same customer profile from confirmed calendar entry",flush=True)
            print("PASS Chromium: confirmed lead moves to booked filter, remaining lead stays pending",flush=True)
            # Session revocation clears visible customer data on the next poll.
            ctx.clear_cookies()
            expect(page.locator("#klioPanelLiveStatus")).to_contain_text("Сеанс завершён",timeout=12000)
            expect(page.locator("[data-lead-id]")).to_have_count(0)
            print("PASS Chromium: expired panel session clears private lead list",flush=True)
            b.close()
    finally:
        server.terminate();server.wait(timeout=5)
