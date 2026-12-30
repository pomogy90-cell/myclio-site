"""Isolated SQLite and synthetic fixture tests; no external CRM or network."""
import copy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.store import Store, StoreError
from test_draft_contracts import E

TENANT = E["tenant_id"]


def event(n=1, origin="myclio", tenant=TENANT):
    e=copy.deepcopy(E)
    e.update(tenant_id=tenant,origin=origin,event_id=f"{origin}-evt-{n}",source_entity_id=f"{origin}-{n}")
    e["record"]["booking_id"]=e["source_entity_id"]
    return e


def target(source, n=1):
    e=copy.deepcopy(source)
    origin="dikidi" if source["origin"]=="myclio" else "myclio"
    e.update(origin=origin,event_id=f"target-{origin}-{n}",source_entity_id=f"{origin}-{n}",
             source_revision="target-r1",causation_id=source["event_id"])
    e["record"]["booking_id"]=e["source_entity_id"]
    return e


class DurableStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"test.sqlite3"
        self.t=1798614000.0
        self.store=Store(self.path,clock=lambda:self.t)
    def tearDown(self):
        self.temp.cleanup()
    def restart(self):
        self.store=Store(self.path,clock=lambda:self.t)
    def claim(self):
        return self.store.claim(TENANT,lease_seconds=5)
    def sync(self, e):
        j=self.store.enqueue(e); r=self.claim()
        self.assertEqual(r["id"],j)
        self.assertTrue(self.store.prepare_send(TENANT,j,r["lease_token"],create=True))
        self.assertTrue(self.store.confirm_readback(TENANT,j,token=r["lease_token"],target_event=target(e,j)))
        return j
    def test_durable_enqueue_and_replay(self):
        e=event(); a=self.store.enqueue(e); self.restart()
        self.assertEqual(a,self.store.enqueue(e))
        e["event_id"]="different-delivery"
        self.assertEqual(a,self.store.enqueue(e))
        self.assertEqual(self.store.get(TENANT,a)["state"],"READY")
    def test_event_id_reuse_rejected(self):
        e=event(); self.store.enqueue(e)
        e["record"]["staff_id"]="changed"
        with self.assertRaisesRegex(StoreError,"EVENT_ID_REUSE"): self.store.enqueue(e)
    def test_revision_reuse_rejected(self):
        e=event(); self.store.enqueue(e)
        e["event_id"]="new"; e["record"]["staff_id"]="changed"
        with self.assertRaisesRegex(StoreError,"REVISION_REUSE"): self.store.enqueue(e)
    def test_tenant_isolation(self):
        a=self.store.enqueue(event()); b=self.store.enqueue(event(tenant="synthetic-other"))
        self.assertNotEqual(a,b)
        with self.assertRaisesRegex(StoreError,"JOB_NOT_FOUND"): self.store.get("synthetic-other",a)
        self.assertIsNotNone(self.store.claim("synthetic-other"))
        self.assertIsNotNone(self.claim())
    def test_live_and_pii_rejected(self):
        with self.assertRaisesRegex(StoreError,"MOCK_ONLY_TENANT"): self.store.enqueue(event(tenant="real"))
        e=event(); e["record"]["client_name"]="synthetic person"
        with self.assertRaisesRegex(StoreError,"MOCK_PII_FORBIDDEN"): self.store.enqueue(e)
    def test_calendar_and_interval_validation(self):
        e=event(); e["record"]["start_at"]="2026-02-31T10:00:00+03:00"
        with self.assertRaisesRegex(StoreError,"INVALID_TIME"): self.store.enqueue(e)
        e=event(); e["record"]["end_at"]=e["record"]["start_at"]
        with self.assertRaisesRegex(StoreError,"INVALID_INTERVAL"): self.store.enqueue(e)
    def test_concurrent_claim(self):
        for i in range(10): self.store.enqueue(event(i))
        def worker(_):
            return Store(self.path,clock=lambda:self.t).claim(TENANT)
        with ThreadPoolExecutor(max_workers=8) as pool:
            rows=list(pool.map(worker,range(8)))
        self.assertEqual(sum(r is not None for r in rows),1)
    def test_expired_before_send_retries_and_fences_old_token(self):
        j=self.store.enqueue(event()); old=self.claim(); self.t+=6; self.restart()
        r=self.claim(); self.assertEqual(r["id"],j); self.assertNotEqual(old["lease_token"],r["lease_token"])
        with self.assertRaisesRegex(StoreError,"STALE_LEASE"):
            self.store.prepare_send(TENANT,j,old["lease_token"],create=True)
        self.assertEqual(r["attempts"],2)
    def test_crash_after_send_intent_never_retries(self):
        e=event(); j=self.store.enqueue(e); r=self.claim()
        self.assertTrue(self.store.prepare_send(TENANT,j,r["lease_token"],create=True))
        self.store.enqueue(event(2)); self.t+=6; self.restart()
        self.assertIsNone(self.claim()); self.assertEqual(self.store.get(TENANT,j)["state"],"UNKNOWN")
        self.assertTrue(self.store.confirm_readback(TENANT,j,target_event=target(e)))
        self.assertEqual(self.store.get(TENANT,j)["state"],"SYNCED")
        self.assertIsNotNone(self.claim())
    def test_retry_limit_and_delay(self):
        j=self.store.enqueue(event())
        for attempt in range(3):
            r=self.claim(); self.store.retry_before_send(TENANT,j,r["lease_token"],4)
            self.assertIsNone(self.claim()); self.t+=4
        self.assertEqual(self.store.get(TENANT,j)["state"],"NEEDS_REVIEW")
    def test_pause_fences_send(self):
        j=self.store.enqueue(event()); r=self.claim(); self.store.pause(TENANT)
        self.assertFalse(self.store.prepare_send(TENANT,j,r["lease_token"],create=True))
        self.restart(); self.assertIsNone(self.claim())
        self.store.enqueue(event(2)); self.assertIsNone(self.claim()); self.store.pause(TENANT,False)
        self.assertIsNotNone(self.claim())
    def test_daily_cap_survives_restart(self):
        for i in range(1,11): self.sync(event(i))
        self.restart(); j=self.store.enqueue(event(11)); r=self.claim()
        self.assertFalse(self.store.prepare_send(TENANT,j,r["lease_token"],create=True))
        self.assertEqual(self.store.get(TENANT,j)["safe_error"],"DAILY_LIMIT")
        self.t+=86400; self.sync(event(12))
    def test_confirm_wrong_tenant_denied_without_state_change(self):
        e=event(); j=self.store.enqueue(e); r=self.claim(); self.store.prepare_send(TENANT,j,r["lease_token"],create=True)
        t=target(e); t["tenant_id"]="synthetic-other"
        with self.assertRaisesRegex(StoreError,"READBACK_SCOPE"): self.store.confirm_readback(TENANT,j,token=r["lease_token"],target_event=t)
        self.assertEqual(self.store.get(TENANT,j)["state"],"VERIFYING")
    def test_readback_conflict_quarantines_tenant(self):
        e=event(); j=self.store.enqueue(e); r=self.claim(); self.store.prepare_send(TENANT,j,r["lease_token"],create=True)
        t=target(e); t["record"]["staff_id"]="different"
        self.assertFalse(self.store.confirm_readback(TENANT,j,token=r["lease_token"],target_event=t))
        self.store.enqueue(event(2)); self.assertIsNone(self.claim())
        self.assertEqual(self.store.get(TENANT,j)["state"],"CONFLICT")
    def test_mapping_unique_and_history(self):
        e=event(); j=self.sync(e)
        with sqlite3.connect(self.path) as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM links").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM link_history WHERE job_id=?",(j,)).fetchone()[0],1)
        e2=event(2); j2=self.store.enqueue(e2); r=self.claim(); self.store.prepare_send(TENANT,j2,r["lease_token"],create=True)
        self.assertFalse(self.store.confirm_readback(TENANT,j2,token=r["lease_token"],target_event=target(e2,j)))
        self.assertEqual(self.store.get(TENANT,j2)["safe_error"],"MAPPING_COLLISION")
        with sqlite3.connect(self.path) as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM links").fetchone()[0],1)
    def test_reverse_mapping(self):
        e=event(origin="dikidi"); j=self.sync(e)
        with sqlite3.connect(self.path) as c:
            self.assertEqual(c.execute("SELECT dikidi_id FROM links").fetchone()[0],e["source_entity_id"])
        self.assertEqual(self.store.get(TENANT,j)["state"],"SYNCED")
    def test_unlinked_cancel_cannot_create(self):
        e=event(); e["operation"]="cancel"; e["record"]["state"]="cancelled"
        j=self.store.enqueue(e); r=self.claim()
        self.assertFalse(self.store.prepare_send(TENANT,j,r["lease_token"],create=True))
        self.assertEqual(self.store.get(TENANT,j)["state"],"NEEDS_REVIEW")
    def test_audit_has_no_payload(self):
        j=self.sync(event())
        rows=self.store.list_audit(TENANT)
        self.assertEqual([x["transition"] for x in rows],["READY","PROCESSING","SEND_INTENT","SYNCED"])
        self.assertNotIn("payload",str(rows))
    def test_lead_waits(self):
        e=event(); e["entity_type"]="lead"
        e["record"].update(booking_id=None,lead_id=e["source_entity_id"],state="waiting_details",staff_id=None,service_ids=[],start_at=None,end_at=None)
        j=self.store.enqueue(e)
        self.assertEqual(self.store.get(TENANT,j)["state"],"WAITING_DETAILS")
        self.assertIsNone(self.claim())


if __name__=="__main__":
    unittest.main()
