"""Synthetic reference translation and guarded two-way synchronization.

This path is isolated from the existing shared-ID/browser mock and LIVE.
The queue stores canonical reference IDs (MYCLIO namespace) but preserves
actual entity IDs, revisions and causation. Target adapters translate at save.
"""
import copy
from threading import RLock
from types import MappingProxyType

from core.mock_worker import MockAdapter, MockWorker
from core.preflight import Catalog, CatalogPair
from core.store import Store, StoreError, aware, tenant_id, validate


class ReferenceCatalog:
    def __init__(self, tenant, revision, pairs):
        pairs = tuple(pairs)
        self._catalog = Catalog(tenant, revision, pairs)
        self.tenant = self._catalog.tenant
        self.fingerprint = self._catalog.fingerprint()
        self._reverse = MappingProxyType({
            (p.kind, p.myclio_id): p.dikidi_id for p in pairs})

    @staticmethod
    def _replace(event, transform):
        e = copy.deepcopy(event)
        r = e["record"]
        for field, kind in (("client_ref","client"),("staff_id","staff"),("resource_id","resource")):
            if r[field] is not None:
                r[field] = transform(kind, r[field])
        r["service_ids"] = [transform("service",v) for v in r["service_ids"]]
        validate(e)
        return e

    def normalize(self, event):
        validate(event)
        if event["tenant_id"] != self.tenant:
            raise StoreError("CATALOG_SCOPE")
        if event["entity_type"] == "booking":
            self._catalog.normalize(event)  # also requires complete booking refs
        def convert(kind, value):
            try:
                return self._catalog._map[event["origin"]][kind,value]
            except KeyError:
                raise StoreError("UNKNOWN_REFERENCE") from None
        return self._replace(event, convert)

    def for_target(self, normalized, target):
        validate(normalized)
        if normalized["tenant_id"] != self.tenant or target not in ("myclio","dikidi") or target == normalized["origin"]:
            raise StoreError("CATALOG_SCOPE")
        def convert(kind, value):
            try:
                other = self._reverse[kind,value]
            except KeyError:
                raise StoreError("UNKNOWN_REFERENCE") from None
            return other if target == "dikidi" else value
        return self._replace(normalized, convert)


def slot_conflict(source, target):
    """Conservative overlap: same client, specialist, or explicit resource."""
    a,b=source["record"],target["record"]
    if source["entity_type"] != "booking" or target["entity_type"] != "booking":
        return False
    if a["state"] == "cancelled" or b["state"] == "cancelled":
        return False
    if not (aware(a["start_at"]) < aware(b["end_at"]) and aware(b["start_at"]) < aware(a["end_at"])):
        return False
    return any(a[k] is not None and a[k] == b[k] for k in ("client_ref","staff_id","resource_id"))


class GuardedMockAdapter(MockAdapter):
    """Only in-memory test stand; checks native IDs under one adapter lock."""
    def __init__(self, origin):
        super().__init__(origin)
        self._lock = RLock()

    def seed(self,event):
        with self._lock:
            super().seed(event)

    def lookup(self,tenant,entity):
        with self._lock:
            return super().lookup(tenant,entity)

    def observe(self,tenant):
        tenant_id(tenant)
        with self._lock:
            return [copy.deepcopy(e) for (t,_),e in self.records.items() if t == tenant]

    def _guard(self,source,excluded=None):
        validate(source)
        if source["origin"] == self.origin:
            raise StoreError("MOCK_ORIGIN_MISMATCH")
        if any(slot_conflict(source,e) for e in self.observe(source["tenant_id"]) if e["source_entity_id"] != excluded):
            raise StoreError("MOCK_SLOT_COLLISION")

    def create(self,source):
        with self._lock:
            self._guard(source)
            return super().create(source)

    def update(self,source,target_id,expected_revision):
        with self._lock:
            # Inject simulated concurrent mutations before final validation.
            if self.before_update:
                cb,self.before_update=self.before_update,None
                cb()
            self._guard(source,target_id)
            return super().update(source,target_id,expected_revision)

    def correlated(self,tenant,event_id):
        with self._lock:
            return super().correlated(tenant,event_id)


class _CanonicalAdapter:
    def __init__(self, native, catalog):
        self.native,self.catalog,self.origin=native,catalog,native.origin

    def lookup(self,tenant,entity):
        e=self.native.lookup(tenant,entity)
        return self.catalog.normalize(e) if e else None

    def candidates(self,source):
        return [e for e in (self.catalog.normalize(r) for r in self.native.observe(source["tenant_id"]))
                if slot_conflict(source,e)]

    def create(self,source):
        return self.native.create(self.catalog.for_target(source,self.origin))

    def update(self,source,target_id,expected_revision):
        return self.native.update(self.catalog.for_target(source,self.origin),target_id,expected_revision)

    def correlated(self,tenant,event_id):
        return [self.catalog.normalize(e) for e in self.native.correlated(tenant,event_id)]


class MappedMockBridge(MockWorker):
    """Dedicated synthetic DB + frozen catalog; use this facade for ingress."""
    def __init__(self,store,myclio,dikidi,catalog):
        if (type(store) is not Store or type(catalog) is not ReferenceCatalog or
            type(myclio) is not GuardedMockAdapter or type(dikidi) is not GuardedMockAdapter or
            myclio.origin != "myclio" or dikidi.origin != "dikidi"):
            raise StoreError("MOCK_ADAPTERS_ONLY")
        self.store,self.catalog=store,catalog
        self.adapters={"myclio":_CanonicalAdapter(myclio,catalog),"dikidi":_CanonicalAdapter(dikidi,catalog)}
        # Do not silently reinterpret history created with a different namespace.
        with store.tx() as c:
            c.execute("CREATE TABLE IF NOT EXISTS mapped_catalog(guard INTEGER PRIMARY KEY CHECK(guard=1),tenant TEXT NOT NULL,fingerprint TEXT NOT NULL)")
            row=c.execute("SELECT tenant,fingerprint FROM mapped_catalog WHERE guard=1").fetchone()
            expected=(catalog.tenant,catalog.fingerprint)
            if row:
                if tuple(row) != expected:
                    raise StoreError("CATALOG_REVISION_CHANGED")
            else:
                if c.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
                    raise StoreError("CATALOG_REQUIRES_EMPTY_DB")
                c.execute("INSERT INTO mapped_catalog VALUES(1,?,?)",expected)

    def _check(self,tenant):
        if tenant != self.catalog.tenant:
            raise StoreError("CATALOG_SCOPE")
        tenant_id(tenant)

    def enqueue(self,event):
        validate(event)
        self._check(event["tenant_id"])
        return self.store.enqueue(self.catalog.normalize(event))

    def run_one(self,tenant):
        self._check(tenant)
        try:
            return super().run_one(tenant)
        except StoreError:
            self.store.pause(tenant)
            raise

    def verify_unknown(self,tenant,job):
        self._check(tenant)
        return super().verify_unknown(tenant,job)
