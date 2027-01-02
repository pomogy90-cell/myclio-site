import copy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.preflight import Catalog, CatalogPair, preview
from core.store import StoreError
from test_durable_store import event, TENANT

def snap(origin, records, **kw):
    d=dict(schema_version="1.0",tenant_id=TENANT,adapter=origin,scan_id="scan-"+origin,
           range_start="2026-12-30T00:00:00+03:00",range_end="2026-12-31T00:00:00+03:00",
           complete=True,next_cursor=None,high_watermark="watermark",records=records,errors=[])
    d.update(kw); return d

def rec(n=1,origin="myclio",staff=1,start="10:00",end="10:30"):
    e=event(n,origin)
    prefix="d-" if origin=="dikidi" else ""
    e["record"].update(client_ref=prefix+"mock-1",staff_id=prefix+f"staff-{staff}",
                       service_ids=[prefix+"svc-1"],start_at=f"2026-12-30T{start}:00+03:00",end_at=f"2026-12-30T{end}:00+03:00")
    return e

class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.catalog=Catalog(TENANT,"catalog-1",[
            CatalogPair("client","mock-1","d-mock-1"),
            CatalogPair("service","svc-1","d-svc-1"),
            CatalogPair("staff","staff-1","d-staff-1"),
            CatalogPair("staff","staff-2","d-staff-2"),
            CatalogPair("resource","res-1","d-res-1")])
    def plan(self,m,d,**kw):
        return preview(TENANT,self.catalog,snap("myclio",m),snap("dikidi",d),direction=kw.pop("direction","myclio"),**kw)
    def reason(self,m,d,**kw):
        return self.plan(m,d,**kw)["decisions"][0]["reason"]
    def test_explicit_different_ids_and_both_directions(self):
        for direction,m,d in [("myclio",[rec()],[]),("dikidi",[],[rec(origin="dikidi")])]:
            result=self.plan(m,d,direction=direction)
            self.assertEqual(result["counts"],{"PROPOSE_CREATE":1})
            self.assertFalse(result["allowed_to_execute"])
            self.assertEqual(result["writes"],0)
    def test_no_change_link_normalized(self):
        self.assertEqual(self.plan([rec()],[rec(origin="dikidi")],links=[("myclio-1","dikidi-1")])["counts"],{"NO_CHANGE":1})
    def test_unlinked_duplicate_requires_review(self):
        self.assertEqual(self.reason([rec()],[rec(origin="dikidi")]),"POSSIBLE_DUPLICATE")
    def test_unknown_reference(self):
        a=rec(); a["record"]["service_ids"]=["unknown"]
        self.assertEqual(self.reason([a],[]),"UNKNOWN_REFERENCE")
    def test_unknown_target_catalog_blocks_create(self):
        b=rec(origin="dikidi"); b["record"]["staff_id"]="invalid"
        self.assertEqual(self.reason([rec()],[b]),"TARGET_CATALOG_INCOMPLETE")
    def test_link_change_and_missing_not_cancel(self):
        b=rec(origin="dikidi",staff=2)
        self.assertEqual(self.reason([rec()],[b],links=[("myclio-1","dikidi-1")]),"LINKED_CHANGE_REQUIRES_REVIEW")
        self.assertEqual(self.reason([rec()],[],links=[("myclio-1","dikidi-1")]),"LINK_TARGET_MISSING")
        self.assertEqual(self.plan([],[],links=[("myclio-1","dikidi-1")])["missing_source_links"],1)
    def test_no_cancel_or_closed_creation(self):
        for state in ("cancelled","closed","no_show"):
            a=rec(); a["record"]["state"]=state
            if state=="cancelled": a["operation"]="cancel"
            self.assertEqual(self.reason([a],[]),"NOT_ELIGIBLE_FOR_CREATE")
    def test_limit_and_batch_collision(self):
        a,b,c=rec(1),rec(2),rec(3,start="11:00",end="11:30")
        r=self.plan([a,b,c],[],used=9)
        self.assertEqual([x["reason"] for x in r["decisions"]],["SOURCE_BATCH_COLLISION","SOURCE_BATCH_COLLISION","MANUAL_REVIEW_REQUIRED"])
    def test_strict_limit(self):
        a,b=rec(1),rec(2,start="11:00",end="11:30")
        r=self.plan([a,b],[],used=9)
        self.assertEqual([x["reason"] for x in r["decisions"]],["MANUAL_REVIEW_REQUIRED","PILOT_LIMIT"])
    def test_adjacent_slots_not_collision(self):
        a=rec(); b=rec(origin="dikidi",start="10:30",end="11:00")
        self.assertEqual(self.reason([a],[b]),"MANUAL_REVIEW_REQUIRED")
    def test_resource_collision(self):
        a=rec(); b=rec(origin="dikidi",staff=2)
        a["record"]["resource_id"]="res-1"; b["record"]["resource_id"]="d-res-1"
        b["record"]["client_ref"]="d-mock-2"
        self.catalog=Catalog(TENANT,"v",[
            CatalogPair("client","mock-1","d-mock-1"),CatalogPair("client","mock-2","d-mock-2"),
            CatalogPair("service","svc-1","d-svc-1"),CatalogPair("staff","staff-1","d-staff-1"),
            CatalogPair("staff","staff-2","d-staff-2"),CatalogPair("resource","res-1","d-res-1")])
        self.assertEqual(self.reason([a],[b]),"SLOT_COLLISION")
    def test_catalog_content_bound_to_preview(self):
        a=self.plan([],[])
        self.catalog=Catalog(TENANT,"catalog-1",[])
        self.assertNotEqual(a["input_fingerprint"],self.plan([],[])["input_fingerprint"])
    def test_incomplete_coverage_and_wrong_range(self):
        with self.assertRaisesRegex(StoreError,"INCOMPLETE_COVERAGE"):
            preview(TENANT,self.catalog,snap("myclio",[rec()]),snap("dikidi",[],complete=False),direction="myclio")
        with self.assertRaisesRegex(StoreError,"RANGE_MISMATCH"):
            preview(TENANT,self.catalog,snap("myclio",[]),snap("dikidi",[],range_end="2026-12-30T23:00:00+03:00"),direction="myclio")
    def test_tenant_and_duplicate_catalog_scope(self):
        with self.assertRaisesRegex(StoreError,"AMBIGUOUS_CATALOG"):
            Catalog(TENANT,"v",[CatalogPair("staff","x","y"),CatalogPair("staff","z","y")])
        with self.assertRaisesRegex(StoreError,"MOCK_ONLY_TENANT"):
            Catalog("live","v",[])
        a=rec(); a["tenant_id"]="synthetic-other"
        with self.assertRaisesRegex(StoreError,"SNAPSHOT_SCOPE"):
            self.plan([a],[])
    def test_duplicate_snapshot_and_links_block(self):
        with self.assertRaisesRegex(StoreError,"AMBIGUOUS_SNAPSHOT"):
            self.plan([rec(),rec()],[])
        with self.assertRaisesRegex(StoreError,"AMBIGUOUS_LINK"):
            self.plan([],[],links=[("a","c"),("b","c")])
    def test_fingerprint_changes_and_input_immutable(self):
        a=rec(); old=copy.deepcopy(a)
        one=self.plan([a],[]); a2=copy.deepcopy(a); a2["source_revision"]="r-2"
        two=self.plan([a2],[])
        self.assertNotEqual(one["input_fingerprint"],two["input_fingerprint"])
        self.assertEqual(a,old)
