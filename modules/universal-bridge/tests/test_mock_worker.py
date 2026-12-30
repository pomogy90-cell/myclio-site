import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.mock_worker import MockAdapter, MockWorker
from core.store import Store
from test_durable_store import event, TENANT

class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/"mock.sqlite3")
        self.m,self.d=MockAdapter("myclio"),MockAdapter("dikidi")
        self.worker=MockWorker(self.store,self.m,self.d)
    def tearDown(self):
        self.temp.cleanup()
    def send(self,e):
        adapter=self.m if e["origin"]=="myclio" else self.d
        adapter.seed(e); j=self.store.enqueue(e)
        self.assertEqual(self.worker.run_one(TENANT),j)
        return self.store.get(TENANT,j)
    def pair(self):
        e=event(); r=self.send(e)
        self.assertEqual(r["state"],"SYNCED")
        return e,self.d.lookup(TENANT,r["target_id"])
    def edit(self,e,staff,rev):
        x=copy.deepcopy(e); x["record"]["staff_id"]=staff
        x.update(event_id="edit-"+rev,source_revision=rev,causation_id=None)
        return x
    def test_create_both_directions(self):
        self.assertEqual(self.send(event(1))["state"],"SYNCED")
        e=event(2,origin="dikidi"); e["record"]["staff_id"]="different"
        self.assertEqual(self.send(e)["state"],"SYNCED")
        self.assertEqual((self.m.writes,self.d.writes),(1,1))
    def test_echo_then_real_reverse_edit(self):
        e,d=self.pair()
        self.assertEqual(self.send(d)["state"],"NO_CHANGE")
        self.assertEqual(self.m.writes,0)
        changed=self.edit(d,"staff-new","rev-new")
        self.assertEqual(self.send(changed)["state"],"SYNCED")
        self.assertEqual(self.m.lookup(TENANT,e["source_entity_id"])["record"]["staff_id"],"staff-new")
    def test_update_same_id(self):
        e,d=self.pair()
        r=self.send(self.edit(e,"staff-new","rev-new"))
        self.assertEqual(r["state"],"SYNCED"); self.assertEqual(r["target_id"],d["source_entity_id"])
        self.assertEqual(len(self.d.records),1)
    def test_explicit_cancel(self):
        e,d=self.pair()
        x=self.edit(e,"staff-1","rev-cancel"); x["operation"]="cancel"; x["record"]["state"]="cancelled"
        r=self.send(x)
        self.assertEqual(r["state"],"SYNCED")
        self.assertEqual(self.d.lookup(TENANT,d["source_entity_id"])["record"]["state"],"cancelled")
    def test_conflict_no_overwrite(self):
        e,d=self.pair(); self.d.seed(self.edit(d,"staff-other","rev-d"))
        r=self.send(self.edit(e,"staff-new","rev-m"))
        self.assertEqual(r["state"],"CONFLICT"); self.assertEqual(self.d.writes,1)
    def test_unknown_recovery_no_second_save(self):
        self.d.lose_next_response=True
        r=self.send(event())
        self.assertEqual(r["state"],"UNKNOWN")
        self.assertIsNone(self.worker.run_one(TENANT))
        self.assertTrue(self.worker.verify_unknown(TENANT,r["id"]))
        self.assertEqual(self.store.get(TENANT,r["id"])["state"],"SYNCED"); self.assertEqual(self.d.writes,1)
    def test_ambiguous_candidate_no_create(self):
        self.d.seed(event(origin="dikidi"))
        r=self.send(event())
        self.assertEqual(r["state"],"NEEDS_REVIEW"); self.assertEqual(self.d.writes,0)
    def test_stale_source_not_written(self):
        e=event(); self.m.seed(e); j=self.store.enqueue(e)
        self.m.seed(self.edit(e,"staff-new","rev-new")); self.worker.run_one(TENANT)
        self.assertEqual(self.store.get(TENANT,j)["state"],"SUPERSEDED"); self.assertEqual(self.d.writes,0)
    def test_target_mutation_between_read_and_write(self):
        e,d=self.pair()
        self.d.before_update=lambda:self.d.seed(self.edit(d,"staff-other","rev-race"))
        r=self.send(self.edit(e,"staff-new","rev-new"))
        self.assertEqual(r["state"],"UNKNOWN"); self.assertEqual(self.d.writes,1)
        self.assertFalse(self.worker.verify_unknown(TENANT,r["id"]))
    def test_filter_disappearance_not_cancel(self):
        e,d=self.pair(); del self.d.records[(TENANT,d["source_entity_id"])]
        r=self.send(self.edit(e,"staff-new","rev-new"))
        self.assertEqual(r["state"],"NEEDS_REVIEW"); self.assertEqual(self.d.writes,1)
