"""Owner-only tax register and actual browser tab. Synthetic financial data only."""
import datetime,hashlib,json,os,pathlib,secrets,shutil,socket,sqlite3,subprocess,tempfile,time,urllib.request
from playwright.sync_api import sync_playwright,expect
ROOT=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="klio-tax-") as tmp:
    site=pathlib.Path(tmp)/"site";shutil.copytree(ROOT,site,ignore=shutil.ignore_patterns(".git","data","content.json"))
    data=site/"api/data";data.mkdir()
    pw=secrets.token_urlsafe(24);apw=secrets.token_urlsafe(24)
    subprocess.run(["php","-r","define('KLIO_ACCESS',true);require 'api/access.php';$o=ka_bootstrap('owner-fixture',getenv('PW'),'Тест ИП');ka_create($o,['login'=>'admin-fixture','password'=>getenv('APW'),'name'=>'Админ','role'=>'administrator']);"],cwd=site,env=os.environ|{"PW":pw,"APW":apw},check=True)
    with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    origin=f"http://127.0.0.1:{port}"
    server=subprocess.Popen(["php","-S",f"127.0.0.1:{port}","-t",str(site)],env=os.environ|{"KLIO_STAGING_PUSH_ENABLED":"0"},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:urllib.request.urlopen(origin+"/",timeout=1).close();break
            except OSError:time.sleep(.1)
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=["--no-sandbox"])
            ctx=browser.new_context(viewport={"width":430,"height":932});page=ctx.new_page()
            ctx.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin+"/") else r.abort())
            def call(action,body=None,status=200,token=None,query=""):
                headers={"X-Token":token or owner} if token or "owner" in globals() else {}
                path=origin+"/api/manage.php"
                r=ctx.request.get(path+"?action="+action+query,headers=headers) if body is None else ctx.request.post(path,data={"action":action}|body,headers=headers)
                assert r.status==status,(action,r.status,r.text()[:400]);return r.json()
            owner=call("login",{"login":"owner-fixture","password":pw,"audience":"management"})["token"]
            ap=browser.new_context().new_page()
            ap.goto(origin+"/admin/index.php")
            ap.locator('[name=login]').fill("admin-fixture");ap.locator('[name=password]').fill(apw)
            ap.locator('button[type=submit],form button').first.click()
            ap.goto(origin+"/admin/index.php?p=salon")
            admin=ap.locator("#klioManage").get_attribute("data-token")
            assert call("whoami",token=admin)["role"]=="administrator"
            call("finance_tax_report",status=403,token=admin)
            call("finance_tax_setting",{"op":"bad-admin"},status=403,token=admin)
            setting={"op":"setting-2025","mode":"psn","entity":"ip","start":"2025-01-01","name":"Тест ИП","inn":"770000000001","oktmo":"45300000","ifns":"7701","region":"Москва","basis":"Тестовый патент","patent_number":"fixture-25","patent_activity":"Парикмахерские услуги","patent_address":"Тестовый адрес","patent_from":"2025-01-01","patent_to":"2025-12-31","patent_cost":"12000"}
            call("finance_tax_setting",setting|{"entity":"ooo","op":"bad-setting"},400)
            call("finance_tax_setting",setting)
            def entry(id,date,amount,kind="income",regime="psn",**kw):
                return {"op":id,"date":date,"regime":regime,"kind":kind,"amount":amount,"channel":"cash","document":id,"document_date":date,"basis":"Проверено по документу (fixture)","label":"Тестовая операция"}|kw
            call("finance_tax_entry",entry("income-0001","2025-04-01","10000"))
            assert call("finance_tax_entry",entry("income-0001","2025-04-01","10000"))["duplicate"]
            call("finance_tax_entry",entry("refund-0001","2025-05-01","2000","refund",target="income-0001"))
            call("finance_tax_entry",entry("refund-0002","2025-05-02","8001","refund",target="income-0001"),400)
            call("finance_tax_entry",entry("expense-0001","2025-05-01","100","expense"),400)
            call("finance_tax_entry",entry("outside-0001","2026-01-01","100"),400)
            old=call("finance_tax_report",query="&from=2025-01-01&to=2025-12-31")
            assert old["totals"]["net_income"]==800000 and not old["official_ready"]
            assert len(old["patent_books"])==1 and old["patent_books"][0]["net_income"]==800000
            narrow=call("finance_tax_report",query="&from=2025-05-01&to=2025-05-31")
            assert narrow["totals"]["net_income"]==-200000 and narrow["patent_books"][0]["net_income"]==800000
            call("finance_tax_generate",{"op":"package-0001","from":"2025-01-01","to":"2025-12-31"})
            package=call("finance_tax_package",query="&id=package-0001")["package"]
            assert package["totals"]["net_income"]==800000 and len(package["sha256"])==64
            call("finance_tax_entry",entry("income-0002","2025-06-01","1000"))
            assert call("finance_tax_package",query="&id=package-0001")["package"]==package
            today=datetime.date.today().isoformat()
            usn=setting|{"op":"setting-current","mode":"usn_profit","start":today,"rate":"15","rate_basis":"Тестовая базовая ставка","basis":"Тестовое уведомление"}
            call("finance_tax_setting",usn|{"start":"2025-06-01","op":"retro-setting"},400)
            call("finance_tax_setting",usn)
            call("finance_tax_entry",entry("income-usn-1",today,"100000",regime="usn_profit",channel="bank"))
            call("finance_tax_entry",entry("expense-usn-1",today,"99000","expense","usn_profit"))
            j=call("finance_tax_report",query="&from=2024-01-01&to="+today)
            assert j["totals"]["net_income"]==10900000
            q=j["estimates"][0]["quarters"][-1]
            assert q["gross_tax"]==15000 and q["minimum_annual_tax"]==100000 and q["before_adjustments"]==100000
            assert len(j["settings"])==2 and not j["official_ready"]
            lim={x["year"]:x for x in j["psn_limits"]}
            assert lim[2026]["limit"]==2000000000 and lim[2027]["limit"]==1500000000 and lim[2027]["previous"]==10000000
            call("finance_add",{"op":"manual-fixture-1","type":"income","date":today,"account":"bank","category":"sales","amount":"500","label":"Внешняя оплата"})
            j=call("finance_tax_report",query="&from="+today+"&to="+today)
            r=next(x for x in j["review"] if x["id"]=="manual-fixture-1")
            call("finance_tax_entry",entry("reconcile-0001",today,"500",regime="usn_profit",source=r["id"],fingerprint="bad"),400)
            call("finance_tax_entry",entry("reconcile-0001",today,"500",regime="usn_profit",source=r["id"],fingerprint=r["fingerprint"],channel="bank"))
            call("finance_tax_entry",entry("reconcile-0002",today,"500",regime="usn_profit",source=r["id"],fingerprint=r["fingerprint"],channel="bank"),400)
            assert not call("finance_tax_report",query="&from="+today+"&to="+today)["review"]
            dbpath=site.parent/(".klio-tax-"+hashlib.sha256(str(site/"api").encode()).hexdigest()[:16])/"register.sqlite"
            with sqlite3.connect(dbpath) as d:
                try:d.execute("DELETE FROM tax_events");raise AssertionError("deletion allowed")
                except sqlite3.IntegrityError:pass
            print("PASS tax API: role isolation, dated regimes, source deduplication, refund, min tax estimate, multi-year report and immutable archive",flush=True)
            page.goto(origin+"/app/manage.html?src=app")
            page.locator("#mngName").fill("owner-fixture");page.locator("#mngCode").fill(pw);page.locator("#mngGo").click()
            expect(page.locator('[data-v="finance"]')).to_be_visible(timeout=15000)
            page.locator('[data-v="finance"]').click()
            page.locator('[data-tab="tax"]').click()
            expect(page.locator("#taxSetting")).to_be_visible(timeout=15000)
            expect(page.locator("#taxGenerate")).to_be_visible()
            if os.environ.get("KLIO_ACCEPTANCE_SCREENSHOTS"):
                dest=pathlib.Path(os.environ["KLIO_ACCEPTANCE_SCREENSHOTS"]);dest.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(dest/"06-tax-report.png"),full_page=True,animations="disabled")
            expect(page.locator("#mngBody")).to_contain_text("Официальная выгрузка")
            with page.expect_download(timeout=15000) as download:
                page.locator("#taxGenerate").click()
            assert download.value.suggested_filename.endswith(".json")
            print("PASS owner browser tax tab and one-click draft package download",flush=True)
            browser.close()
    finally:server.terminate();server.wait(timeout=5)
