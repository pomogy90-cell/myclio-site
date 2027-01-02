import copy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

from core.mock_worker import MockAdapter, MockWorker
from core.operations import Operations, Principal, Mode
from core.pilot_gate import PilotGate
from core.preflight import Catalog, CatalogPair, preview
from core.store import Store, StoreError
from test_durable_store import event, TENANT
from test_preflight import snap


class PilotGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "pilot.sqlite3"
        self.t = 1798614000
        self.store = Store(self.path, clock=lambda: self.t)
        self.gate = PilotGate(self.store)
        self.op = Principal("operator-1", TENANT, "operator")
        self.catalog = Catalog(TENANT, "v1", [CatalogPair(k, v, v) for k,v in
            [("client","mock-1"),("staff","staff-1"),("service","svc-1")]])
        self.m = snap("myclio",[event()])
        self.d = snap("dikidi",[])
    def tearDown(self):
        self.temp.cleanup()
    def approve(self, **kw):
        plan = preview(TENANT,self.catalog,self.m,self.d,direction=kw.get("direction","myclio"))
        args = dict(direction="myclio",reviewed_fingerprint=plan["input_fingerprint"],
                    selection=["myclio-1"])
        args.update(kw)
        return self.gate.approve(self.op,TENANT,self.catalog,self.m,self.d,**args)
    def submit(self, approval, **kw):
        args = dict(direction="myclio"); args.update(kw)
        return self.gate.submit(self.op,TENANT,approval,self.catalog,self.m,self.d,**args)
    def test_approval_is_zero_write_then_mock_queue(self):
        a = self.approve()
        self.assertIsNone(self.store.claim(TENANT))
        receipt = self.submit(a)
        self.assertEqual(receipt["external_writes"],0)
        self.assertEqual(self.store.get(TENANT,receipt["jobs"][0])["state"],"READY")
        m,d = MockAdapter("myclio"),MockAdapter("dikidi")
        m.seed(self.m["records"][0])
        MockWorker(self.store,m,d).run_one(TENANT)
        self.assertEqual(d.writes,1)
        self.assertEqual(self.store.get(TENANT,receipt["jobs"][0])["state"],"SYNCED")
    def test_replay_survives_restart(self):
        a=self.approve(); receipt=self.submit(a)
        self.gate=PilotGate(Store(self.path,clock=lambda:self.t))
        self.assertEqual(self.submit(a),receipt)
        with self.store.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM jobs").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT used FROM pilot_reservations").fetchone()[0],1)
    def test_concurrent_submit_single_reservation(self):
        a=self.approve()
        with ThreadPoolExecutor(max_workers=4) as pool:
            receipts=list(pool.map(lambda _:self.submit(a),range(4)))
        self.assertTrue(all(r==receipts[0] for r in receipts))
        with self.store.tx() as c:
            self.assertEqual(c.execute("SELECT used FROM pilot_reservations").fetchone()[0],1)
    def test_changed_source_and_target_invalidates(self):
        a=self.approve()
        saved=copy.deepcopy(self.m)
        self.m["records"][0]["source_revision"]="changed"
        with self.assertRaisesRegex(StoreError,"STALE_PREVIEW"): self.submit(a)
        self.m=saved; self.d["records"].append(event(origin="dikidi"))
        with self.assertRaisesRegex(StoreError,"STALE_PREVIEW"): self.submit(a)
        self.assertIsNone(self.store.claim(TENANT))
    def test_expiry(self):
        a=self.approve(ttl_seconds=1); self.t+=1
        with self.assertRaisesRegex(StoreError,"APPROVAL_EXPIRED"): self.submit(a)
    def test_scope_and_role(self):
        a=self.approve()
        for role,code in [("viewer","ROLE_DENIED"),("operator","APPROVAL_NOT_FOUND")]:
            p=Principal("operator-2",TENANT,role)
            with self.assertRaisesRegex(StoreError,code):
                self.gate.submit(p,TENANT,a,self.catalog,self.m,self.d,direction="myclio")
        with self.assertRaisesRegex(StoreError,"SCOPE_DENIED"):
            self.gate.submit(self.op,"synthetic-other",a,self.catalog,self.m,self.d,direction="myclio")
    def test_pause_between_approval_and_submit(self):
        a=self.approve(); Operations(self.store).set_mode(self.op,TENANT,Mode.PAUSED)
        with self.assertRaisesRegex(StoreError,"PAUSED"): self.submit(a)
    def test_invalid_selection_and_direction(self):
        with self.assertRaisesRegex(StoreError,"SELECTION_NOT_ELIGIBLE"):
            self.approve(selection=["bogus"])
        with self.assertRaisesRegex(StoreError,"INVALID_SELECTION"):
            self.approve(selection=["myclio-1","myclio-1"])
        a=self.approve()
        with self.assertRaisesRegex(StoreError,"APPROVAL_DIRECTION"):
            self.submit(a,direction="dikidi")
    def test_rejected_nonshared_catalog(self):
        self.catalog=Catalog(TENANT,"v2",[CatalogPair("staff","staff-1","d-staff")])
        with self.assertRaisesRegex(StoreError,"WORKER_CATALOG_TRANSLATION_UNAVAILABLE"): self.approve()
    def test_pending_queue_rejected(self):
        a=self.approve(); self.store.enqueue(event(2))
        with self.assertRaisesRegex(StoreError,"PILOT_QUEUE_BUSY"): self.submit(a)
    def test_reverse_direction(self):
        self.m,self.d=snap("myclio",[]),snap("dikidi",[event(origin="dikidi")])
        a=self.approve(direction="dikidi",selection=["dikidi-1"])
        r=self.submit(a,direction="dikidi")
        self.assertEqual(self.store.get(TENANT,r["jobs"][0])["origin"],"dikidi")
    def test_quota_blocked_atomically(self):
        a=self.approve()
        from datetime import datetime
        from core.store import MOSCOW
        with self.store.tx() as c:
            c.execute("INSERT INTO pilot_reservations VALUES (?,?,10)",
                      (TENANT,datetime.fromtimestamp(self.t,MOSCOW).date().isoformat()))
        with self.assertRaisesRegex(StoreError,"PILOT_DAILY_LIMIT"): self.submit(a)
        self.assertIsNone(self.store.claim(TENANT))

    def test_batch_rollback_when_second_entity_already_seen(self):
        second=event(2)
        second["record"].update(start_at="2026-12-30T11:00:00+03:00",
                                end_at="2026-12-30T11:30:00+03:00")
        self.m["records"].append(second)
        a=self.approve(selection=["myclio-1","myclio-2"])
        old=self.store.enqueue(second)
        lease=self.store.claim(TENANT)
        self.store.finish_without_send(TENANT,old,lease["lease_token"],"NEEDS_REVIEW")
        with self.assertRaisesRegex(StoreError,"PILOT_ENTITY_ALREADY_SEEN"): self.submit(a)
        with self.store.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM jobs").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT count(*) FROM pilot_reservations").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT status FROM pilot_approvals").fetchone()[0],"APPROVED")
