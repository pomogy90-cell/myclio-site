import copy
from pathlib import Path
import tempfile
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.mock_worker import MockAdapter, MockWorker
from core.observer import Observer
from core.store import Store, StoreError
from test_durable_store import event, TENANT

class ObserverTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store=Store(Path(temp.name)/"obs.db")
        self.m,self.d=MockAdapter("myclio"),MockAdapter("dikidi")
        self.obs=Observer(self.store,self.m,self.d)
        self.worker=MockWorker(self.store,self.m,self.d)

    def test_scans_both_and_repeat_is_idempotent(self):
        a,b=event(),event(2,origin="dikidi")
        b["record"]["staff_id"]="staff-other"
        self.m.seed(a)
        self.d.seed(b)
        jobs=self.obs.scan(TENANT)
        self.assertEqual(len(jobs),2)
        self.assertEqual(jobs,self.obs.scan(TENANT))
        self.worker.run_one(TENANT)
        self.worker.run_one(TENANT)
        self.assertEqual([self.store.get(TENANT,j)["state"] for j in jobs],["SYNCED","SYNCED"])
        self.assertEqual((self.m.writes,self.d.writes),(1,1))
        # Subsequent observations ingest generated echoes, NOT new mutations.
        self.obs.scan(TENANT)
        self.worker.run_one(TENANT)
        self.worker.run_one(TENANT)
        self.assertEqual((self.m.writes,self.d.writes),(1,1))

    def test_batch_is_atomic_on_late_replay_conflict(self):
        e=event(2)
        original=self.store.enqueue(e)
        x=copy.deepcopy(e); x["record"]["staff_id"]="changed"
        with self.assertRaisesRegex(StoreError,"EVENT_ID_REUSE"):
            self.store.enqueue_batch(TENANT,[event(1),x])
        self.assertEqual(self.store.claim(TENANT)["id"],original)
        with self.store.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM jobs").fetchone()[0],1)

    def test_batch_scope_mismatch_no_jobs(self):
        with self.assertRaisesRegex(StoreError,"BATCH_SCOPE"):
            self.store.enqueue_batch(TENANT,[event(),event(2,tenant="synthetic-other")])
        self.assertIsNone(self.store.claim(TENANT))

    def test_removed_source_not_cancellation(self):
        self.m.seed(event())
        job=self.obs.scan(TENANT)[0]
        self.worker.run_one(TENANT)
        self.assertEqual(self.store.get(TENANT,job)["state"],"SYNCED")
        self.m.records.clear()
        self.obs.scan(TENANT)
        self.worker.run_one(TENANT)
        self.assertEqual(self.d.writes,1)
        self.assertEqual(self.m.writes,0)

    def test_corrupt_observation_pauses_and_rejects_all(self):
        e=event(); self.m.seed(e)
        other=event(2,origin="dikidi"); self.d.seed(other)
        self.d.records[(TENANT, other["source_entity_id"])]["tenant_id"]="synthetic-other"
        with self.assertRaisesRegex(StoreError,"MOCK_SCOPE"):
            self.obs.scan(TENANT)
        self.assertIsNone(self.store.claim(TENANT))
        with self.store.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
            self.assertTrue(self.store._paused(c,TENANT))

    def test_reject_arbitrary_adapter(self):
        with self.assertRaisesRegex(StoreError,"MOCK_ADAPTERS_ONLY"):
            Observer(self.store,object(),self.d)
