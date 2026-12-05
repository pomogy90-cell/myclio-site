"""Integration test against an isolated PHP server, synthetic records only."""
import json, pathlib, shutil, subprocess, tempfile, time, socket, urllib.request, urllib.error, fcntl, secrets
ROOT=pathlib.Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="klio-api-test-") as temp:
 p=pathlib.Path(temp); api=p/"api"; api.mkdir(); d=api/"data"; d.mkdir()
 for f in ("manage.php","reward-payment.php","cash-corrections.php","fcm-push.php"):
  shutil.copyfile(ROOT/"api"/f,api/f)
 def wr(n,o): (d/n).write_text(json.dumps(o))
 def rd(n): return json.loads((d/n).read_text())
 password=secrets.token_hex(12)
 hashed=subprocess.check_output(["php","-r","echo password_hash($argv[1],PASSWORD_DEFAULT);",password],text=True)
 wr("admin.json",{"password_hash":hashed})
 now=int(time.time())
 item=dict(id="b1",v=1,date="2026-12-05",start="10:00",end="11:00",client="Synthetic",phone="",dir="Test",service="Test",services=["Test"],spec="Test",comment="",done=1,amount=5000,pay="cash",reward=2000,state="",cash_at=now-10,history=[])
 wr("bookings.json",{"version":1,"seq":1,"items":[item]})
 wr("manage-cash.json",{"opening":10000,"opening_set":True,"opening_at":now-100,"payouts":[],"deposits":[]})
 wr("manage-events.json",{"seq":0,"items":[]}); (d/"manage-history.jsonl").write_text("")
 with socket.socket() as sock:
  sock.bind(("127.0.0.1",0)); port=sock.getsockname()[1]
 log=(p/"server.log").open("w+")
 proc=subprocess.Popen(["php","-S","127.0.0.1:"+str(port),"-t",str(p)],stdout=log,stderr=log)
 token=""; count=0
 def check(a,b,label):
  global count
  assert a==b,(label,a,b)
  count+=1; print("OK",label,flush=True)
 def request(body=None,action="state"):
  url="http://127.0.0.1:"+str(port)+"/api/manage.php"+("" if body is not None else "?action="+action)
  req=urllib.request.Request(url,data=None if body is None else json.dumps(body).encode(),headers={"X-Token":token,"Content-Type":"application/json"})
  try:
   with urllib.request.urlopen(req,timeout=5) as response: return response.status,json.load(response)
  except urllib.error.HTTPError as e: return e.code,json.load(e)
 def save(**kw):
  body={k:v for k,v in item.items() if k not in ("id","v","cash_at","history")}
  body.update(action="save"); body.update(kw);return request(body)
 def balance(): return request()[1]["cash"]["balance"]
 try:
  for i in range(30):
   try: request();break
   except OSError: time.sleep(.1)
  check(request()[0],401,"unauthenticated")
  code,j=request({"action":"login","code":password,"name":"Synthetic test","src":"panel"})
  check(code,200,"login synthetic");token=j["token"]
  check(balance(),13000,"legacy baseline")
  code,j=save(id="b1",expected_v=1);check(code,200,"legacy edit");check(j["cash"]["balance"],13000,"legacy balance");check("reward_pay" in j["item"],False,"no historical migration")
  check(save()[0],400,"positive method required")
  check(save(reward_pay="invalid")[0],400,"invalid method")
  base=balance(); saved=[]
  for i,(pay,method) in enumerate((pay,m) for pay in ("cash","qr","sbp","term") for m in ("cash","transfer")):
   op="test-operation-"+str(i)
   code,j=save(pay=pay,reward_pay=method,save_op=op)
   check(code,200,pay+"/"+method+" save")
   base+=(5000 if pay=="cash" else 0)-(2000 if method=="cash" else 0)
   check(j["cash"]["balance"],base,pay+"/"+method+" cash")
   check(j["item"]["reward_pay"],method,"method persisted")
   saved.append(j["item"])
   code,again=save(pay=pay,reward_pay=method,save_op=op)
   check(again["item"]["id"],j["item"]["id"],"retry same id")
   check(again["cash"]["balance"],base,"retry no double count")
  x=saved[2]
  code,j=save(id=x["id"],expected_v=x["v"],pay="qr",reward_pay="transfer")
  check(code,200,"change cash to transfer");base+=2000;check(j["cash"]["balance"],base,"cash correction")
  check(j["item"]["reward_at"],x["reward_at"],"calculation timestamp")
  check(save(id=x["id"],expected_v=x["v"],pay="qr",reward_pay="cash")[0],409,"stale edit")
  x=saved[4]
  code,j=save(id=x["id"],expected_v=x["v"],pay="sbp",reward_pay="cash",state="canceled")
  check(code,200,"cancel");base+=2000;check(j["cash"]["balance"],base,"cancel reverses cash")
  code,j=save(id=x["id"],expected_v=j["item"]["v"],pay="sbp",reward_pay="cash")
  check(code,200,"return");base-=2000;check(j["cash"]["balance"],base,"return restores once")
  snapshot=rd("bookings.json")
  code,j=save(pay="sbp",reward=base+1,reward_pay="cash")
  check(code,409,"insufficient cash");check("СБП" in j["err"],True,"switch method prompt");check(rd("bookings.json"),snapshot,"failed save does not change bookings")
  check(balance(),base,"failed save does not change cash")
  code,j=save(pay="sbp",reward=base+1,reward_pay="transfer")
  check(code,200,"switch to transfer");check(j["cash"]["balance"],base,"transfer no cash change")
  code,j=save(pay="term",reward=0);check(code,200,"zero");check(j["cash"]["balance"],base,"zero no cash")
  check(save(pay="term",reward=None)[0],200,"null")
  with (d/"gcal.lock").open("a+") as lock:
   fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
   check(save(pay="sbp",reward=0)[0],409,"concurrent write lock")
  check(balance(),base,"balance after lock")
  state=request()[1]
  check(sum(h["kind"]=="reward" for h in state["cash"]["history"]),3,"separate cash rows")
  events=[json.loads(l) for l in (d/"manage-history.jsonl").read_text().splitlines()]
  check(any(e["type"]=="reward_method" and e.get("fin") for e in events),True,"financial history")
  check(any(e.get("before",{}).get("reward_pay")=="cash" and e.get("after",{}).get("reward_pay")=="transfer" for e in events),True,"correction history")
  flag=d/"reward-payment-disabled";flag.touch()
  code,j=save(pay="sbp",reward=2000);check(code,200,"rollback legacy client")
  check(j["cash"]["balance"],base,"rollback preserves explicit calculations")
  flag.unlink()
  check(balance(),base,"reactivation preserves cash")
  # Manual expenses and deposits: corrections and cancellations, unchanged original date.
  def row(j,id): return next(x for x in j["cash"]["history"] if x.get("id")==id)
  def change(id,rev,action="cash_edit",**kw):
   body={"action":action,"id":id,"expected_revision":rev,"op":"manual-change-"+id+"-"+str(rev)}
   body.update(kw); return request(body)
  code,j=request({"action":"cash_deposit","amount":1000,"source":"Test source","comment":"Original","op":"manual-deposit-1"})
  check(code,200,"deposit create");base+=1000;check(j["cash"]["balance"],base,"deposit balance")
  d1=row(j,"d1"); t0=d1["t"]
  code,j=request({"action":"cash_payout","amount":1000,"cat":"cost","article":"Офисные расходы","receiver":"Test receiver","comment":"Original","op":"manual-payout-1"})
  check(code,200,"expense create");base-=1000;check(j["cash"]["balance"],base,"expense balance")
  p1=row(j,"p1");pt=p1["t"]
  code,j=change("p1",0,amount=800,cat="cost",article="Офисные расходы",receiver="Test receiver",comment="Edited",reason="Correction")
  check(code,200,"expense edit");base+=200;check(j["cash"]["balance"],base,"expense refund delta")
  q=row(j,"p1");check(q["amount"],800,"updated amount");check(q["t"],pt,"original timestamp");check(q["original"]["amount"],1000,"original preserved");check(q["changes"][0]["by"],"Synthetic test","actor stored");check(q["changes"][0]["delta"],200,"delta stored")
  code,j=change("p1",0,amount=800,cat="cost",article="Офисные расходы",receiver="Test receiver",comment="Edited")
  check(code,200,"edit retry");check(j["cash"]["balance"],base,"retry no double count");check(len(row(j,"p1")["changes"]),1,"retry no duplicate audit")
  check(change("p1",0,op="manual-stale-expense",amount=800,cat="cost",article="Офисные расходы",receiver="Test")[0],409,"stale edit rejected")
  code,j=change("p1",1,amount=1500,cat="cost",article="Офисные расходы",receiver="Test receiver",comment="Second")
  check(code,200,"expense increase");base-=700;check(j["cash"]["balance"],base,"expense increase delta")
  code,j=change("p1",2,action="cash_cancel",reason="Cancelled")
  check(code,200,"expense cancellation");base+=1500;check(j["cash"]["balance"],base,"expense cancellation delta")
  q=row(j,"p1");check(q["cancelled"],True,"cancelled visible");check(q["amount"],0,"effective zero");check(q["original"]["amount"],1000,"original survives cancel");check(len(q["changes"]),3,"complete change chain");check(q["changes"][-1]["before"]["amount"],1500,"previous amount retained")
  code,j=change("p1",2,action="cash_cancel");check(code,200,"cancel retry");check(j["cash"]["balance"],base,"cancel not repeated")
  check(change("p1",3,action="cash_cancel")[0],409,"already cancelled")
  code,j=change("d1",0,amount=1500,source="Updated source",comment="Updated")
  check(code,200,"deposit edit");base+=500;check(j["cash"]["balance"],base,"deposit edit delta");check(row(j,"d1")["t"],t0,"deposit original date")
  code,j=change("d1",1,action="cash_cancel");check(code,200,"deposit cancellation");base-=1500;check(j["cash"]["balance"],base,"deposit cancellation delta")
  check(row(j,"d1")["original"]["amount"],1000,"deposit original preserved")
  code,j=request({"action":"cash_deposit","amount":1000,"source":"Test","op":"manual-deposit-2"});check(code,200,"second deposit");base+=1000
  code,j=request({"action":"cash_payout","amount":base,"cat":"profit","op":"manual-profit-1"});check(code,200,"spend all cash");base=0
  snapshot=rd("manage-cash.json")
  check(change("d2",0,action="cash_cancel")[0],409,"insufficient cash prevents deposit reversal")
  check(rd("manage-cash.json"),snapshot,"denied reversal leaves cash data intact")
  check(change("p2",0,amount=100000000,cat="profit")[0],409,"insufficient cash prevents expense increase")
  check(balance(),0,"balance remains zero")
  code,j=change("p2",0,action="cash_cancel");check(code,200,"profit cancellation");check(j["cash"]["balance"],snapshot["payouts"][-1]["amount"],"profit restored")
  events=[json.loads(l) for l in (d/"manage-history.jsonl").read_text().splitlines()]
  p1events=[e for e in events if e["oid"]=="p1"]
  check([e["type"] for e in p1events],["cash_payout","cash_edit","cash_edit","cash_cancel"],"append-only global event chain")
  check(p1events[-1]["user"],"Synthetic test","global cancellation actor")
  check(p1events[-1]["cash_delta"],1500,"global cancellation delta")
  check(p1events[-1]["del"],1,"cancel marked in history")
  check(len([e for e in events if e["oid"]=="d1"]),3,"deposit history chain")
  # Legacy release sums amount without knowing cancellation metadata.
  c=rd("manage-cash.json"); check(sum(x["amount"] for x in c["payouts"]),0,"rollback payout compatibility");check(sum(x["amount"] for x in c["deposits"]),1000,"rollback deposit compatibility")
  print("API TESTS PASSED",count,flush=True)
 finally:
  proc.terminate();proc.wait(timeout=5);log.close()
