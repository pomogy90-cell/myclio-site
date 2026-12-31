"""Local synthetic-only operator surface. No external authentication or transport.

Principal is supplied by a trusted local caller; this is authorization policy,
not an identity provider. No external adapter may use this policy for LIVE.
"""
from dataclasses import dataclass
from enum import Enum
from core.store import StoreError, tenant_id, safe_id


class Mode(str, Enum):
    MOCK = "MOCK"
    DRY_RUN = "DRY_RUN"
    ASSISTED = "ASSISTED"
    LIVE = "LIVE"
    PAUSED = "PAUSED"


@dataclass(frozen=True)
class Principal:
    operator_id: str
    tenant: str
    role: str

    def __post_init__(self):
        safe_id(self.operator_id)
        tenant_id(self.tenant)
        if self.role not in ("viewer", "operator"):
            raise StoreError("ROLE_DENIED")


class Operations:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def _authorize(principal, tenant, write=False):
        tenant_id(tenant)
        if type(principal) is not Principal or principal.tenant != tenant:
            raise StoreError("SCOPE_DENIED")
        if write and principal.role != "operator":
            raise StoreError("ROLE_DENIED")

    def snapshot(self, principal, tenant):
        """Counts only, no identifiers, payloads, PII or secrets."""
        self._authorize(principal, tenant)
        with self.store.tx() as c:
            states = {r["state"]: r["n"] for r in c.execute(
                "SELECT state,count(*) AS n FROM jobs WHERE tenant=? GROUP BY state", (tenant,))}
            row = c.execute(
                "SELECT min(available) AS oldest FROM jobs WHERE tenant=? AND state IN ('READY','RETRY_SCHEDULED')",
                (tenant,)).fetchone()
            oldest = row["oldest"]
            age = max(0, int(self.store.clock() - oldest)) if oldest is not None else 0
            return {"mode": "PAUSED" if self.store._paused(c,tenant) else "MOCK",
                    "states": states, "oldest_due_seconds": age,
                    "alerts": [name for name, condition in (
                        ("UNKNOWN_RESULT", states.get("UNKNOWN",0)>0),
                        ("CONFLICT_PENDING", states.get("CONFLICT",0)>0),
                        ("REVIEW_PENDING", states.get("NEEDS_REVIEW",0)>0),
                        ("QUEUE_BACKLOG", sum(states.get(s,0) for s in ("READY","RETRY_SCHEDULED"))>=10),
                        ("QUEUE_DELAY", age>=300),
                        ("PAUSED", self.store._paused(c,tenant)),
                    ) if condition]}

    def set_mode(self, principal, tenant, mode):
        """Only MOCK and PAUSED exist as execution modes. Deny others explicitly."""
        self._authorize(principal, tenant, write=True)
        if not isinstance(mode, Mode) or mode not in (Mode.MOCK, Mode.PAUSED):
            raise StoreError("MODE_NOT_IMPLEMENTED")
        # Resume never clears UNKNOWN or post-intent CONFLICT/NEEDS_REVIEW.
        self.store.pause(tenant, paused=mode == Mode.PAUSED)

    def dry_run(self, principal, tenant):
        """Read-only queue preview; no lease, write, delivery or target call."""
        report = self.snapshot(principal,tenant)
        return {"mode":"DRY_RUN", "execution_mode":report["mode"],
                "states":report["states"],"alerts":report["alerts"],
                "would_execute":False,"writes":0}
