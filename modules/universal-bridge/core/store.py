"""Experimental, synthetic-only SQLite persistence. No network or LIVE adapter."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import hashlib
import json
import re
import sqlite3
import time
import uuid

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts/draft.schema.json").read_text())
EVENT_VALIDATOR = Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": "#/$defs/event"})
MOSCOW = ZoneInfo("Europe/Moscow")
SAFE = re.compile(r"[A-Za-z0-9._:-]{1,160}\Z")


class StoreError(Exception):
    """Safe, fixed error code only."""


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def safe_id(value):
    if not isinstance(value, str) or not SAFE.fullmatch(value):
        raise StoreError("INVALID_IDENTIFIER")
    return value


def tenant_id(value):
    if not safe_id(value).startswith("synthetic-"):
        raise StoreError("MOCK_ONLY_TENANT")
    return value


def aware(value):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError, AttributeError):
        raise StoreError("INVALID_TIME") from None


def canonical_booking(record):
    # This draft compares shared synthetic reference IDs; real reference translation is not implemented.
    fields = ("client_ref", "service_ids", "staff_id", "resource_id", "state")
    data = {field: record[field] for field in fields}
    data["service_ids"] = sorted(data["service_ids"])
    for key in ("start_at", "end_at"):
        data[key] = aware(record[key]).isoformat() if record[key] is not None else None
    return data


def validate(event):
    if not EVENT_VALIDATOR.is_valid(event):
        raise StoreError("INVALID_EVENT")
    tenant_id(event["tenant_id"])
    for key in ("event_id","source_entity_id","source_revision","correlation_id"):
        safe_id(event[key])
    if event["causation_id"] is not None:
        safe_id(event["causation_id"])
    aware(event["observed_at"])
    record = event["record"]
    if any(record.get(k) is not None for k in ("client_name","client_phone")):
        raise StoreError("MOCK_PII_FORBIDDEN")
    for key in ("booking_id","lead_id","client_ref","staff_id","resource_id"):
        if record[key] is not None:
            safe_id(record[key])
    for key in record["service_ids"]:
        safe_id(key)
    identity = record["booking_id" if event["entity_type"] == "booking" else "lead_id"]
    if identity != event["source_entity_id"]:
        raise StoreError("SOURCE_ID_MISMATCH")
    start, end = record["start_at"], record["end_at"]
    if (start is None) != (end is None) or (start is not None and aware(start) >= aware(end)):
        raise StoreError("INVALID_INTERVAL")
    if len(canonical(event).encode()) > 32768:
        raise StoreError("EVENT_TOO_LARGE")


class Store:
    """One local DB, one concurrent active job per tenant (conservative MOCK design)."""
    def __init__(self, path, *, clock=time.time, max_attempts=3):
        if not isinstance(max_attempts, int) or not 1 <= max_attempts <= 5:
            raise StoreError("INVALID_ATTEMPT_LIMIT")
        self.path, self.clock, self.max_attempts = str(path), clock, max_attempts
        with self.tx() as c:
            version = c.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                script = (ROOT / "storage/migrations/001_mock_queue.sql").read_text()
                for stmt in script.split(";"):
                    if stmt.strip():
                        c.execute(stmt)
                c.execute("PRAGMA user_version=1")
            elif version != 1:
                raise StoreError("UNSUPPORTED_SCHEMA_VERSION")

    @contextmanager
    def tx(self):
        c = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=FULL")
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def _audit(self, c, tenant, job, transition):
        c.execute("INSERT INTO audit(tenant,job_id,transition,at) VALUES (?,?,?,?)",
                  (tenant,job,transition,self.clock()))

    def _job(self, c, tenant, job):
        r = c.execute("SELECT * FROM jobs WHERE tenant=? AND id=?",(tenant,job)).fetchone()
        if r is None:
            raise StoreError("JOB_NOT_FOUND")
        return r

    def _transition(self, c, row, state, *, error=None, available=None):
        c.execute("UPDATE jobs SET state=?,safe_error=?,available=?,lease_token=NULL,lease_until=NULL WHERE id=?",
                  (state,error,self.clock() if available is None else available,row["id"]))
        self._audit(c,row["tenant"],row["id"],state)

    def enqueue(self, event):
        validate(event)
        with self.tx() as c:
            return self._enqueue_validated(c, event)

    def enqueue_batch(self, tenant, events):
        """Atomically ingest one complete synthetic observation; no partial queue."""
        tenant_id(tenant)
        if not isinstance(events, (list, tuple)) or len(events) > 2000:
            raise StoreError("INVALID_BATCH")
        for event in events:
            validate(event)
            if event["tenant_id"] != tenant:
                raise StoreError("BATCH_SCOPE")
        with self.tx() as c:
            return [self._enqueue_validated(c, event) for event in events]

    def _enqueue_validated(self, c, event):
        tenant, origin = event["tenant_id"], event["origin"]
        # Event metadata can differ across observations. Idempotency uses immutable content/version.
        identity = [tenant,origin,event["entity_type"],event["source_entity_id"],
                    event["source_revision"],event["operation"]]
        idem, content_hash = digest(identity), digest([identity,event["record"]])
        event_hash = digest(event)
        replay = c.execute("SELECT * FROM deliveries WHERE tenant=? AND origin=? AND event_id=?",
                           (tenant,origin,event["event_id"])).fetchone()
        if replay:
            if replay["event_hash"] != event_hash:
                raise StoreError("EVENT_ID_REUSE")
            return replay["job_id"]
        row = c.execute("SELECT * FROM jobs WHERE tenant=? AND idem=?",(tenant,idem)).fetchone()
        if row:
            if row["payload_hash"] != content_hash:
                raise StoreError("REVISION_REUSE")
            job = row["id"]
        else:
            state = "WAITING_DETAILS" if event["entity_type"] == "lead" else "READY"
            job = c.execute("INSERT INTO jobs(tenant,origin,entity,revision,operation,idem,payload,payload_hash,state,available) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (tenant,origin,event["source_entity_id"],event["source_revision"],event["operation"],
                     idem,canonical(event),content_hash,state,self.clock())).lastrowid
            self._audit(c,tenant,job,state)
        c.execute("INSERT INTO deliveries VALUES (?,?,?,?,?)",
                  (tenant,origin,event["event_id"],event_hash,job))
        return job

    def _recover(self, c, tenant):
        now = self.clock()
        for row in c.execute("SELECT * FROM jobs WHERE tenant=? AND state IN ('PROCESSING','VERIFYING') AND lease_until<=?",
                             (tenant,now)).fetchall():
            if row["send_intent"]:
                self._transition(c,row,"UNKNOWN",error="UNKNOWN_RESULT")
            elif row["attempts"] >= self.max_attempts:
                self._transition(c,row,"NEEDS_REVIEW",error="RETRY_LIMIT")
            else:
                self._transition(c,row,"RETRY_SCHEDULED",error="LEASE_EXPIRED",available=now)

    def recover(self, tenant):
        with self.tx() as c:
            self._recover(c,tenant_id(tenant))

    def pause(self, tenant, paused=True):
        tenant_id(tenant)
        if type(paused) is not bool:
            raise StoreError("INVALID_MODE")
        with self.tx() as c:
            c.execute("INSERT INTO tenant_control VALUES (?,?) ON CONFLICT(tenant) DO UPDATE SET paused=excluded.paused",
                      (tenant,int(paused)))
            self._audit(c,tenant,None,"PAUSED" if paused else "MOCK_RESUMED")

    def _paused(self,c,tenant):
        r = c.execute("SELECT paused FROM tenant_control WHERE tenant=?",(tenant,)).fetchone()
        return r is not None and bool(r[0])

    def claim(self, tenant, *, lease_seconds=30):
        tenant_id(tenant)
        if not 1 <= lease_seconds <= 300:
            raise StoreError("INVALID_LEASE")
        with self.tx() as c:
            self._recover(c,tenant)
            if self._paused(c,tenant) or c.execute("SELECT 1 FROM jobs WHERE tenant=? AND (state IN ('PROCESSING','VERIFYING','UNKNOWN') OR (send_intent=1 AND state IN ('CONFLICT','NEEDS_REVIEW')))",(tenant,)).fetchone():
                return None
            row = c.execute("SELECT * FROM jobs WHERE tenant=? AND state IN ('READY','RETRY_SCHEDULED') AND available<=? AND attempts<? ORDER BY id LIMIT 1",
                              (tenant,self.clock(),self.max_attempts)).fetchone()
            if row is None:
                return None
            token = uuid.uuid4().hex
            c.execute("UPDATE jobs SET state='PROCESSING',attempts=attempts+1,lease_token=?,lease_until=? WHERE id=?",
                      (token,self.clock()+lease_seconds,row["id"]))
            self._audit(c,tenant,row["id"],"PROCESSING")
            return dict(self._job(c,tenant,row["id"]))

    def _leased(self,c,tenant,job,token,state):
        row = self._job(c,tenant_id(tenant),job)
        if row["state"] != state or row["lease_token"] != token or row["lease_until"] <= self.clock():
            raise StoreError("STALE_LEASE")
        return row

    def retry_before_send(self, tenant, job, token, delay):
        if not 0 <= delay <= 3600:
            raise StoreError("INVALID_RETRY_DELAY")
        with self.tx() as c:
            row = self._leased(c,tenant,job,token,"PROCESSING")
            if row["send_intent"]:
                raise StoreError("SEND_ALREADY_INTENDED")
            state = "NEEDS_REVIEW" if row["attempts"] >= self.max_attempts else "RETRY_SCHEDULED"
            self._transition(c,row,state,error="TEMPORARILY_UNAVAILABLE",available=self.clock()+delay)

    def _link_for(self,c,row):
        field = "myclio_id" if row["origin"]=="myclio" else "dikidi_id"
        return c.execute(f"SELECT * FROM links WHERE tenant=? AND {field}=?",(row["tenant"],row["entity"])).fetchone()

    def prepare_send(self,tenant,job,token,*,create,target_id=None):
        """Persist intent BEFORE a mock write. A crash after this is UNKNOWN, never auto-retry."""
        if type(create) is not bool:
            raise StoreError("INVALID_OPERATION")
        with self.tx() as c:
            row = self._leased(c,tenant,job,token,"PROCESSING")
            if self._paused(c,tenant):
                self._transition(c,row,"BLOCKED",error="PAUSED")
                return False
            link = self._link_for(c,row)
            if create:
                if row["operation"] == "cancel" or link or target_id is not None:
                    self._transition(c,row,"NEEDS_REVIEW",error="MAPPING_REQUIRED")
                    return False
            else:
                if not link or not target_id:
                    self._transition(c,row,"NEEDS_REVIEW",error="MAPPING_REQUIRED")
                    return False
                safe_id(target_id)
                field = "dikidi_id" if row["origin"]=="myclio" else "myclio_id"
                if link[field] != target_id:
                    self._transition(c,row,"CONFLICT",error="MAPPING_MISMATCH")
                    return False
            if create and row["origin"] == "myclio":
                day = datetime.fromtimestamp(self.clock(),MOSCOW).date().isoformat()
                used = c.execute("SELECT used FROM daily_creates WHERE tenant=? AND business_day=?",(tenant,day)).fetchone()
                if used and used[0]>=10:
                    self._transition(c,row,"BLOCKED",error="DAILY_LIMIT")
                    return False
                c.execute("INSERT INTO daily_creates VALUES (?,?,1) ON CONFLICT(tenant,business_day) DO UPDATE SET used=used+1",(tenant,day))
            c.execute("UPDATE jobs SET state='VERIFYING',send_intent=1,target_id=? WHERE id=?",(target_id,job))
            self._audit(c,tenant,job,"SEND_INTENT")
            return True

    def mark_unknown(self,tenant,job,token):
        with self.tx() as c:
            row = self._leased(c,tenant,job,token,"VERIFYING")
            self._transition(c,row,"UNKNOWN",error="UNKNOWN_RESULT")

    def confirm_readback(self,tenant,job,*,target_event,token=None):
        """MOCK read-back only. Caller must independently observe actual target, not construct it."""
        validate(target_event)
        with self.tx() as c:
            row = self._job(c,tenant_id(tenant),job)
            if row["state"] == "VERIFYING":
                self._leased(c,tenant,job,token,"VERIFYING")
            elif row["state"] != "UNKNOWN" or token is not None:
                raise StoreError("INVALID_CONFIRM_STATE")
            if not row["send_intent"]:
                raise StoreError("MISSING_SEND_INTENT")
            source = json.loads(row["payload"])
            target = target_event["origin"]
            expect = "dikidi" if row["origin"]=="myclio" else "myclio"
            if target_event["tenant_id"] != tenant or target != expect or target_event["entity_type"] != "booking":
                raise StoreError("READBACK_SCOPE")
            if row["target_id"] and row["target_id"] != target_event["source_entity_id"]:
                self._transition(c,row,"CONFLICT",error="TARGET_ID_CHANGED")
                return False
            # For create, require explicitly correlated observation. Real UI correlation remains open.
            if not row["target_id"] and target_event["causation_id"] != source["event_id"]:
                self._transition(c,row,"NEEDS_REVIEW",error="UNCONFIRMED_CREATE_ID")
                return False
            a,b = canonical_booking(source["record"]),canonical_booking(target_event["record"])
            if a != b:
                self._transition(c,row,"CONFLICT",error="READBACK_MISMATCH")
                return False
            left,right = (source,target_event) if row["origin"]=="myclio" else (target_event,source)
            mid,did = left["source_entity_id"],right["source_entity_id"]
            existing = c.execute("SELECT * FROM links WHERE tenant=? AND (myclio_id=? OR dikidi_id=?)",(tenant,mid,did)).fetchall()
            if any(r["myclio_id"]!=mid or r["dikidi_id"]!=did for r in existing):
                self._transition(c,row,"CONFLICT",error="MAPPING_COLLISION")
                return False
            values = (tenant,mid,did,left["source_revision"],right["source_revision"],digest(a),self.clock())
            c.execute("INSERT INTO links VALUES (?,?,?,?,?,?,?) ON CONFLICT(tenant,myclio_id) DO UPDATE SET myclio_revision=excluded.myclio_revision,dikidi_revision=excluded.dikidi_revision,canonical_hash=excluded.canonical_hash,confirmed_at=excluded.confirmed_at",values)
            c.execute("INSERT INTO link_history(tenant,job_id,myclio_id,dikidi_id,myclio_revision,dikidi_revision,canonical_hash,confirmed_at) VALUES (?,?,?,?,?,?,?,?)",
                      (tenant,job,*values[1:]))
            c.execute("UPDATE jobs SET target_id=? WHERE id=?",(target_event["source_entity_id"],job))
            self._transition(c,row,"SYNCED")
            return True

    def get(self,tenant,job):
        with self.tx() as c:
            return dict(self._job(c,tenant_id(tenant),job))

    def list_audit(self,tenant):
        with self.tx() as c:
            return [dict(r) for r in c.execute("SELECT * FROM audit WHERE tenant=? ORDER BY id",(tenant_id(tenant),))]

    def mapping_for(self, tenant, job):
        with self.tx() as c:
            row = self._job(c,tenant_id(tenant),job)
            link = self._link_for(c,row)
            return dict(link) if link else None

    def finish_without_send(self, tenant, job, token, state):
        if state not in ("NO_CHANGE","CONFLICT","NEEDS_REVIEW","SUPERSEDED"):
            raise StoreError("INVALID_NO_SEND_STATE")
        with self.tx() as c:
            row = self._leased(c,tenant,job,token,"PROCESSING")
            if row["send_intent"]:
                raise StoreError("SEND_ALREADY_INTENDED")
            self._transition(c,row,state)
