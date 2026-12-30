"""Pure in-memory mock adapters and an explicitly non-LIVE worker.

Synthetic reference IDs are shared across adapters solely for this fixture.
No external URL, network, browser profile, credential or real record is accepted.
"""
import copy
import json
import uuid
from core.store import StoreError, canonical_booking, digest, validate, tenant_id


class LostResponse(Exception):
    pass


class MockAdapter:
    def __init__(self, origin):
        if origin not in ("myclio","dikidi"):
            raise StoreError("MOCK_UNKNOWN_ADAPTER")
        self.origin=origin
        self.records={}
        self.writes=0
        self.lose_next_response=False
        self.before_update=None

    def seed(self,event):
        validate(event)
        if event["origin"] != self.origin:
            raise StoreError("MOCK_ORIGIN_MISMATCH")
        self.records[(event["tenant_id"],event["source_entity_id"])]=copy.deepcopy(event)

    def lookup(self,tenant,entity):
        tenant_id(tenant)
        r=self.records.get((tenant,entity))
        return copy.deepcopy(r) if r else None

    def candidates(self,source):
        a=canonical_booking(source["record"])
        return [copy.deepcopy(r) for (tenant,_),r in self.records.items()
                if tenant==source["tenant_id"] and r["entity_type"]=="booking"
                and canonical_booking(r["record"])==a]

    def _write(self,source,target_id):
        e=copy.deepcopy(source)
        e.update(origin=self.origin,event_id="mock-event-"+uuid.uuid4().hex,
                 source_entity_id=target_id,source_revision="mock-rev-"+uuid.uuid4().hex,
                 causation_id=source["event_id"])
        e["record"]["booking_id"]=target_id
        self.seed(e)
        self.writes+=1
        if self.lose_next_response:
            self.lose_next_response=False
            raise LostResponse
        return target_id

    def create(self,source):
        if source["operation"]=="cancel":
            raise StoreError("MOCK_CREATE_CANCEL")
        return self._write(source,"mock-"+self.origin+"-"+uuid.uuid4().hex)

    def update(self,source,target_id,expected_revision):
        if self.before_update:
            cb,self.before_update=self.before_update,None
            cb()
        current=self.lookup(source["tenant_id"],target_id)
        if not current or current["source_revision"]!=expected_revision:
            raise StoreError("MOCK_STALE_TARGET")
        return self._write(source,target_id)

    def correlated(self,tenant,event_id):
        tenant_id(tenant)
        return [copy.deepcopy(r) for (t,_),r in self.records.items() if t==tenant and r["causation_id"]==event_id]


class MockWorker:
    def __init__(self,store,myclio,dikidi):
        if type(myclio) is not MockAdapter or type(dikidi) is not MockAdapter or myclio.origin!="myclio" or dikidi.origin!="dikidi":
            raise StoreError("MOCK_ADAPTERS_ONLY")
        self.store, self.adapters=store,{"myclio":myclio,"dikidi":dikidi}

    def run_one(self,tenant):
        job=self.store.claim(tenant)
        if not job:
            return None
        j,token=job["id"],job["lease_token"]
        source=json.loads(job["payload"])
        sa=self.adapters[source["origin"]]
        ta=self.adapters["dikidi" if source["origin"]=="myclio" else "myclio"]
        current=sa.lookup(tenant,source["source_entity_id"])
        if not current:
            self.store.finish_without_send(tenant,j,token,"NEEDS_REVIEW")
            return j
        if current["source_revision"]!=source["source_revision"]:
            self.store.finish_without_send(tenant,j,token,"SUPERSEDED")
            return j
        if canonical_booking(current["record"])!=canonical_booking(source["record"]):
            self.store.finish_without_send(tenant,j,token,"CONFLICT")
            return j
        link=self.store.mapping_for(tenant,j)
        target_id=None
        if link:
            target_id=link["dikidi_id" if source["origin"]=="myclio" else "myclio_id"]
            observed=ta.lookup(tenant,target_id)
            if not observed:
                self.store.finish_without_send(tenant,j,token,"NEEDS_REVIEW")
                return j
            a,b=digest(canonical_booking(source["record"])),digest(canonical_booking(observed["record"]))
            if a==b:
                self.store.finish_without_send(tenant,j,token,"NO_CHANGE")
                return j
            # Any target change since confirmed base prohibits a blind overwrite.
            if b!=link["canonical_hash"]:
                self.store.finish_without_send(tenant,j,token,"CONFLICT")
                return j
        elif source["operation"]=="cancel" or ta.candidates(source):
            self.store.finish_without_send(tenant,j,token,"NEEDS_REVIEW")
            return j
        if not self.store.prepare_send(tenant,j,token,create=not link,target_id=target_id):
            return j
        try:
            if link:
                target_id=ta.update(source,target_id,observed["source_revision"])
            else:
                target_id=ta.create(source)
            readback=ta.lookup(tenant,target_id)
            if readback:
                self.store.confirm_readback(tenant,j,token=token,target_event=readback)
            else:
                self.store.mark_unknown(tenant,j,token)
        except (LostResponse,StoreError):
            # A post-intent failure is never automatically retried, including stale target.
            # Any failure in the persistence transition itself propagates for recovery on expiry.
            if self.store.get(tenant,j)["state"]=="VERIFYING":
                self.store.mark_unknown(tenant,j,token)
        return j

    def verify_unknown(self,tenant,job):
        r=self.store.get(tenant,job)
        if r["state"]!="UNKNOWN":
            raise StoreError("NOT_UNKNOWN")
        source=json.loads(r["payload"])
        ta=self.adapters["dikidi" if r["origin"]=="myclio" else "myclio"]
        candidates=ta.correlated(tenant,source["event_id"])
        if len(candidates)!=1:
            return False
        return self.store.confirm_readback(tenant,job,target_event=candidates[0])
