"""Actual Chromium integration tests using only ephemeral loopback fixtures."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from core.browser_mock import BrowserMockAdapter, BrowserMockWorker, MockCabinet
from core.store import Store, StoreError
from test_durable_store import event, TENANT


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("BRIDGE_TEST_CHROMIUM") or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Store(self.root/"queue.db")
        self.m, self.d = self.cabinet("myclio"), self.cabinet("dikidi")
        self.ma, self.da = self.adapter(self.m), self.adapter(self.d)
        self.worker = BrowserMockWorker(self.store,self.ma,self.da)

    def cabinet(self, origin):
        obj = MockCabinet(self.root/(origin+".db"),origin,page_size=2)
        self.addCleanup(obj.close)
        return obj

    def adapter(self, cabinet):
        obj = BrowserMockAdapter(self.browser,cabinet)
        self.addCleanup(obj.close)
        return obj

    def send(self,e):
        (self.m if e["origin"]=="myclio" else self.d).seed(e)
        j=self.store.enqueue(e)
        self.assertEqual(self.worker.run_one(TENANT),j)
        return self.store.get(TENANT,j)

    def pair(self):
        e=event(); result=self.send(e)
        self.assertEqual(result["state"],"SYNCED")
        return e,self.da.lookup(TENANT,result["target_id"])

    def edit(self,e,rev,staff=None):
        e=copy.deepcopy(e)
        e.update(event_id="edit-"+rev,source_revision=rev,causation_id=None)
        if staff:
            e["record"]["staff_id"]=staff
        return e

    def test_create_both_directions_and_echo(self):
        e,d=self.pair()
        self.assertEqual(self.send(d)["state"],"NO_CHANGE")
        x=event(2,origin="dikidi")
        x["record"]["staff_id"]="staff-new"
        self.assertEqual(self.send(x)["state"],"SYNCED")
        self.assertEqual((self.m.writes,self.d.writes),(1,1))

    def test_move_and_reverse_field_edit(self):
        e,d=self.pair()
        x=self.edit(e,"rev-move")
        x["record"].update(start_at="2026-12-31T14:00:00+03:00",end_at="2026-12-31T15:00:00+03:00")
        r=self.send(x)
        self.assertEqual((r["state"],r["target_id"]),("SYNCED",d["source_entity_id"]))
        y=self.edit(self.da.lookup(TENANT,r["target_id"]),"rev-reverse","staff-new")
        self.assertEqual(self.send(y)["state"],"SYNCED")
        self.assertEqual(self.ma.lookup(TENANT,e["source_entity_id"])["record"]["staff_id"],"staff-new")

    def test_cancel_both_directions(self):
        for direction in ("myclio","dikidi"):
            e=event(1 if direction=="myclio" else 2,origin=direction)
            e["record"]["staff_id"]="staff-"+direction
            r=self.send(e)
            self.assertEqual(r["state"],"SYNCED")
            x=self.edit(e,"cancel-"+direction)
            x["operation"]="cancel"
            x["record"]["state"]="cancelled"
            self.assertEqual(self.send(x)["state"],"SYNCED")
            a=self.da if direction=="myclio" else self.ma
            self.assertEqual(a.lookup(TENANT,r["target_id"])["record"]["state"],"cancelled")

    def test_lost_response_restart_no_duplicate(self):
        self.d.lose_next_response=True
        r=self.send(event())
        self.assertEqual(r["state"],"UNKNOWN")
        self.assertEqual(self.d.writes,1)
        self.store=Store(self.root/"queue.db")
        # A second cabinet instance over the same file simulates a fresh server.
        d2=self.cabinet("dikidi")
        a2=self.adapter(d2)
        self.worker=BrowserMockWorker(self.store,self.ma,a2)
        self.assertIsNone(self.worker.run_one(TENANT))
        self.assertTrue(self.worker.verify_unknown(TENANT,r["id"]))
        self.assertEqual(self.store.get(TENANT,r["id"])["state"],"SYNCED")
        self.assertEqual(d2.writes,1)

    def test_concurrent_target_change(self):
        e,d=self.pair()
        self.d.before_update=lambda:self.d.seed(self.edit(d,"race","staff-race"))
        r=self.send(self.edit(e,"rev-source","staff-source"))
        self.assertEqual(r["state"],"UNKNOWN")
        self.assertFalse(self.worker.verify_unknown(TENANT,r["id"]))
        self.assertEqual(self.d.writes,1)
        self.assertEqual(self.da.lookup(TENANT,d["source_entity_id"])["record"]["staff_id"],"staff-race")

    def test_pagination_and_scope(self):
        for n in range(5): self.d.seed(event(n,origin="dikidi"))
        self.d.seed(event(9,origin="dikidi",tenant="synthetic-other"))
        self.assertEqual(len(self.da.observe(TENANT)),5)
        self.assertEqual(len(self.da.observe("synthetic-other")),1)
        self.assertIsNone(self.da.lookup(TENANT,"dikidi-9"))
        self.assertEqual(self.send(event())["state"],"NEEDS_REVIEW")
        self.assertEqual(self.d.writes,0)

    def test_dom_change_pauses_before_write(self):
        self.m.seed(event()); self.store.enqueue(event())
        self.d.broken_ui=True
        with self.assertRaisesRegex(StoreError,"MOCK_UI_CHANGED"):
            self.worker.run_one(TENANT)
        self.assertEqual(self.d.writes,0)
        self.d.broken_ui=False
        self.assertIsNone(self.worker.run_one(TENANT))

    def test_incomplete_listing_no_save(self):
        self.d.seed(event(origin="dikidi"))
        self.d.incomplete=True
        self.m.seed(event()); self.store.enqueue(event())
        with self.assertRaisesRegex(StoreError,"MOCK_INCOMPLETE"):
            self.worker.run_one(TENANT)
        self.assertEqual(self.d.writes,0)

    def test_nonfixture_tenant_rejected(self):
        with self.assertRaisesRegex(StoreError,"MOCK_ONLY_TENANT"):
            self.da.observe("live")

    def test_conflict_no_overwrite(self):
        e,d=self.pair()
        self.d.seed(self.edit(d,"target-edit","staff-other"))
        self.assertEqual(self.send(self.edit(e,"source-edit","staff-new"))["state"],"CONFLICT")
        self.assertEqual(self.d.writes,1)
