"""One operator-facing synthetic contour. No real network, auth or LIVE mode.

Creates require a reviewed, expiring, durable approval. Existing confirmed links
can be observed in both directions; missing rows do not imply cancellations.
Only a trusted local operator may use this facade. Native fixture data lives
in memory, while jobs, approvals, links and quota live in SQLite.
"""
from contextlib import contextmanager
from datetime import datetime
import json

from core.mapped_sync import MappedMockBridge
from core.operations import Operations
from core.pilot_gate import PilotGate
from core.preflight import preview
from core.store import MOSCOW, StoreError, aware, digest, safe_id, validate


class UnifiedMock:
    def __init__(self, store, myclio, dikidi, catalog):
        self.bridge = MappedMockBridge(store, myclio, dikidi, catalog)
        self.store, self.catalog, self.tenant = store, catalog, catalog.tenant
        self.native = (myclio, dikidi)
        self.operations = Operations(store)
        self.gate = PilotGate(store, reference_catalog=catalog)

    @contextmanager
    def _fixtures(self):
        # Both fixtures share a fixed lock order. Reentrant for adapter writes.
        with self.native[0]._lock, self.native[1]._lock:
            yield

    def _authorize(self, principal, write=False):
        self.operations._authorize(principal, self.tenant, write=write)
        if self.catalog._catalog.fingerprint() != self.catalog.fingerprint:
            raise StoreError("CATALOG_REVISION_CHANGED")

    def _observe(self, adapter):
        rows = sorted(adapter.observe(self.tenant), key=lambda r:r["source_entity_id"])
        ids, events = set(), set()
        for row in rows:
            validate(row)
            if (row["origin"] != adapter.origin or row["tenant_id"] != self.tenant or
                row["source_entity_id"] in ids or row["event_id"] in events):
                raise StoreError("AMBIGUOUS_SNAPSHOT")
            ids.add(row["source_entity_id"]); events.add(row["event_id"])
        return rows

    def _snapshot(self, adapter, begin, end):
        start, stop = aware(begin), aware(end)
        if not 0 < (stop-start).total_seconds() <= 86400:
            raise StoreError("PILOT_RANGE")
        # Include every overlapping record. A boundary-crossing booking is
        # rejected by preflight rather than silently omitted from coverage.
        rows = [e for e in self._observe(adapter) if e["entity_type"] == "lead" or
                (aware(e["record"]["start_at"]) < stop and start < aware(e["record"]["end_at"]))]
        watermark = digest(rows)
        return dict(schema_version="1.0", tenant_id=self.tenant, adapter=adapter.origin,
                    scan_id="scan-"+watermark, range_start=start.isoformat(), range_end=stop.isoformat(),
                    complete=True, next_cursor=None, high_watermark=watermark, records=rows, errors=[])

    def _inputs(self, begin, end):
        m,d = [self._snapshot(a,begin,end) for a in self.native]
        with self.store.tx() as c:
            links = [(r["myclio_id"],r["dikidi_id"]) for r in c.execute(
                "SELECT myclio_id,dikidi_id FROM links WHERE tenant=? ORDER BY myclio_id",(self.tenant,))]
            day = datetime.fromtimestamp(self.store.clock(), MOSCOW).date().isoformat()
            row = c.execute("SELECT used FROM pilot_reservations WHERE tenant=? AND day=?",(self.tenant,day)).fetchone()
            used = row[0] if row else 0
        return m,d,links,used

    def plan(self, principal, begin, end, *, direction, limit=10):
        self._authorize(principal)
        with self._fixtures():
            m,d,links,used=self._inputs(begin,end)
            return preview(self.tenant,self.catalog._catalog,m,d,direction=direction,links=links,limit=limit,used=used)

    def approve(self, principal, begin, end, *, direction, reviewed_fingerprint, selection, limit=10, ttl_seconds=120):
        self._authorize(principal, True)
        with self._fixtures():
            m,d,links,used=self._inputs(begin,end)
            return self.gate.approve(principal,self.tenant,self.catalog._catalog,m,d,direction=direction,
                reviewed_fingerprint=reviewed_fingerprint,selection=selection,links=links,limit=limit,
                used=used,ttl_seconds=ttl_seconds)

    def submit(self, principal, approval, begin, end, *, direction, limit=10):
        self._authorize(principal, True)
        safe_id(approval)
        with self._fixtures():
            # A committed receipt is a lookup, not a second admission. Preserve
            # idempotency even if the quota, links or fixture subsequently changed.
            with self.store.tx() as c:
                row=c.execute("SELECT * FROM pilot_approvals WHERE tenant=? AND approval_id=?",
                              (self.tenant,approval)).fetchone()
                if not row or row["operator"] != principal.operator_id:
                    raise StoreError("APPROVAL_NOT_FOUND")
                if row["direction"] != direction:
                    raise StoreError("APPROVAL_DIRECTION")
                if row["status"] == "CONSUMED":
                    return json.loads(row["receipt"])
            m,d,links,used=self._inputs(begin,end)
            return self.gate.submit(principal,self.tenant,approval,self.catalog._catalog,m,d,
                direction=direction,links=links,limit=limit,used=used)

    def observe_linked(self, principal):
        """Atomically ingest only already-linked records, never unapproved creates."""
        self._authorize(principal, True)
        with self._fixtures():
            try:
                left,right = [{e["source_entity_id"]:e for e in self._observe(a)} for a in self.native]
                jobs,missing = [],0
                with self.store.tx() as c:
                    if self.store._paused(c,self.tenant):
                        raise StoreError("PAUSED")
                    links=c.execute("SELECT * FROM links WHERE tenant=? ORDER BY myclio_id",(self.tenant,)).fetchall()
                    if len(links)>1000:
                        raise StoreError("INVALID_BATCH")
                    for link in links:
                        a,b=left.get(link["myclio_id"]),right.get(link["dikidi_id"])
                        if a is None or b is None:
                            missing+=1
                            continue
                        if a["entity_type"]!="booking" or b["entity_type"]!="booking":
                            raise StoreError("LINK_SCOPE")
                        for event in (a,b):
                            normalized=self.catalog.normalize(event)
                            jobs.append(self.store._enqueue_validated(c,normalized))
                    if missing:
                        self.store._audit(c,self.tenant,None,"LINK_MISSING_REVIEW")
                return {"jobs":jobs,"missing_links":missing,"external_writes":0}
            except StoreError:
                self.store.pause(self.tenant)
                raise

    def run_one(self, principal):
        self._authorize(principal, True)
        with self._fixtures():
            return self.bridge.run_one(self.tenant)

    def reconcile(self, principal, job):
        self._authorize(principal, True)
        with self._fixtures():
            return self.bridge.verify_unknown(self.tenant,job)

    def status(self, principal):
        self._authorize(principal)
        return self.operations.snapshot(principal,self.tenant)
