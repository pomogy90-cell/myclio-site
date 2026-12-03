import datetime,hashlib,json,os,pathlib,shutil,socket,sqlite3,subprocess,tempfile,time,urllib.error,urllib.request,concurrent.futures
ROOT=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='klio-booking-contract-') as tmp:
    site=pathlib.Path(tmp)/'public_html';api=site/'api';api.mkdir(parents=True)
    for f in ['lead.php','loyalty.php','lead-contract.php','booking-availability.php','client-lead-identity.php','master-catalog.php','event-log.php','fcm-push.php','push-outbox.php','access.php','push-routing.php']:
        shutil.copy(ROOT/'api'/f,api/f)
    data=api/'data';data.mkdir()
    (api/'content.json').write_text(json.dumps({'prices':[{'cat':'Маникюр','rows':[['Маникюр тест','1000']]}]},ensure_ascii=False))
    (data/'manage-meta.json').write_text(json.dumps({'master_profiles':[{'id':'master-1','name':'Тест мастер','active':True,'configured':True,'services':[{'dir':'Маникюр','name':'Маникюр тест'}]}]},ensure_ascii=False))
    private=site.parent/('.klio-client-'+hashlib.sha256(str(api).encode()).hexdigest()[:16]);private.mkdir(mode=0o700)
    dbfile=private/'clients.sqlite';aid='a'*32;bid='b'*32;tok='a1'*32;other='b2'*32
    with sqlite3.connect(dbfile) as db:
        db.executescript('CREATE TABLE clients(id TEXT PRIMARY KEY,phone TEXT UNIQUE,name TEXT,consent_at INTEGER,password_hash TEXT);CREATE TABLE sessions(token_hash TEXT PRIMARY KEY,client_id TEXT,expires INTEGER);')
        db.executemany('INSERT INTO clients VALUES(?,?,?,?,?)',[(aid,'79000000001','Клиент А',1,'fixture'),(bid,'79000000002','Клиент Б',1,'fixture')])
        db.executemany('INSERT INTO sessions VALUES(?,?,?)',[(hashlib.sha256(t.encode()).hexdigest(),c,int(time.time())+3600) for t,c in [(tok,aid),(other,bid)]])
    test_date=(datetime.date.today()+datetime.timedelta(days=7)).isoformat()
    log=data/'leads.jsonl';old={'id':'old','ts':1,'name':'Старый клиент','phone':'79000000009'}
    log.write_text(json.dumps(old)+'\n')
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    origin=f'http://127.0.0.1:{port}'
    server=subprocess.Popen(['php','-S',f'127.0.0.1:{port}','-t',str(site)],env=os.environ|{'KLIO_CLIENT_TEST':'1','KLIO_STAGING_PUSH_ENABLED':'0','PHP_CLI_SERVER_WORKERS':'4'},start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                with socket.create_connection(('127.0.0.1',port),timeout=.2):break
            except OSError:time.sleep(.1)
        fields={'Имя':'Тест','Телефон':'+79000000001','Мастер':'Тест мастер','ID мастера':'master-1','Направление':'Маникюр','Услуга':'Маникюр тест','Желаемая дата':test_date,'Желаемое время':'14:00'}
        def legacy(page,**extra):return {'type':'Запись','fields':fields|extra,'page':page}
        def v1(key,source='site',**extra):
            return {'schema_version':1,'source':source,'request_id':key,'booking':{'name':'Тест','phone':'+79000000001','master_name':'Тест мастер','master_id':'master-1','direction':'Маникюр','service':'Маникюр тест','date':test_date,'time':'14:00'}|extra}
        def post(payload,status=200,cookie=tok):
            h={'Content-Type':'application/json','Origin':origin,'Sec-Fetch-Site':'same-origin'}
            if cookie:h['Cookie']='klio_client_session='+cookie
            req=urllib.request.Request(origin+'/api/lead.php',data=json.dumps(payload).encode(),headers=h)
            try:r=urllib.request.urlopen(req,timeout=10)
            except urllib.error.HTTPError as e:r=e
            body=r.read();assert r.code==status,(r.code,status,body);return json.loads(body)
        def rows():return [json.loads(x) for x in log.read_text().splitlines()]
        def events():return [json.loads(x) for x in (data/'manage-history.jsonl').read_text().splitlines()]
        def age(): 
            # Fixture only, bypass legacy 60s throttle between independent cases.
            r=rows()
            for x in r:x['ts']=1
            log.write_text(''.join(json.dumps(x)+'\n' for x in r))
        a=post(legacy('#page-zapis'));assert a['booking_state']=='pending_confirmation' and not a['replayed']
        assert rows()[-1]['client_id']==aid and rows()[-1]['source']=='site'
        assert rows()[-1]['booking']['master_id']=='master-1'
        assert rows()[-1]['booking']['requested_time']=='14:00'
        assert rows()[-1]['fields']['Желаемая дата']==test_date
        again=post(legacy('#page-zapis'));assert again['id']==a['id'] and again['replayed']
        assert len(rows())==2 and len(events())==1
        age();b=post(legacy('app'),cookie=other)
        assert rows()[-1]['source']=='app' and rows()[-1]['client_id']==bid and events()[-1]['src']=='app'
        print('PASS existing site and app formats, shared schema, identity, source and legacy retry',flush=True)
        age();key='test_request_key_00001';req=v1(key)
        c=post(req);assert rows()[-1]['booking']==rows()[-2]['booking'] and rows()[-1]['client_id']==aid
        assert post(v1(key,'app'))['id']==c['id']
        post(v1(key,time='15:00'),409)
        assert len(events())==3 and len(rows())==4
        print('PASS v1 contract, cross-channel retry and conflicting reuse rejected',flush=True)
        age();n=len(rows())
        for payload in [v1('bad'),v1('test_request_key_00002',date='2027-02-30'),v1('test_request_key_00002',time='25:00'),v1('test_request_key_00002',service=''),v1('test_request_key_00002',source='other')]:
            post(payload,422)
        post({'schema_version':2},422)
        assert len(rows())==n
        print('PASS schema and date/time validation; invalid requests do not append',flush=True)
        request=v1('test_concurrent_key_001')
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            replies=list(ex.map(lambda _:post(request),range(8)))
        assert len(set(x['id'] for x in replies))==1 and sum(not x['replayed'] for x in replies)==1
        assert len(rows())==n+1 and len(events())==4
        print('PASS 8 simultaneous retries create exactly one lead and one event',flush=True)
        age();guest=post(v1('test_guest_key_000001',phone='+79000000003'),cookie=None)
        assert rows()[-1]['client_id'] is None and rows()[-1]['phone']=='79000000003'
        age();scoped=post(v1('test_guest_key_000001'),cookie=other)
        assert scoped['id']!=guest['id'] and rows()[-1]['client_id']==bid
        assert rows()[0]==old
        print('PASS guest access, separate account request-key scope, original history preserved',flush=True)
    finally:
        import signal
        os.killpg(server.pid,signal.SIGTERM);server.wait(timeout=5)
