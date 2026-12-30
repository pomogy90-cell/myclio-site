"""Structural contract checks; no network, no production data."""
import copy
import json
import unittest
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "contracts/draft.schema.json").read_text())
V = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
T = "2026-12-30T10:00:00+03:00"
E = {
    "schema_version": "1.0", "tenant_id": "synthetic-tenant", "event_id": "evt-1",
    "origin": "myclio", "entity_type": "booking", "source_entity_id": "b-1",
    "source_revision": "r-1", "operation": "upsert", "observed_at": T,
    "correlation_id": "corr-1", "causation_id": None,
    "record": {"booking_id": "b-1", "lead_id": None, "client_ref": "mock-1",
               "service_ids": ["svc-1"], "staff_id": "staff-1", "resource_id": None,
               "start_at": T, "end_at": "2026-12-30T10:30:00+03:00", "state": "planned"},
}
R = {"schema_version": "1.0", "operation_id": "op-1", "idempotency_key": "test-key",
     "entity_id": "b-1", "source_revision": "r-1", "external_id": "d-1", "status": "SYNCED",
     "verified_at": T, "attempt_count": 1, "safe_error_code": None, "next_attempt_at": None}
M = {"schema_version": "1.0", "tenant_id": "synthetic-tenant", "myclio_booking_id": "b-1",
     "dikidi_booking_id": "d-1", "canonical_base_hash": "0"*64, "myclio_revision": "r-1",
     "dikidi_fingerprint": "1"*64, "origin": "myclio", "state": "CONFIRMED",
     "confirmed_at": T, "last_correlation_id": "corr-1"}
S = {"schema_version": "1.0", "tenant_id": "synthetic-tenant", "adapter": "myclio",
     "scan_id": "scan-1", "range_start": T, "range_end": "2026-12-31T10:00:00+03:00",
     "complete": True, "next_cursor": None, "high_watermark": "cursor-1", "records": [E], "errors": []}

class ContractTests(unittest.TestCase):
    def test_schemas(self):
        Draft202012Validator.check_schema(SCHEMA)
    def test_examples(self):
        for example in (E, R, M, S):
            with self.subTest(example=example):
                V.validate(example)
    def test_forbidden_fields(self):
        x = copy.deepcopy(E)
        for key in ("amount", "payment", "reward", "password", "token"):
            with self.subTest(key=key):
                x["record"][key] = "test"
                self.assertFalse(V.is_valid(x))
                del x["record"][key]
    def test_naive_timestamp(self):
        x = copy.deepcopy(E); x["record"]["start_at"] = "2026-12-30T10:00:00"
        self.assertFalse(V.is_valid(x))
    def test_missing_booking_slot(self):
        x = copy.deepcopy(E); x["record"]["start_at"] = None
        self.assertFalse(V.is_valid(x))
    def test_lead_without_slot(self):
        x = copy.deepcopy(E); x["entity_type"] = "lead"
        x["record"].update(booking_id=None, lead_id="lead-1", staff_id=None, 
                           start_at=None, end_at=None, service_ids=[], state="waiting_details")
        V.validate(x)
    def test_cancel_requires_explicit_state(self):
        x = copy.deepcopy(E); x["operation"] = "cancel"
        self.assertFalse(V.is_valid(x))
        x["record"]["state"] = "cancelled"; V.validate(x)
    def test_synced_requires_readback_evidence(self):
        for field in ("verified_at","external_id","entity_id"):
            with self.subTest(field=field):
                x = copy.deepcopy(R); x[field] = None; self.assertFalse(V.is_valid(x))
    def test_bad_fingerprint(self):
        x = copy.deepcopy(M); x["dikidi_fingerprint"] = "not-a-hash"
        self.assertFalse(V.is_valid(x))
    def test_complete_snapshot_cannot_have_errors_or_cursor(self):
        for field,value in (("errors",["TEMPORARILY_UNAVAILABLE"]),("next_cursor","cursor-2")):
            with self.subTest(field=field):
                x = copy.deepcopy(S); x[field] = value; self.assertFalse(V.is_valid(x))
    def test_tenant_required(self):
        x = copy.deepcopy(E); del x["tenant_id"]; self.assertFalse(V.is_valid(x))
    def test_unknown_origin_rejected(self):
        x = copy.deepcopy(E); x["origin"] = "other-unknown"; self.assertFalse(V.is_valid(x))

if __name__ == "__main__":
    unittest.main()
