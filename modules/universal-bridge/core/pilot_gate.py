"""Synthetic-only reviewed batch admission. No real credentials or transport.

Trusted local caller supplies freshly collected complete snapshots and Principal.
Approval binds a *specific* preview and subset; no authorization for LIVE.
Shared fixture IDs are the default; a pinned mapped synthetic worker can translate IDs.
"""
from datetime import datetime
import json
import uuid

from core.operations import Operations
from core.preflight import Catalog, preview
from core.store import MOSCOW, Store, StoreError, canonical, safe_id


class PilotGate:
    def __init__(self, store, *, reference_catalog=None):
        if type(store) is not Store:
            raise StoreError("MOCK_STORE_ONLY")
        from core.mapped_sync import ReferenceCatalog
        if reference_catalog is not None and type(reference_catalog) is not ReferenceCatalog:
            raise StoreError("CATALOG_SCOPE")
        self.store, self.reference_catalog = store, reference_catalog
        with store.tx() as c:
            self._assert_binding(c)
            c.execute("""CREATE TABLE IF NOT EXISTS pilot_approvals(
                tenant TEXT NOT NULL, approval_id TEXT NOT NULL, operator TEXT NOT NULL,
                fingerprint TEXT NOT NULL, direction TEXT NOT NULL, selection TEXT NOT NULL,
                expires REAL NOT NULL, status TEXT NOT NULL, receipt TEXT,
                PRIMARY KEY(tenant,approval_id))""")
            c.execute("""CREATE TABLE IF NOT EXISTS pilot_reservations(
                tenant TEXT NOT NULL, day TEXT NOT NULL, used INTEGER NOT NULL CHECK(used BETWEEN 1 AND 10),
                PRIMARY KEY(tenant,day))""")

    def _assert_binding(self, c):
        mapped = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mapped_catalog'").fetchone()
        binding = c.execute("SELECT tenant,fingerprint FROM mapped_catalog WHERE guard=1").fetchone() if mapped else None
        ref = self.reference_catalog
        expected = (ref.tenant, ref.fingerprint) if ref else None
        if (tuple(binding) if binding else None) != expected:
            raise StoreError("PILOT_CATALOG_BINDING")

    def _plan(self, tenant, catalog, myclio, dikidi, direction, links, limit, used):
        if type(catalog) is not Catalog:
            raise StoreError("CATALOG_SCOPE")
        # Store/MockWorker currently compare shared reference IDs. Do not silently
        # put translated production-like IDs into a worker that cannot handle them.
        if self.reference_catalog is not None:
            if (tenant != self.reference_catalog.tenant or catalog.fingerprint() != self.reference_catalog.fingerprint):
                raise StoreError("PILOT_CATALOG_BINDING")
        elif any(value != normalized for (kind, value), normalized in catalog._map["dikidi"].items()):
            raise StoreError("WORKER_CATALOG_TRANSLATION_UNAVAILABLE")
        return preview(tenant, catalog, myclio, dikidi, direction=direction,
                       links=links, limit=limit, used=used)

    @staticmethod
    def _selection(plan, selection):
        if not isinstance(selection, (list, tuple)) or not 1 <= len(selection) <= 10:
            raise StoreError("INVALID_SELECTION")
        ids = sorted(safe_id(x) for x in selection)
        if len(set(ids)) != len(ids):
            raise StoreError("INVALID_SELECTION")
        eligible = {x["source_id"] for x in plan["decisions"] if x["status"] == "PROPOSE_CREATE"}
        if not set(ids) <= eligible:
            raise StoreError("SELECTION_NOT_ELIGIBLE")
        return ids

    def approve(self, principal, tenant, catalog, myclio, dikidi, *, direction,
                reviewed_fingerprint, selection, links=(), limit=10, used=0, ttl_seconds=120):
        Operations._authorize(principal, tenant, write=True)
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 300:
            raise StoreError("INVALID_APPROVAL_TTL")
        plan = self._plan(tenant, catalog, myclio, dikidi, direction, links, limit, used)
        if reviewed_fingerprint != plan["input_fingerprint"]:
            raise StoreError("STALE_PREVIEW")
        ids = self._selection(plan, selection)
        approval = uuid.uuid4().hex
        with self.store.tx() as c:
            self._assert_binding(c)
            if self.store._paused(c, tenant):
                raise StoreError("PAUSED")
            c.execute("INSERT INTO pilot_approvals VALUES (?,?,?,?,?,?,?,'APPROVED',NULL)",
                      (tenant, approval, principal.operator_id, plan["input_fingerprint"], direction,
                       canonical(ids), self.store.clock() + ttl_seconds))
            self.store._audit(c, tenant, None, "PILOT_APPROVED")
        return approval

    def submit(self, principal, tenant, approval, catalog, myclio, dikidi, *,
               direction, links=(), limit=10, used=0):
        """Atomically reserve quota and enqueue; no adapter calls or actual writes."""
        Operations._authorize(principal, tenant, write=True)
        safe_id(approval)
        with self.store.tx() as c:
            self._assert_binding(c)
            row = c.execute("SELECT * FROM pilot_approvals WHERE tenant=? AND approval_id=?",
                            (tenant, approval)).fetchone()
            if not row or row["operator"] != principal.operator_id:
                raise StoreError("APPROVAL_NOT_FOUND")
            if row["direction"] != direction:
                raise StoreError("APPROVAL_DIRECTION")
            plan = self._plan(tenant, catalog, myclio, dikidi, direction, links, limit, used)
            if plan["input_fingerprint"] != row["fingerprint"]:
                raise StoreError("STALE_PREVIEW")
            if row["status"] == "CONSUMED":
                return json.loads(row["receipt"])
            if row["status"] != "APPROVED" or self.store.clock() >= row["expires"]:
                raise StoreError("APPROVAL_EXPIRED")
            if self.store._paused(c, tenant):
                raise StoreError("PAUSED")
            # Scope one clean synthetic queue per reviewed batch: no existing
            # pending or uncertain work can compete with the operator's preview.
            if c.execute("""SELECT 1 FROM jobs WHERE tenant=? AND
                (state IN ('READY','RETRY_SCHEDULED','PROCESSING','VERIFYING','UNKNOWN')
                 OR (send_intent=1 AND state IN ('CONFLICT','NEEDS_REVIEW')))""", (tenant,)).fetchone():
                raise StoreError("PILOT_QUEUE_BUSY")
            ids = self._selection(plan, json.loads(row["selection"]))
            source = myclio if direction == "myclio" else dikidi
            events = {e["source_entity_id"]: e for e in source["records"]}
            day = datetime.fromtimestamp(self.store.clock(), MOSCOW).date().isoformat()
            reserved = c.execute("SELECT used FROM pilot_reservations WHERE tenant=? AND day=?",
                                 (tenant, day)).fetchone()
            if (reserved[0] if reserved else 0) + len(ids) > 10:
                raise StoreError("PILOT_DAILY_LIMIT")
            jobs = []
            for ident in ids:
                event = events[ident]
                # Existing history may be linked, cancelled or uncertain; no
                # admission of the same entity as a second create.
                if c.execute("SELECT 1 FROM jobs WHERE tenant=? AND origin=? AND entity=?",
                             (tenant, direction, ident)).fetchone():
                    raise StoreError("PILOT_ENTITY_ALREADY_SEEN")
                field = "myclio_id" if direction == "myclio" else "dikidi_id"
                if c.execute(f"SELECT 1 FROM links WHERE tenant=? AND {field}=?",
                             (tenant, ident)).fetchone():
                    raise StoreError("PILOT_ENTITY_ALREADY_LINKED")
                normalized = self.reference_catalog.normalize(event) if self.reference_catalog else event
                jobs.append(self.store._enqueue_validated(c, normalized))
            c.execute("""INSERT INTO pilot_reservations VALUES (?,?,?)
                         ON CONFLICT(tenant,day) DO UPDATE SET used=used+excluded.used""",
                      (tenant, day, len(ids)))
            receipt = {"mode": "MOCK", "approval_id": approval, "jobs": jobs,
                       "reserved": len(ids), "external_writes": 0}
            c.execute("UPDATE pilot_approvals SET status='CONSUMED',receipt=? WHERE tenant=? AND approval_id=?",
                      (canonical(receipt), tenant, approval))
            self.store._audit(c, tenant, None, "PILOT_ADMITTED")
            return receipt
