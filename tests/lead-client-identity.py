import hashlib, json, os, pathlib, shutil, socket, sqlite3, subprocess, tempfile, time, urllib.error, urllib.request
ROOT=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix='klio-lead-identity-') as temp:
    site=pathlib.Path(temp)/'public_html'
    api=site/'api'
    api.mkdir(parents=True)
    for f in ['lead.php','loyalty.php','lead-contract.php','booking-availability.php','client-lead-identity.php','master-catalog.php','event-log.php','fcm-push.php','push-outbox.php','access.php','push-routing.php']:
        shutil.copy(ROOT/'api'/f,api/f)
    data=api/'data';data.mkdir()
    (api/'content.json').write_text(json.dumps({'prices':[{'cat':'Маникюр','rows':[['Маникюр тест','1000']]}]},ensure_ascii=False))
    (data/'manage-meta.json').write_text(json.dumps({'master_profiles':[{'id':'master-1','name':'Тест мастер','active':True,'configured':True,'services':[{'dir':'Маникюр','name':'Маникюр тест'}]}]},ensure_ascii=False))
    private=site.parent/('.klio-client-'+hashlib.sha256(str(api).encode()).hexdigest()[:16])
    private.mkdir(mode=0o700);store=private/'clients.sqlite'
    aid='a'*32;bid='b'*32;tok='a1'*32;other='b2'*32;expired='c3'*32
    with sqlite3.connect(store) as db:
        db.executescript('CREATE TABLE clients(id TEXT PRIMARY KEY,phone TEXT UNIQUE,name TEXT,consent_at INTEGER,password_hash TEXT); CREATE TABLE sessions(token_hash TEXT PRIMARY KEY,client_id TEXT,expires INTEGER);')
        db.executemany('INSERT INTO clients VALUES(?,?,?,?,?)',[(aid,'79000000001','Тест Клиент А',1,'fixture-hash'),(bid,'79000000002','Тест Клиент Б',1,'fixture-hash')])
        db.executemany('INSERT INTO sessions VALUES(?,?,?)',[(hashlib.sha256(t.encode()).hexdigest(),c,int(time.time())+ttl) for t,c,ttl in [(tok,aid,3600),(other,bid,3600),(expired,aid,-1)]])
    before=store.read_bytes()
    # Preserve a pre-existing CRM history row. Test timestamps deliberately old.
    old={'id':'old','ts':1,'name':'Старая заявка','phone':'79000000009'}
    log=data/'leads.jsonl';log.write_text(json.dumps(old)+'\n')
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    origin=f'http://127.0.0.1:{port}'
    server=subprocess.Popen(['php','-S',f'127.0.0.1:{port}','-t',str(site)],env=os.environ|{'KLIO_CLIENT_TEST':'1','KLIO_STAGING_PUSH_ENABLED':'0'},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                with socket.create_connection(('127.0.0.1',port),timeout=.2):break
            except OSError:time.sleep(.1)
        def rows():return [json.loads(l) for l in log.read_text().splitlines()]
        def call(status,cookie=None,source=origin,extra=None,fetchsite='same-origin'):
            fields={'Имя':'Подставное имя','Телефон':'+79000000002','Мастер':'Тест мастер','ID мастера':'master-1','Направление':'Маникюр','Услуга':'Маникюр тест','client_id':bid,'ID клиента':bid}
            if extra:fields.update(extra)
            body={'type':'Запись','fields':fields,'page':'#page-zapis','client_id':bid}
            headers={'Content-Type':'application/json','Origin':source,'Sec-Fetch-Site':fetchsite}
            if cookie is not None:headers['Cookie']='klio_client_session='+cookie
            req=urllib.request.Request(origin+'/api/lead.php',data=json.dumps(body).encode(),headers=headers)
            try:r=urllib.request.urlopen(req,timeout=6)
            except urllib.error.HTTPError as e:r=e
            raw=r.read();assert r.code==status,(r.code,status,raw)
            return json.loads(raw)
        def age_latest():
            # Synthetic fixture only: avoid the pre-existing 60 second IP throttle between independent cases.
            entries=rows();entries[-1]['ts']=1;log.write_text(''.join(json.dumps(x)+'\n' for x in entries))
        r=call(200,tok);row=rows()[-1]
        assert r['status']=='accepted' and row['id']==r['id']
        assert row['client_id']==aid and row['name']=='Тест Клиент А' and row['phone']=='79000000001'
        assert row['fields']['Имя']==row['name'] and row['fields']['Телефон']=='+'+row['phone']
        assert 'client_id' not in row['fields'] and 'ID клиента' not in row['fields'] and row['master_id']=='master-1'
        event=json.loads((data/'manage-history.jsonl').read_text().splitlines()[-1])
        assert event['snap']['client_id']==aid and event['spec_id']=='master-1'
        print('PASS authenticated lead binds to server-side ID, canonical name/phone, assigned master and event',flush=True)
        age_latest()
        r=call(200);assert rows()[-1]['client_id'] is None and rows()[-1]['phone']=='79000000002'
        print('PASS guest lead works; forged ID and matching registered phone do not attach an account',flush=True)
        age_latest()
        r=call(200,other);assert rows()[-1]['client_id']==bid
        print('PASS separate customer session receives its own ID',flush=True)
        age_latest();count=len(rows())
        for cookie in ['invalid','d4'*32,expired]:call(401,cookie)
        call(403,tok,source='https://example.invalid',fetchsite='cross-site')
        call(422,tok,extra={'ID мастера':'not-a-master'})
        assert len(rows())==count and rows()[0]==old
        print('PASS invalid/expired/cross-origin session and unavailable master cannot create a lead; history preserved',flush=True)
        assert store.read_bytes()==before
        store.rename(private/'offline.sqlite')
        call(503,tok)
        assert not store.exists() and len(rows())==count
        call(200,None,extra={'Телефон':'+79000000003'})
        assert rows()[-1]['client_id'] is None and not store.exists()
        print('PASS read-only account access, missing database fails closed for authenticated request, guest still works',flush=True)
    finally:
        server.terminate();server.wait(timeout=5)
