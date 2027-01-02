import copy
from pathlib import Path
import tempfile
import unittest

from core.mapped_sync import GuardedMockAdapter, MappedMockBridge, ReferenceCatalog
from core.preflight import CatalogPair
from core.store import Store, StoreError
from test_durable_store import event, TENANT


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"mapped.db"
        self.store=Store(self.path)
        self.catalog=ReferenceCatalog(TENANT,"v1",[
            CatalogPair(kind,m,d) for kind,m,d in [
                ("client","mock-1","d-client"),("client","mock-2","d-client-2"),
                ("staff","staff-1","d-master"),("staff","staff-2","d-master-2"),
                ("service","svc-1","d-service"),("service","svc-2","d-service-2"),
                ("resource","room-1","d-room"),("resource","room-2","d-room-2")]])
        self.m,self.d=GuardedMockAdapter("myclio"),GuardedMockAdapter("dikidi")
        self.bridge=MappedMockBridge(self.store,self.m,self.d,self.catalog)

    def tearDown(self):
        self.temp.cleanup()

    def send(self,e):
        (self.m if e["origin"]=="myclio" else self.d).seed(e)
        j=self.bridge.enqueue(e)
        self.assertEqual(self.bridge.run_one(TENANT),j)
        return self.store.get(TENANT,j)

    def edit(self,e,revision,**fields):
        e=copy.deepcopy(e)
        e.update(event_id="event-"+revision,source_revision=revision,causation_id=None)
        e["record"].update(fields)
        return e

    def pair(self):
        a=event(); a["record"]["resource_id"]="room-1"
        r=self.send(a)
        self.assertEqual(r["state"],"SYNCED")
        return a,self.d.lookup(TENANT,r["target_id"])

    def test_create_translates_all_refs_echo_and_reverse_edit(self):
        a,b=self.pair()
        self.assertEqual([b["record"][k] for k in ("client_ref","staff_id","service_ids","resource_id")],
                         ["d-client","d-master",["d-service"],"d-room"])
        self.assertEqual(self.send(b)["state"],"NO_CHANGE")
        edit=self.edit(b,"rev-2",staff_id="d-master-2",service_ids=["d-service-2"],resource_id="d-room-2")
        self.assertEqual(self.send(edit)["state"],"SYNCED")
        result=self.m.lookup(TENANT,a["source_entity_id"])["record"]
        self.assertEqual((result["staff_id"],result["service_ids"],result["resource_id"]),
                         ("staff-2",["svc-2"],"room-2"))

    def test_create_reverse(self):
        a=event(origin="dikidi")
        a["record"].update(client_ref="d-client",staff_id="d-master",service_ids=["d-service"])
        r=self.send(a)
        self.assertEqual(r["state"],"SYNCED")
        self.assertEqual(self.m.lookup(TENANT,r["target_id"])["record"]["staff_id"],"staff-1")

    def test_lost_response_restart(self):
        self.d.lose_next_response=True
        r=self.send(event())
        self.assertEqual(r["state"],"UNKNOWN")
        self.bridge=MappedMockBridge(Store(self.path),self.m,self.d,self.catalog)
        self.assertTrue(self.bridge.verify_unknown(TENANT,r["id"]))
        self.assertEqual(self.d.writes,1)

    def test_unknown_mapping_no_queue(self):
        a=event(); a["record"]["staff_id"]="unknown"
        with self.assertRaisesRegex(StoreError,"UNKNOWN_REFERENCE"):
            self.bridge.enqueue(a)
        self.assertIsNone(self.store.claim(TENANT))

    def test_catalog_rebind_rejected(self):
        with self.assertRaisesRegex(StoreError,"CATALOG_REVISION_CHANGED"):
            MappedMockBridge(Store(self.path),self.m,self.d,ReferenceCatalog(TENANT,"v2",[]))

    def test_same_client_or_staff_or_resource_collision_no_create(self):
        for kind in ("client","staff","resource"):
            with self.subTest(kind=kind):
                other=event(9,origin="dikidi")
                other["record"].update(client_ref="d-client-2",staff_id="d-master-2",
                                       resource_id="d-room-2",service_ids=["d-service"])
                field,value={"client":("client_ref","d-client"),"staff":("staff_id","d-master"),
                             "resource":("resource_id","d-room")}[kind]
                other["record"][field]=value
                self.d.seed(other)
                a=event({"client":1,"staff":2,"resource":3}[kind])
                a["record"]["resource_id"]="room-1"
                self.assertEqual(self.send(a)["state"],"NEEDS_REVIEW")
        self.assertEqual(self.d.writes,0)

    def test_adjacent_allowed_explicit_cancel(self):
        a,b=self.pair()
        other=event(9,origin="dikidi")
        other["record"].update(client_ref="d-client-2",staff_id="d-master",service_ids=["d-service"],
                               start_at="2026-12-30T11:00:00+03:00",end_at="2026-12-30T11:30:00+03:00")
        self.d.seed(other)
        x=self.edit(a,"move",start_at="2026-12-30T10:30:00+03:00",end_at="2026-12-30T11:00:00+03:00")
        self.assertEqual(self.send(x)["state"],"SYNCED")
        x=self.edit(x,"cancel",state="cancelled"); x["operation"]="cancel"
        self.assertEqual(self.send(x)["state"],"SYNCED")
        self.assertEqual(self.d.lookup(TENANT,b["source_entity_id"])["record"]["state"],"cancelled")

    def test_move_into_occupied_slot_fails_closed(self):
        a,b=self.pair()
        other=event(9,origin="dikidi")
        other["record"].update(client_ref="d-client-2",staff_id="d-master",service_ids=["d-service"],
                               start_at="2026-12-30T11:00:00+03:00",end_at="2026-12-30T12:00:00+03:00")
        self.d.seed(other)
        x=self.edit(a,"move",start_at="2026-12-30T11:30:00+03:00",end_at="2026-12-30T12:00:00+03:00")
        self.assertEqual(self.send(x)["state"],"UNKNOWN")
        self.assertEqual(self.d.lookup(TENANT,b["source_entity_id"]),b)
        self.assertEqual(self.d.writes,1)

    def test_target_slot_race_fails_closed(self):
        a,b=self.pair()
        other=event(9,origin="dikidi")
        other["record"].update(client_ref="d-client-2",staff_id="d-master",service_ids=["d-service"],
                               start_at="2026-12-30T11:00:00+03:00",end_at="2026-12-30T12:00:00+03:00")
        self.d.before_update=lambda:self.d.seed(other)
        x=self.edit(a,"race",start_at="2026-12-30T11:30:00+03:00",end_at="2026-12-30T12:00:00+03:00")
        self.assertEqual(self.send(x)["state"],"UNKNOWN")
        self.assertEqual(self.d.writes,1)

    def test_source_data_not_mutated(self):
        e=event(); before=copy.deepcopy(e)
        d=self.catalog.for_target(self.catalog.normalize(e),"dikidi")
        self.assertEqual(e,before)
        self.assertEqual(d["record"]["client_ref"],"d-client")

    def test_existing_shared_id_history_is_not_reinterpreted(self):
        other=Store(Path(self.temp.name)/"old.db")
        other.enqueue(event())
        with self.assertRaisesRegex(StoreError,"CATALOG_REQUIRES_EMPTY_DB"):
            MappedMockBridge(other,self.m,self.d,self.catalog)

    def test_target_unknown_reference_pauses_before_write(self):
        other=event(9,origin="dikidi")
        other["record"].update(client_ref="unmapped",staff_id="d-master",service_ids=["d-service"])
        self.d.seed(other)
        a=event(); self.m.seed(a)
        j=self.bridge.enqueue(a)
        with self.assertRaisesRegex(StoreError,"UNKNOWN_REFERENCE"):
            self.bridge.run_one(TENANT)
        self.assertEqual(self.d.writes,0)
        self.assertEqual(self.store.get(TENANT,j)["send_intent"],0)

    def test_conflicting_native_edits_are_not_overwritten(self):
        a,b=self.pair()
        self.d.seed(self.edit(b,"target-change",staff_id="d-master-2"))
        x=self.edit(a,"source-change",service_ids=["svc-2"])
        self.assertEqual(self.send(x)["state"],"CONFLICT")
        self.assertEqual(self.d.writes,1)
