"""Synthetic-only zero-write pilot preview. No transport, credentials or executor."""
from collections import Counter
from dataclasses import dataclass
from jsonschema import Draft202012Validator
from core.store import SCHEMA, StoreError, aware, canonical_booking, digest, safe_id, tenant_id, validate

SNAPSHOT = Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": "#/$defs/snapshot"})
KINDS = ("client", "service", "staff", "resource")
ORIGINS = ("myclio", "dikidi")


@dataclass(frozen=True)
class CatalogPair:
    kind: str
    myclio_id: str
    dikidi_id: str


class Catalog:
    """Explicit, one-to-one pairs supplied by a trusted synthetic fixture operator."""
    def __init__(self, tenant, revision, pairs):
        self.tenant = tenant_id(tenant)
        self.revision = safe_id(revision)
        self._map = {o: {} for o in ORIGINS}
        for p in pairs:
            if type(p) is not CatalogPair or p.kind not in KINDS:
                raise StoreError("INVALID_CATALOG")
            a,b = safe_id(p.myclio_id),safe_id(p.dikidi_id)
            if (p.kind,a) in self._map["myclio"] or (p.kind,b) in self._map["dikidi"]:
                raise StoreError("AMBIGUOUS_CATALOG")
            self._map["myclio"][p.kind,a] = a
            self._map["dikidi"][p.kind,b] = a

    def fingerprint(self):
        return digest([self.tenant,self.revision,sorted((o,k,v,x) for o,m in self._map.items() for (k,v),x in m.items())])

    def normalize(self, event):
        validate(event)
        if event["tenant_id"] != self.tenant:
            raise StoreError("CATALOG_SCOPE")
        r = canonical_booking(event["record"])
        if not r["client_ref"] or not r["staff_id"] or not r["service_ids"]:
            raise StoreError("INCOMPLETE_DETAILS")
        def key(kind,value):
            if value is None:
                return None
            try:
                return self._map[event["origin"]][kind,value]
            except KeyError:
                raise StoreError("UNKNOWN_REFERENCE") from None
        r["client_ref"] = key("client",r["client_ref"])
        r["staff_id"] = key("staff",r["staff_id"])
        r["resource_id"] = key("resource",r["resource_id"])
        r["service_ids"] = sorted(key("service",s) for s in r["service_ids"])
        return r


def _snapshot(s, tenant, origin):
    if not SNAPSHOT.is_valid(s):
        raise StoreError("INVALID_SNAPSHOT")
    if s["tenant_id"] != tenant or s["adapter"] != origin:
        raise StoreError("SNAPSHOT_SCOPE")
    if not s["complete"] or s["next_cursor"] is not None or s["errors"] or not s["high_watermark"]:
        raise StoreError("INCOMPLETE_COVERAGE")
    start,end=aware(s["range_start"]),aware(s["range_end"])
    if not 0 < (end-start).total_seconds() <= 86400:
        raise StoreError("PILOT_RANGE")
    rows={}
    seen_events=set()
    for e in s["records"]:
        validate(e)
        if e["tenant_id"] != tenant or e["origin"] != origin:
            raise StoreError("SNAPSHOT_SCOPE")
        eid=e["source_entity_id"]
        # Leads do not have a calendar slot; retain them for review, never dispatch.
        if eid in rows or e["event_id"] in seen_events:
            raise StoreError("AMBIGUOUS_SNAPSHOT")
        seen_events.add(e["event_id"])
        if e["entity_type"] == "booking":
            a,b=aware(e["record"]["start_at"]),aware(e["record"]["end_at"])
            if not start <= a < b <= end:
                raise StoreError("INCOMPLETE_COVERAGE")
        rows[eid]=e
    return (start,end),rows


def _overlap(a,b):
    return aware(a["start_at"]) < aware(b["end_at"]) and aware(b["start_at"]) < aware(a["end_at"])


def preview(tenant, catalog, myclio_snapshot, dikidi_snapshot, *, direction, links=(), limit=10, used=0):
    """Plan a single direction, create-only. Never reserves quota or writes records.

    Links are explicit (myclio_id,dikidi_id) pairs, not guessed by name/time.
    All existing linked changes and cancellations require review. Preview is
    tied to input snapshot fingerprints, not an authorization to commit.
    """
    tenant_id(tenant)
    if type(catalog) is not Catalog or catalog.tenant != tenant:
        raise StoreError("CATALOG_SCOPE")
    if direction not in ORIGINS or type(limit) is not int or type(used) is not int or not 1<=limit<=10 or not 0<=used<=10:
        raise StoreError("PILOT_POLICY")
    start,m=_snapshot(myclio_snapshot,tenant,"myclio")
    end,d=_snapshot(dikidi_snapshot,tenant,"dikidi")
    if start!=end:
        raise StoreError("RANGE_MISMATCH")
    mappings={}
    inverse=set()
    for pair in links:
        if not isinstance(pair,(tuple,list)) or len(pair)!=2:
            raise StoreError("INVALID_LINK")
        a,b=map(safe_id,pair)
        src,dst=(a,b) if direction=="myclio" else (b,a)
        if src in mappings or dst in inverse:
            raise StoreError("AMBIGUOUS_LINK")
        mappings[src]=dst
        inverse.add(dst)
    src,dst=(m,d) if direction=="myclio" else (d,m)
    target_norm={}
    target_invalid=False
    for ident,e in dst.items():
        if e["entity_type"]!="booking" or e["record"]["state"]=="cancelled":
            continue
        try:
            target_norm[ident]=catalog.normalize(e)
        except StoreError:
            target_invalid=True
    source_norm={}
    source_invalid=False
    for ident,e in src.items():
        if e["entity_type"]!="booking" or e["record"]["state"]=="cancelled":
            continue
        try:
            source_norm[ident]=catalog.normalize(e)
        except StoreError:
            source_invalid=True
    proposed=[]
    decisions=[]
    remaining=min(limit,10-used)
    for ident,e in sorted(src.items()):
        status="REVIEW"
        reason="UNCLASSIFIED"
        if e["entity_type"]!="booking":
            reason="LEAD_WAITING_DETAILS"
        elif ident in mappings:
            t=dst.get(mappings[ident])
            if not t:
                reason="LINK_TARGET_MISSING"
            else:
                try:
                    if catalog.normalize(e)==catalog.normalize(t):
                        status,reason="NO_CHANGE","EXPLICIT_LINK_MATCH"
                    else:
                        reason="LINKED_CHANGE_REQUIRES_REVIEW"
                except StoreError as exc:
                    reason=str(exc)
        elif e["operation"]!="upsert" or e["record"]["state"]!="planned":
            reason="NOT_ELIGIBLE_FOR_CREATE"
        else:
            try:
                r=catalog.normalize(e)
            except StoreError as exc:
                reason=str(exc)
            else:
                if target_invalid:
                    reason="TARGET_CATALOG_INCOMPLETE"
                elif source_invalid:
                    reason="SOURCE_CATALOG_INCOMPLETE"
                elif any(i!=ident and _overlap(r,t) and (r["client_ref"]==t["client_ref"] or
                         r["staff_id"]==t["staff_id"] or
                         (r["resource_id"] is not None and r["resource_id"]==t["resource_id"]))
                         for i,t in source_norm.items()):
                    reason="SOURCE_BATCH_COLLISION"
                elif any(r==t or (_overlap(r,t) and r["client_ref"]==t["client_ref"]) for t in target_norm.values()):
                    reason="POSSIBLE_DUPLICATE"
                elif any(_overlap(r,t) and (r["staff_id"]==t["staff_id"] or
                         (r["resource_id"] is not None and r["resource_id"]==t["resource_id"]))
                         for t in list(target_norm.values())+proposed):
                    reason="SLOT_COLLISION"
                elif any(_overlap(r,t) and r["client_ref"]==t["client_ref"] for t in proposed):
                    reason="POSSIBLE_DUPLICATE"
                elif len(proposed)>=remaining:
                    reason="PILOT_LIMIT"
                else:
                    status,reason="PROPOSE_CREATE","MANUAL_REVIEW_REQUIRED"
                    proposed.append(r)
        decisions.append({"source_id":ident,"source_revision":e["source_revision"],"status":status,"reason":reason})
    # Explicit linked records absent from source are never treated as cancellations.
    missing_links=len(set(mappings)-set(src))
    return {"mode":"DRY_RUN","direction":direction,"tenant":tenant,"catalog_revision":catalog.revision,
            "input_fingerprint":digest([myclio_snapshot,dikidi_snapshot,sorted(mappings.items()),catalog.fingerprint(),direction,limit,used]),
            "counts":dict(Counter(v["status"] for v in decisions)),"decisions":decisions,
            "missing_source_links":missing_links,"writes":0,"allowed_to_execute":False}
