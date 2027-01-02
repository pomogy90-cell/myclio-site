import copy
from pathlib import Path
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from core.mapped_sync import GuardedMockAdapter, ReferenceCatalog
from core.operations import Principal, Mode
from core.pilot_gate import PilotGate
from core.preflight import CatalogPair
from core.store import Store, StoreError
from core.unified_mock import UnifiedMock
from test_durable_store import event, TENANT

START, END = "2026-12-30T00:00:00+03:00", "2026-12-31T00:00:00+03:00"

class UnifiedTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"unified.db"
        self.t=1798614000
        self.store=Store(self.path,clock=lambda:self.t)
        self.catalog=ReferenceCatalog(TENANT,"v1",[
            CatalogPair(kind,m,d) for kind,m,d in [
                ("client","mock-1","d-client"),("client","mock-2","d-client-2"),
                ("staff","staff-1","d-staff"),("staff","staff-2","d-staff-2"),
                ("service","svc-1","d-service"),("service","svc-2","d-service-2"),
                ("resource","room-1","d-room")]])
        self.m,self.d=GuardedMockAdapter("myclio"),GuardedMockAdapter("dikidi")
        self.op=Principal("operator",TENANT,"operator")
        self.u=UnifiedMock(self.store,self.m,self.d,self.catalog)

    def tearDown(self):
        self.temp.cleanup()

    def fixture(self,n=1,origin="myclio",**fields):
        e=event(n,origin)
        if origin=="dikidi":
            e["record"].update(client_ref="d-client",staff_id="d-staff",service_ids=["d-service"])
        e["record"].update(fields)
        return e

    def approve(self,origin="myclio",n=1,ttl=120):
        p=self.u.plan(self.op,START,END,direction=origin)
        a=self.u.approve(self.op,START,END,direction=origin,reviewed_fingerprint=p["input_fingerprint"],
                        selection=[f"{origin}-{n}"],ttl_seconds=ttl)
        return a

    def submit(self,a,origin="myclio"):
        return self.u.submit(self.op,a,START,END,direction=origin)

    def drain(self):
        result=[]
        for _ in range(20):
            j=self.u.run_one(self.op)
            if j is None: return result
            result.append(self.store.get(TENANT,j)["state"])
        self.fail("queue did not drain")

    def pair(self,origin="myclio"):
        native=self.m if origin=="myclio" else self.d
        target=self.d if origin=="myclio" else self.m
        e=self.fixture(origin=origin)
        native.seed(e)
        a=self.approve(origin)
        r=self.submit(a,origin)
        self.assertEqual(self.drain(),["SYNCED"])
        b=target.lookup(TENANT,self.store.get(TENANT,r["jobs"][0])["target_id"])
        return e,b,a

    def edit(self,e,revision,**fields):
        x=copy.deepcopy(e)
        x.update(event_id="event-"+revision,source_revision=revision,causation_id=None)
        x["record"].update(fields)
        return x

    def test_create_review_translate_and_readback_both_directions(self):
        a,b,receipt=self.pair()
        self.assertEqual(b["record"]["staff_id"],"d-staff")
        self.assertEqual(self.submit(receipt)["reserved"],1)
        second=self.fixture(2,"dikidi",start_at="2026-12-30T12:00:00+03:00",end_at="2026-12-30T12:30:00+03:00")
        self.d.seed(second)
        r=self.submit(self.approve("dikidi",2),"dikidi")
        self.assertEqual(self.drain(),["SYNCED"])
        target=self.m.lookup(TENANT,self.store.get(TENANT,r["jobs"][0])["target_id"])
        self.assertEqual(target["record"]["service_ids"],["svc-1"])
        self.assertEqual((self.m.writes,self.d.writes),(1,1))

    def test_preview_and_approval_do_not_enqueue_or_write(self):
        self.m.seed(self.fixture())
        self.approve()
        self.assertEqual(self.drain(),[])
        self.assertEqual((self.m.writes,self.d.writes),(0,0))

    def test_new_records_not_admitted_by_automatic_scan(self):
        self.m.seed(self.fixture())
        self.d.seed(self.fixture(origin="dikidi"))
        self.assertEqual(self.u.observe_linked(self.op)["jobs"],[])
        self.assertEqual(self.drain(),[])

    def test_linked_edit_move_reverse_and_cancel(self):
        a,b,_=self.pair()
        a=self.edit(a,"move",start_at="2026-12-30T11:00:00+03:00",end_at="2026-12-30T11:30:00+03:00")
        self.m.seed(a)
        self.u.observe_linked(self.op)
        self.assertIn("SYNCED",self.drain())
        b=self.d.lookup(TENANT,b["source_entity_id"])
        self.assertEqual(b["record"]["start_at"],a["record"]["start_at"])
        b=self.edit(b,"reverse",staff_id="d-staff-2",service_ids=["d-service-2"])
        self.d.seed(b); self.u.observe_linked(self.op)
        self.assertIn("SYNCED",self.drain())
        a=self.m.lookup(TENANT,a["source_entity_id"])
        self.assertEqual(a["record"]["staff_id"],"staff-2")
        a=self.edit(a,"cancel",state="cancelled"); a["operation"]="cancel"
        self.m.seed(a); self.u.observe_linked(self.op)
        self.assertIn("SYNCED",self.drain())
        self.assertEqual(self.d.lookup(TENANT,b["source_entity_id"])["record"]["state"],"cancelled")

    def test_missing_link_does_not_cancel(self):
        a,b,_=self.pair()
        del self.d.records[(TENANT,b["source_entity_id"])]
        r=self.u.observe_linked(self.op)
        self.assertEqual(r["missing_links"],1)
        self.assertEqual(self.drain(),[])
        self.assertEqual(self.m.lookup(TENANT,a["source_entity_id"])["record"]["state"],"planned")

    def test_stale_review_and_expiry(self):
        a=self.fixture(); self.m.seed(a); token=self.approve()
        self.m.seed(self.edit(a,"changed",staff_id="staff-2"))
        with self.assertRaisesRegex(StoreError,"STALE_PREVIEW"): self.submit(token)
        token=self.approve(ttl=1); self.t+=1
        with self.assertRaisesRegex(StoreError,"APPROVAL_EXPIRED"): self.submit(token)
        self.assertEqual(self.drain(),[])

    def test_concurrent_submit_replay(self):
        self.m.seed(self.fixture()); a=self.approve()
        with ThreadPoolExecutor(max_workers=4) as pool:
            rs=list(pool.map(lambda _:self.submit(a),range(4)))
        self.assertTrue(all(r==rs[0] for r in rs))
        self.assertEqual(self.drain(),["SYNCED"])
        self.assertEqual(self.d.writes,1)

    def test_lost_response_restart_and_receipt(self):
        self.m.seed(self.fixture()); a=self.approve(); r=self.submit(a)
        self.d.lose_next_response=True
        self.assertEqual(self.drain(),["UNKNOWN"])
        self.store=Store(self.path,clock=lambda:self.t)
        self.u=UnifiedMock(self.store,self.m,self.d,self.catalog)
        self.assertEqual(self.submit(a),r)
        self.assertTrue(self.u.reconcile(self.op,r["jobs"][0]))
        self.assertEqual(self.d.writes,1)
        self.assertEqual(self.store.get(TENANT,r["jobs"][0])["state"],"SYNCED")

    def test_conflicting_changes_no_overwrite(self):
        a,b,_=self.pair()
        self.m.seed(self.edit(a,"m-change",staff_id="staff-2"))
        self.d.seed(self.edit(b,"d-change",service_ids=["d-service-2"]))
        self.u.observe_linked(self.op)
        self.assertEqual(self.drain(),["CONFLICT","CONFLICT"])
        self.assertEqual((self.m.writes,self.d.writes),(0,1))

    def test_slot_occupied_after_approval(self):
        self.m.seed(self.fixture()); a=self.approve(); r=self.submit(a)
        d=self.fixture(2,"dikidi",client_ref="d-client-2")
        self.d.seed(d)
        self.assertEqual(self.drain(),["NEEDS_REVIEW"])
        self.assertEqual(self.d.writes,0)

    def test_scope_and_pause(self):
        self.m.seed(self.fixture())
        with self.assertRaisesRegex(StoreError,"ROLE_DENIED"):
            self.u.observe_linked(Principal("viewer",TENANT,"viewer"))
        a=self.approve()
        self.u.operations.set_mode(self.op,TENANT,Mode.PAUSED)
        with self.assertRaisesRegex(StoreError,"PAUSED"): self.submit(a)
        self.assertEqual(self.drain(),[])
        self.u.operations.set_mode(self.op,TENANT,Mode.MOCK)
        self.submit(a)
        self.assertEqual(self.drain(),["SYNCED"])

    def test_unmapped_raw_gate_cannot_use_mapped_db(self):
        with self.assertRaisesRegex(StoreError,"PILOT_CATALOG_BINDING"):
            PilotGate(self.store)

    def test_boundary_crossing_blocks_preview(self):
        self.m.seed(self.fixture(start_at="2026-12-29T23:30:00+03:00",end_at="2026-12-30T00:30:00+03:00"))
        with self.assertRaisesRegex(StoreError,"INCOMPLETE_COVERAGE"):
            self.u.plan(self.op,START,END,direction="myclio")
