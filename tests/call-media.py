"""Real Chromium WebRTC media test over CLIO PHP signaling; no Firebase or production data."""
import json, os, pathlib, secrets, shutil, socket, subprocess, tempfile, time
from playwright.sync_api import sync_playwright
ROOT=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="klio-media-") as tmp:
    site=pathlib.Path(tmp)/"htdocs";site.mkdir()
    shutil.copytree(ROOT/"api",site/"api",ignore=shutil.ignore_patterns("data","content.json"))
    shutil.copytree(ROOT/"comms",site/"comms")
    (site/"api/data").mkdir()
    passwords={r:secrets.token_urlsafe(24) for r in ("owner","employee")}
    fixture=r'''
define('KLIO_ACCESS',true);require 'api/access.php';
$o=ka_bootstrap('owner-fixture',getenv('FIX_OWNER'),'Владелец');
$e=ka_create($o,['login'=>'employee-fixture','password'=>getenv('FIX_EMPLOYEE'),'name'=>'Сотрудник','role'=>'employee','master_id'=>'test-master-a']);
echo json_encode(['owner'=>ka_issue($o,'app',3600),'employee'=>ka_issue($e,'app',3600),'owner_id'=>$o['id'],'employee_id'=>$e['id']]);
'''
    users=json.loads(subprocess.check_output(["php","-r",fixture],cwd=site,env=os.environ|{"FIX_OWNER":passwords["owner"],"FIX_EMPLOYEE":passwords["employee"]}))
    # Minimal host pages mount the exact production communications client.
    html='<!doctype html><meta charset="utf-8"><button data-klio-comms>Связь</button><script src="/comms/comms.js"></script>'
    for folder in ("app","employee"):
        (site/folder).mkdir();(site/folder/"index.html").write_text(html,encoding="utf-8")
    with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    server=subprocess.Popen(["php","-S",f"127.0.0.1:{port}","-t",str(site)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for i in range(50):
            try:
                with socket.create_connection(("127.0.0.1",port),timeout=.2):break
            except OSError:time.sleep(.1)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(args=["--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--autoplay-policy=no-user-gesture-required","--disable-dev-shm-usage","--no-sandbox"])
            def client(role,folder):
                ctx=browser.new_context(permissions=["microphone"])
                page=ctx.new_page()
                page.add_init_script("""
                window.__pcs=[];
                const Native=window.RTCPeerConnection;
                window.RTCPeerConnection=new Proxy(Native,{construct(target,args){const pc=Reflect.construct(target,args);window.__pcs.push(pc);return pc;}});
                """ + ("sessionStorage.setItem('klio_employee_token',"+json.dumps(users[role])+");" if role=="employee" else "localStorage.setItem('klio_manage',JSON.stringify({token:"+json.dumps(users[role])+"}));"))
                page.goto(url+"/"+folder+"/index.html")
                page.locator("[data-klio-comms]").click()
                page.wait_for_function("document.querySelector('#klioComms select')?.options.length===1")
                return page
            a=client("owner","app");b=client("employee","employee")
            def button(p,act):return p.locator("#klioComms [data-act="+act+"]")
            def incoming(p):p.wait_for_function("document.querySelector('#klioComms aside')?.textContent.includes('Входящий звонок')",timeout=25000)
            def connected(p):p.wait_for_function("document.querySelector('#klioComms aside')?.textContent.includes('Идёт разговор')",timeout=35000)
            def audio(p):
                p.wait_for_function("""async()=>{const pc=window.__pcs.at(-1);if(!pc||pc.connectionState!=='connected')return false;
                  const stats=await pc.getStats();let rx=false,tx=false;stats.forEach(s=>{if(s.kind==='audio'&&s.type==='inbound-rtp'&&s.bytesReceived>1000&&s.packetsReceived>10)rx=true;if(s.kind==='audio'&&s.type==='outbound-rtp'&&s.bytesSent>1000)tx=true;});return rx&&tx;}""",timeout=30000)
            def call(from_page,to_page):
                button(from_page,"dial").click();incoming(to_page);button(to_page,"accept").click()
                connected(from_page);connected(to_page);audio(from_page);audio(to_page)
            call(a,b)
            print("PASS owner -> employee: real connected WebRTC, bidirectional RTP audio packets",flush=True)
            button(a,"mute").click()
            assert a.evaluate("window.__pcs.at(-1).getSenders().find(s=>s.track?.kind==='audio').track.enabled") is False
            button(a,"mute").click()
            assert a.evaluate("window.__pcs.at(-1).getSenders().find(s=>s.track?.kind==='audio').track.enabled") is True
            button(b,"end").click()
            a.wait_for_function("window.__pcs.at(-1).connectionState==='closed'");b.wait_for_function("window.__pcs.at(-1).connectionState==='closed'")
            print("PASS mute, unmute, remote hangup and microphone cleanup",flush=True)
            call(b,a)
            print("PASS employee -> owner: real connected WebRTC, bidirectional RTP audio packets",flush=True)
            button(a,"end").click();b.wait_for_function("window.__pcs.at(-1).connectionState==='closed'")
            button(a,"dial").click();incoming(b);button(b,"end").click()
            a.wait_for_function("window.__pcs.at(-1).connectionState==='closed'")
            assert b.locator("#klioComms aside").inner_text().strip()==""
            print("PASS decline incoming call and remote cancellation",flush=True)
            browser.close()
    finally:
        server.terminate();server.wait(timeout=5)
