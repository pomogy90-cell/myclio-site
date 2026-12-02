import datetime,hashlib,http.cookiejar,json,os,pathlib,secrets,shutil,socket,sqlite3,subprocess,tempfile,time,urllib.request,urllib.error,urllib.parse,concurrent.futures,signal
ROOT=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='klio-loyalty-') as tmp:
    site=pathlib.Path(tmp)/'site';shutil.copytree(ROOT,site,ignore=shutil.ignore_patterns('.git','data','content.json'))
    data=site/'api/data';data.mkdir()
    cid='a'*32;other='b'*32;cookie='a1'*32;ocookie='b2'*32
    private=site.parent/('.klio-client-'+hashlib.sha256(str(site/'api').encode()).hexdigest()[:16]);private.mkdir(mode=0o700);wallet=private/'clients.sqlite'
    with sqlite3.connect(wallet) as d:
        d.executescript('CREATE TABLE clients(id TEXT PRIMARY KEY,phone TEXT,name TEXT,created INTEGER,consent_at INTEGER,password_hash TEXT);CREATE TABLE sessions(token_hash TEXT PRIMARY KEY,client_id TEXT,expires INTEGER);CREATE TABLE client_gift_coupons(campaign TEXT,client_id TEXT,service TEXT,title TEXT,code TEXT,created_at INTEGER,expires TEXT,status TEXT,PRIMARY KEY(campaign,client_id,service));')
        d.executemany('INSERT INTO clients VALUES(?,?,?,?,?,?)',[(cid,'79000000001','Клиент А',1,1,'fixture'),(other,'79000000002','Клиент Б',1,1,'fixture')])
        d.executemany('INSERT INTO sessions VALUES(?,?,?)',[(hashlib.sha256(c.encode()).hexdigest(),i,int(time.time())+3600) for c,i in [(cookie,cid),(ocookie,other)]])
        d.executemany('INSERT INTO client_gift_coupons VALUES(?,?,?,?,?,?,?,?)',[('christmas-2026',cid,'pedicure','Скидка 20%','private-a',1,'2099-01-01','active'),('christmas-2026',other,'pedicure','Скидка 10%','private-b',1,'2099-01-01','active'),('christmas-2026',cid,'manicure','Скидка 15%','expired-a',1,'2000-01-01','active')])
    before=wallet.read_bytes()
    direction='Педикюр';service='Педикюр тест';master='Мастер тест'
    (site/'api/content.json').write_text(json.dumps({'prices':[{'cat':direction,'rows':[[service,'3 500 ₽'],['Дополнение','500'],['От цены','от 900']]},{'cat':'Маникюр','rows':[['Маникюр тест','1000']]}]},ensure_ascii=False))
    (data/'manage-meta.json').write_text(json.dumps({'master_profiles':[{'id':'master','name':master,'active':True,'configured':True,'services':[{'dir':direction,'name':s} for s in [service,'Дополнение','От цены']]}],'specialists':[master],'v':1},ensure_ascii=False))
    pwd=secrets.token_urlsafe(24)
    subprocess.run(['php','-r',"define('KLIO_ACCESS',true);require 'api/access.php';ka_bootstrap('owner-fixture',getenv('FIX_PASSWORD'),'Владелец тест');"],cwd=site,env=os.environ|{'FIX_PASSWORD':pwd},check=True)
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    origin=f'http://127.0.0.1:{port}'
    server=subprocess.Popen(['php','-S',f'127.0.0.1:{port}','-t',str(site)],env=os.environ|{'KLIO_CLIENT_TEST':'1','KLIO_LOYALTY_TEST':'1','KLIO_STAGING_PUSH_ENABLED':'0','PHP_CLI_SERVER_WORKERS':'4'},start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def req(path,body=None,token=None,c=None,expect=200):
        h={'Origin':origin,'Sec-Fetch-Site':'same-origin'}
        if token:h['X-Token']=token
        if c:h['Cookie']='klio_client_session='+c
        if body is not None:h['Content-Type']='application/json'
        r=urllib.request.Request(origin+path,data=json.dumps(body).encode() if body is not None else None,headers=h)
        try:res=urllib.request.urlopen(r,timeout=10)
        except urllib.error.HTTPError as e:res=e
        raw=res.read();assert res.code==expect,(path,res.code,expect,raw);return json.loads(raw)
    try:
        for _ in range(50):
            try:urllib.request.urlopen(origin+'/',timeout=1).close();break
            except OSError:time.sleep(.1)
        tok=req('/api/manage.php',{'action':'login','login':'owner-fixture','password':pwd,'audience':'management'})['token']
        day=(datetime.date.today()+datetime.timedelta(days=2)).isoformat()
        def quote(c=cookie,dir=direction,svc=service):
            return req('/api/loyalty-quote.php',{'direction':dir,'service':svc,'date':day,'client_id':other},c=c)['quote']
        def state(c=cookie):return next(x['status'] for x in req('/api/loyalty-quote.php',{'action':'wallet'},c=c)['coupons'] if x['service']=='pedicure')
        def lead(i,c=cookie):
            return req('/api/lead.php',{'schema_version':1,'source':'site','request_id':'loyalty-request-'+str(i).zfill(5),'booking':{'name':'Подмена','phone':'79000000002','direction':direction,'service':service,'master_id':'master','master_name':master,'date':day,'time':'10:00'}},c=c)
        def save(lid='',id='',start='10:00',end='11:00',expect=200,**kw):
            b={'action':'save','id':id,'source_lead':lid,'date':day,'start':start,'end':end,'client':'Клиент А','phone':'79000000001','dir':direction,'service':service,'spec':master,'price':1}|kw
            return req('/api/manage.php',b,token=tok,expect=expect)
        q=quote();assert q['base']==3500 and q['discount']==700 and q['total']==2800
        assert quote(ocookie)['total']==3150 and quote(None) is None
        assert quote(dir='Маникюр',svc='Маникюр тест') is None
        assert quote(svc='От цены')['status']=='manual'
        assert 'private-a' not in json.dumps(q)
        print('PASS authenticated server quote, exact category and fixed price; no guest, expired or other account benefit',flush=True)
        a,b=lead(1),lead(2);assert a['loyalty']['total']==b['loyalty']['total']==2800 and state()=='active'
        print('PASS multiple pending requests display discount without reserving it',flush=True)
        # Run simultaneous confirmations; the loser receives conflict, not a second reservation.
        def confirm(pair):
            x,st,en=pair
            try:return save(x['id'],start=st,end=en)
            except AssertionError as e:
                assert e.args[0][1]==409;return None
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            results=list(ex.map(confirm,[(a,'10:00','11:00'),(b,'11:00','12:00')]))
        assert sum(x is not None for x in results)==1
        winner=next(x['item'] for x in results if x);loser=b if winner['source_lead']==a['id'] else a
        assert winner['price']==2800 and winner['loyalty']['status']=='reserved' and state()=='reserved' and quote() is None
        assert save(winner['source_lead'])['item']['id']==winner['id']
        print('PASS simultaneous confirmation reserves exactly one coupon; server overrides forged price; repeat idempotent',flush=True)
        save(id=winner['id'],start=winner['start'],end=winner['end'],state='canceled')
        assert state()=='active' and quote()['total']==2800
        rec=save(loser['id'],start='13:00',end='14:00')['item']
        assert state()=='reserved' and rec['price']==2800
        save(id=rec['id'],start='13:00',end='14:00',done=True,amount=3500,pay='cash',reward=500,expect=409)
        save(id=rec['id'],start='13:00',end='14:00',done=True,amount=2800,pay='cash')
        assert state()=='reserved'
        save(id=rec['id'],start='13:00',end='14:00',done=True,amount=2800,pay='cash',reward=500)
        assert state()=='used' and quote() is None and quote(ocookie)['total']==3150
        print('PASS cancel releases, service only retains reservation, complete consumes once, overcharge rejected',flush=True)
        save(id=rec['id'],start='13:00',end='14:00',done=True,amount=2800,pay='cash',reward=500)
        req('/api/manage.php',{'action':'delete','id':rec['id']},token=tok)
        assert state()=='used' and quote() is None
        pr=req('/api/manage.php?action=client_profile&kind=lead&id='+loser['id'],token=tok)['profile']
        assert any(x['effective_status']=='used' for x in pr['coupons'])
        assert wallet.read_bytes()==before
        print('PASS used coupon survives repeat save and deleted booking; profile projects consumed status; original wallet unchanged',flush=True)
        # A coupon issued after an already agreed full-price appointment must not
        # automatically reduce the price on a later ordinary edit or payment.
        with sqlite3.connect(wallet) as d:
            d.execute("DELETE FROM client_gift_coupons WHERE client_id=?",(other,))
        future=lead(3,ocookie)
        assert future['loyalty'] is None
        full=save(future['id'],start='15:00',end='16:00',price=3500)['item']
        assert not full.get('loyalty') and full['price']==3500
        with sqlite3.connect(wallet) as d:
            d.execute("INSERT INTO client_gift_coupons VALUES(?,?,?,?,?,?,?,?)",('christmas-2026',other,'pedicure','Скидка 10%','private-b-new',1,'2099-01-01','active'))
        edit=save(id=full['id'],start='15:00',end='16:00',client='Клиент Б',phone='79000000002',comment='Уточнение',price=3500)['item']
        assert not edit.get('loyalty') and edit['price']==3500 and state(ocookie)=='active'
        assert quote(ocookie)['total']==3150
        print('PASS new coupon cannot silently attach retroactively to a previously confirmed full-price appointment',flush=True)
    finally:
        os.killpg(server.pid,signal.SIGTERM);server.wait(timeout=5)
