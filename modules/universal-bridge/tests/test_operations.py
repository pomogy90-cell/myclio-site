import tempfile
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.operations import Mode, Operations, Principal
from core.store import Store, StoreError
from test_durable_store import event, TENANT

class OperationsTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"ops.db"
        self.now=1798614000.
        self.store=Store(self.path,clock=lambda:self.now)
        self.ops=Operations(self.store)
        self.viewer=Principal("view",TENANT,"viewer")
        self.operator=Principal("op",TENANT,"operator")

    def test_scoped_counts_no_payload(self):
        self.store.enqueue(event())
        self.store.enqueue(event(2,tenant="synthetic-other"))
        report=self.ops.snapshot(self.viewer,TENANT)
        self.assertEqual(report["states"],{"READY":1})
        self.assertEqual(set(report),{"mode","states","oldest_due_seconds","alerts"})
        self.assertNotIn("myclio-evt-1",repr(report))
        with self.assertRaisesRegex(StoreError,"SCOPE_DENIED"):
            self.ops.snapshot(self.viewer,"synthetic-other")

    def test_role_guard(self):
        with self.assertRaisesRegex(StoreError,"ROLE_DENIED"):
            self.ops.set_mode(self.viewer,TENANT,Mode.PAUSED)
        self.assertEqual(self.ops.snapshot(self.viewer,TENANT)["mode"],"MOCK")
        with self.assertRaisesRegex(StoreError,"ROLE_DENIED"):
            Principal("bad",TENANT,"admin")

    def test_pause_resume_persists(self):
        self.store.enqueue(event())
        self.ops.set_mode(self.operator,TENANT,Mode.PAUSED)
        restart=Store(self.path,clock=lambda:self.now)
        self.assertIsNone(restart.claim(TENANT))
        self.assertEqual(Operations(restart).snapshot(self.viewer,TENANT)["mode"],"PAUSED")
        Operations(restart).set_mode(self.operator,TENANT,Mode.MOCK)
        self.assertIsNotNone(restart.claim(TENANT))
        audit=restart.list_audit(TENANT)
        self.assertTrue(any(x["transition"]=="PAUSED" for x in audit))

    def test_live_and_assisted_denied(self):
        for mode in (Mode.LIVE,Mode.ASSISTED,Mode.DRY_RUN,"MOCK"):
            with self.assertRaisesRegex(StoreError,"MODE_NOT_IMPLEMENTED"):
                self.ops.set_mode(self.operator,TENANT,mode)

    def test_dry_run_no_side_effects(self):
        job=self.store.enqueue(event())
        before=self.store.get(TENANT,job)
        audit=self.store.list_audit(TENANT)
        result=self.ops.dry_run(self.viewer,TENANT)
        self.assertEqual(result["writes"],0)
        self.assertFalse(result["would_execute"])
        self.assertEqual(self.store.get(TENANT,job),before)
        self.assertEqual(self.store.list_audit(TENANT),audit)

    def test_unknown_survives_resume(self):
        j=self.store.enqueue(event())
        r=self.store.claim(TENANT)
        self.store.prepare_send(TENANT,j,r["lease_token"],create=True)
        self.store.mark_unknown(TENANT,j,r["lease_token"])
        self.store.enqueue(event(2))
        self.ops.set_mode(self.operator,TENANT,Mode.PAUSED)
        self.ops.set_mode(self.operator,TENANT,Mode.MOCK)
        self.assertIsNone(self.store.claim(TENANT))
        self.assertIn("UNKNOWN_RESULT",self.ops.snapshot(self.viewer,TENANT)["alerts"])

    def test_delay_and_backlog_alerts(self):
        for i in range(10):
            self.store.enqueue(event(i))
        self.now+=301
        report=self.ops.snapshot(self.viewer,TENANT)
        self.assertEqual(report["oldest_due_seconds"],301)
        self.assertIn("QUEUE_BACKLOG",report["alerts"])
        self.assertIn("QUEUE_DELAY",report["alerts"])
