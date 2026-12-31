# Stage C/D — CI recovery and first operator controls
2026-12-31. Work branch bridge/next only. No production writes, access, deploy or merge.

## Verified CI recovery
Local runtime still lacks Chromium executable and .NET 8 SDK. The independent GitHub hosted Ubuntu test runner successfully installed official Chromium and .NET 8. No runtime was copied to the local workspace. Workflow .github/workflows/universal-bridge-mock-ci.yml is limited to bridge/next and has read-only contents permissions, no production secrets, staging deploy, application build or external CRM connection. It is the only changed path outside modules/universal-bridge; necessary for GitHub Actions discovery.
- First workflow run 52976787885 failed to parse job-level runner.temp; fixed in commit 1f56ff9afb89178336877923f2ac839096fc57fe.
- Run 52976975041 at that commit: python-mock completed successfully in 38s; all 10 actual Chromium scenarios individually shown as ok in job 164026525075, including both-direction creation and cancellation, move and reverse edit, lost response/restart, concurrency, conflicts, pagination/scope, missing DOM/coverage, tenant rejection. 47 earlier nonbrowser cases also included, total 57.
- Legacy job 164026524735: .NET build succeeded, 0 warnings, 0 errors; output and obj DLL both SHA256 c6a1af51bb75e3fc0165004d26efcd63230a4a5cd516a8cb9f53e3009822cd9e. Synthetic assertion marker ROLLING_V73_SYNTHETIC_ALL_ASSERTIONS_PASS observed. Original browser harness step remained running at the moment of this report; no full result claimed.
- Logs: https://github.com/pomogy90-cell/myclio-site/actions/runs/52976975041
- Older Windows EXE is absent; Windows acceptance NOT_RUN. These results establish Linux synthetic CI only, not LIVE.

## Stage D operator policy (initial local module)
core/operations.py introduces local principal with viewer/operator roles and tenant guard; scoped counts and anonymized queue alerts for backlog, overdue, UNKNOWN, CONFLICT, NEEDS_REVIEW and PAUSED. PAUSED/MOCK are persisted through the existing Store. Resume cannot clear UNKNOWN quarantine. Dry-run is read-only counts/preview, not a transfer plan. ASSISTED and LIVE are explicitly denied.
Seven new local tests passed: scope, roles, persisted pause/resume, denied modes, dry-run no mutation, UNKNOWN survives resume, alerts.
54 nonbrowser tests freshly passed locally (12+19+10+6+7). Combined set 64 tests, of which 57 passed in CI at earlier commit, 7 new passed locally. Latest complete combined CI pending.
Code commits d9c79af7f7204eabdfca5c00b721407d8d2e35b8 and c2caedfa61de8606e98b9ebe7eeaa4820881f826.
Limitations: local caller is trusted, principal not a real authenticated identity; Store is an internal API, not an externally exposed security boundary. Alerts are data, not delivered notifications. No true ASSISTED/LIVE, full dry-run transfer plan, conflict resolution UI, general independent adapter registry, approved gateway, live catalog mapping or Q01-Q42 full acceptance. Current .NET browser run and final package pending. No new formal Q01-Q42 PASS inferred from generic test success.

## Snapshot observer
Added Store.enqueue_batch atomic transaction with per-tenant validation and all-or-nothing event dedup/replay checking, plus independent one-shot Observer for the two synthetic adapters. Scans both complete snapshots before one commit; incomplete/inconsistent observation pauses the tenant; missing rows never become cancellation. This is a callable one-shot scanner, not a periodic background service. Browser observer path remains to be tested end-to-end.
Six additional unit/integration tests passed locally: bidirectional scan + echo, atomic rollback after late event collision, scope rejection, missing source without cancellation, corrupted snapshot fails closed, arbitrary adapter rejection. Latest local nonbrowser suite: 60 PASS (including previous 54); 10 Chromium cases passed in CI at pre-observer revision. Latest combined suite contains 70 cases, its CI run is pending.
Observer/test commits 8b7da315d953f0bdd713653e82a1ce23f51bd748 / 6d192e7904caa065257b78109db9f3c935431056. Store batch commit e5773e4.
 
## Readiness
Provisional weighted evidence score: architecture 6/10, queue/recovery 14/20, mock bidirectional operations 14/20, mapping/conflicts 6/20, mock/security 9/15, tests/reproducibility 13/15 = 62/100 (previous 48). This is development readiness, not LIVE certification. BLOCKED_LIVE_ADAPTER remains. Continue with legacy harness result, automatic observation, field-level conflict policy and complete Q matrix, packaging and independent acceptance.
