# Universal Bridge — Stage A: baseline and contract review (draft)

Date: 2026-12-30. Baseline: 592f3bd66dd17ec4a43496d85f85688fd1b7f8d4, POC 7.3. Target branch: universal-bridge; working branch: bridge/next. This report does not modify the original specification.

## Reproduction evidence
- Browser GitHub confirmed the head of universal-bridge equals baseline; branch search for bridge returned only universal-bridge before creation of bridge/next. This is not a full historical inventory across repositories.
- Downloaded branch ZIP, verified CRC with unzip -t. Extracted only modules/universal-bridge. Executed grep -v 'MYCLIO-DIKIDI-Panel.exe$' SHA256SUMS.txt | sha256sum -c -: 50/50 files OK, exit 0. Original specification SHA-256: 909c543e9e5b96c65a473ba85808fa8d9fb01b455fcebd1cc6462c8f5b116ece.
- Python AST parse: all three existing harnesses OK. node --check: all existing src/**/*.js OK. Source declares PanelVersion 7.3. These are static checks, not behavioral tests.
- Linux runtime: Python 3.12.16; Playwright and /usr/bin/chromium present; .NET 8 SDK absent. dotnet restore src/SafeInbound.csproj returned exit 127 (command not found). Build, synthetic self-test and 28 integration scenarios: NOT_RUN, not FAIL. Original Windows EXE not in GitHub as documented; no Windows test executed.
- Historical HANDOFF Q01–Q42: six STAGING PASS, one static PASS, 22 PARTIAL, 13 NOT_RUN. Historical results cannot be promoted to fresh PASS or LIVE.

## Acceptance score (conservative, provisional; current evidence only)
Per original TZ section 10: architecture/contracts 4/10 (documented design, no approved target schemas); durable queues/recovery 0/20; two-way create/update/cancel 0/20 fresh runtime evidence; mapping/echo/conflict/reconciliation 0/20 fresh runtime evidence; mock/modes/security 2/15 (mock source and explicit isolation constraints, no fresh runtime evidence); tests/reproducibility/package 5/15 (complete verified source archive and static checks, build/run blocked). Total 11/100; this is a conservative evidence score, not a claim that the POC's previously tested features are absent. LIVE_ADAPTER BLOCKED; PRODUCTION NOT_RUN. Re-score after independent reproduction.

## Stage A contract decisions for review, not approved interfaces
- All entities and event IDs scoped by tenant; adapter identifier and external ID together identify a record. No matching by phone/name alone. Only confirmed staff/service/resource/branch IDs; keep mappings tenant- and adapter-scoped. Single authoritative mapping registry; candidate owner is the isolated bridge, subject to managing-chat approval. Legacy webhook/Google importer activity must be confirmed before pilot; do not disable them.
- Canonical event keys: schema_version (1.0), tenant_id, event_id, origin, entity_type (booking/lead), source_entity_id, source_revision (opaque per adapter), operation (upsert/cancel), observed_at (offset-aware), correlation_id, causation_id, record. Distinguish origin from transport adapter; future adapters use registered identifiers, no live routes by default. Validate record identity, bounded lengths, strict field allowlist, timezone-aware timestamps, end > start when both provided, explicit supported statuses. Incomplete leads stay WAITING_DETAILS and never acquire invented slot/master. A confirmed booking derived from a lead retains lead_id; do not create a second external card.
- Result: operation_id, idempotency_key, status, entity_id, source_revision, external_id, verified_at, attempt_count, safe_error_code, next_attempt_at. SYNCED requires stable target ID and read-back; incomplete or ambiguous verification -> UNKNOWN/NEEDS_REVIEW. Idempotency key derives from tenant + adapter pair + source ID/revision + operation/direction, no PII.
- Mapping: unique (tenant, adapter, entity_id) for both endpoints; canonical base, both revisions/fingerprint, confirmed_at, last correlation ID, history. Confirmed equivalence suppresses echo, not timers. Both sides change relative to base -> conflict unless approved merge rule. Cancel only explicit and linked; absence from snapshot is never cancellation.
- Snapshot: tenant, adapter, scan_id, range_start/range_end, complete, next_cursor, high_watermark, records, safe errors. No checkpoint advance on incomplete scan. Times are offset-aware; Europe/Moscow for business day and limit, [start,end) range. Preserve separate booking durations and multiple service IDs.
- Operation lifecycle: RECEIVED, WAITING_DETAILS, READY, PROCESSING, VERIFYING, SYNCED, NO_CHANGE, RETRY_SCHEDULED, NEEDS_REVIEW, CONFLICT, UNKNOWN, BLOCKED, SUPERSEDED, CANCELLED_BEFORE_SEND. Claim in transaction, durable send intent before external operation, lease expiry after intent -> UNKNOWN/read-back, never blind retry. Persist ten-per-business-day pilot cap and attempt journal; only MOCK allowed during development.

## Threat model / approval gates
| Threat | Required control |
|---|---|
| Replay or duplicate after lost response | Durable idempotency, send intent, explicit read-back, uncertain state quarantined |
| Cross-tenant read/write | Tenant-bound role and scope, storage uniqueness and negative tests |
| Concurrent changes | Revision check and canonical base; fail closed on ambiguous or stale values |
| Untrusted UI or expired session | Authorized visible locators only, pause and notify, no bypass |
| PII/secrets leakage | Synthetic fixtures only, strict allowlist, masked audit, no credentials or browser profile in repo |
| Competing channels | Inventory live webhook/Google/other jobs, shared mapping ownership approval; do not disable any independently |
| Notifications/financial corruption | Exclude financial and unnecessary fields; mock notifications only; confirm live notification policy |
| Worker failure | Independent runtime, durable state, retry limits, pause/recovery; no public debug endpoints |

Proposed roles: owner approves mode, mappings and limits; admin resolves scoped queue/conflicts with explicit confirmation; staff/client cannot configure bridge; worker identity only scoped commands/read; all denials audited. DRY_RUN/PAUSED forbid sends, ASSISTED explicit approval, LIVE disabled until separate acceptance. Retention, encrypted backup, notifications policy, gateway and DIKIDI authorization require managing-chat review.

## Next steps
1. Obtain approved .NET 8 SDK in test environment; reproduce restore/build, cmp DLL and ROLLING_V73_SYNTHETIC_ALL_ASSERTIONS_PASS, then existing three harnesses with local URLs only. Adapt Chromium location only within test harness if needed.
2. Inventory newer historical branches/repositories and active existing integration channels with managing chat; never infer active state from the historical TZ. Agree four strict JSON schemas (event/result/mapping/snapshot) plus negative tests, concrete status mapping, reference registry and lead lifecycle.
3. Proceed B–E with local synthetic fixtures only. Do not merge until independently tested; never touch main or live site, CRM, apps or DIKIDI.
