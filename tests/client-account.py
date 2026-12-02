import http.cookiejar, json, os, pathlib, shutil, socket, subprocess, tempfile, time, urllib.request, urllib.error, hashlib, datetime
ROOT=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="klio-client-") as tmp:
    site=pathlib.Path(tmp)/"htdocs";api=site/"api";api.mkdir(parents=True)
    shutil.copy(ROOT/"api/client-account.php",api)
    shutil.copytree(ROOT/"account",site/"account")
    (api/"data").mkdir()
    private=site.parent/(".klio-client-"+hashlib.sha256(str(api).encode()).hexdigest()[:16]);private.mkdir(mode=0o700)
    # Fake SMS adapter writes code only to a private disposable fixture. No external SMS.
    (private/"sms-provider.php").write_text("<?php return function($phone,$code){file_put_contents(__DIR__.'/fixture-code',$code);return true;};")
    tomorrow=(datetime.date.today()+datetime.timedelta(days=2)).isoformat()
    (api/"data/bookings.json").write_text(json.dumps({"items":[{"id":"mine","phone":"79000000001","date":tomorrow,"start":"11:00","service":"Маникюр","spec":"Тест","reward":999,"comment":"PRIVATE"},{"id":"other","phone":"79000000002","date":tomorrow,"start":"12:00","service":"Чужая запись"},{"id":"deleted","phone":"79000000001","deleted":True}]}))
    with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
    url=f"http://127.0.0.1:{port}/api/client-account.php"
    server=subprocess.Popen(["php","-S",f"127.0.0.1:{port}","-t",str(site)],env=os.environ|{"KLIO_CLIENT_TEST":"1"},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                with socket.create_connection(("127.0.0.1",port),timeout=.2):break
            except OSError:time.sleep(.1)
        def browser():return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        def call(b,action,status=200,**payload):
            req=urllib.request.Request(url,data=json.dumps({"action":action,**payload}).encode(),headers={"Content-Type":"application/json"})
            try:r=b.open(req,timeout=5)
            except urllib.error.HTTPError as e:r=e
            assert r.code==status,(action,r.code,r.read())
            return json.load(r)
        a=browser();b=browser();call(a,"me",401)
        call(a,"request_code",422,phone="123")
        ch=call(a,"request_code",phone="+7 (900) 000-00-01")
        assert "code" not in ch
        code=(private/"fixture-code").read_text()
        call(a,"request_code",429,phone="89000000001")
        call(a,"verify_code",422,challenge=ch["challenge"],code="000000")
        c=call(a,"verify_code",challenge=ch["challenge"],code=code)["client"]
        call(b,"verify_code",422,challenge=ch["challenge"],code=code)
        assert call(a,"me")["visits"]==[]
        call(a,"complete_profile",422,name="Тест",consent=False)
        call(a,"complete_profile",name="Тест",consent=True)
        state=call(a,"me");assert state["client"]["id"]==c["id"]
        assert [x["id"] for x in state["visits"]]==["mine"]
        assert "reward" not in state["visits"][0] and "comment" not in state["visits"][0]
        print("PASS verified phone, one-time challenge, consent, private own bookings",flush=True)
        call(a,"update_profile",422,name="Новое имя",birthday="2025-02-31",reminders=True)
        updated=call(a,"update_profile",name="Новое имя",birthday="1990-05-12",reminders=True)["client"]
        assert updated["birthday"]=="1990-05-12" and updated["reminders"] is True
        # Expire the resend cooldown only inside the isolated fixture.
        import sqlite3
        with sqlite3.connect(private/"clients.sqlite") as db:db.execute("UPDATE challenges SET created=0")
        ch2=call(b,"request_code",phone="89000000001")
        c2=call(b,"verify_code",challenge=ch2["challenge"],code=(private/"fixture-code").read_text())["client"]
        assert c2["id"]==c["id"] and c2["name"]=="Новое имя" and c2["birthday"]=="1990-05-12" and c2["reminders"] is True
        assert call(b,"me")["visits"]==state["visits"]
        print("PASS independent browser sessions share the same client identity, profile and visits",flush=True)
        call(a,"logout");call(a,"me",401);assert call(b,"me")["client"]["id"]==c["id"]
        (private/"sms-provider.php").unlink()
        call(browser(),"request_code",503,phone="79000000002")
        print("PASS logout isolation and disabled SMS fails closed",flush=True)
    finally:server.terminate();server.wait(timeout=5)
