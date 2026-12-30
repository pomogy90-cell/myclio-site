# Stage A — draft contract test evidence (MOCK only)

2026-12-30. Baseline audit: 66a97b74a7f37d566ee58c7c754ca704aaf83057. Schema commit: 2d9e776592a7f08c47da32dd0b67c2faac5891d2. Tests commit: 234c3dfff148879efb3d427a07280d261c210157.

## Reproduction
From modules/universal-bridge: python tests/test_draft_contracts.py -v. Python 3.12.16; tested environment packages: jsonschema==4.26.0, jsonschema-specifications==2025.9.1, referencing==0.37.0, rpds-py==2026.6.3, attrs==26.1.0. This specifies the tested versions, not a fully locked production runtime.

First run: 11/12 PASS, naive timestamp accepted by format-only validation in current runtime. Fixed explicit offset pattern before publication. Second local run: 12/12 PASS. Downloaded GitHub branch at 234c3df, verified ZIP integrity, compared both newly published files byte-for-byte to tested originals. Ran all tests from the downloaded publication: 12/12 PASS, 0 failures, 0.054 seconds. Re-verified all original 50 source hashes unchanged. No external systems or real customer data used.

Test coverage: structural schemas and four positive fixtures; financial/credential extra fields; explicit time-zone offset; booking missing slot; incomplete lead; explicit cancellation state; required SYNCED read-back fields; mapping hash shape; complete snapshot cannot contain cursor/errors; mandatory tenant; unknown origin rejected.

The single draft schema bundles event, result, mapping and snapshot definitions for review; formal per-contract versions and reviewer approval remain pending. Structural checks are not runtime business validation: valid calendar/time ranges and ordering, tenant equality, stable ID/revision semantics, adapter registry, actual read-back, deduplication, RBAC, notification policy and reconciliation require subsequent implementation/test. No Q01–Q42 criterion promoted solely on these tests. No new POC .NET runtime tests run because .NET SDK not installed. LIVE remains BLOCKED.

## Provisional updated evidence score
Architecture/contracts 6/10; durable queue/recovery 0/20; two-way operations 0/20 fresh runtime evidence; mapping/echo/reconciliation 0/20 fresh runtime evidence; local mock/security 2/15; tests/reproducibility/package 7/15. Total 15/100, conservative current evidence score under TZ rubric; not a historical POC score and not LIVE readiness. No merge or deployment. Next: reproduce .NET POC, confirm legacy channels and approve contract decisions before progressing B–F.
