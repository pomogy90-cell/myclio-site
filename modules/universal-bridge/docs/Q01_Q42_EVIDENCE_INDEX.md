# Q01–Q42: new Python evidence index (draft, synthetic only)

This index supplements HANDOFF §12, does not overwrite historical .NET results. Every row below is **MOCK evidence only**. "PARTIAL" means one or more related test functions exist and passed on their stated revision, not that the whole Q criterion passed. NOT_RUN means no targeted evidence exists. No formal full Q acceptance declared. Revision 1f56ff9: Chromium and existing 47 tests passed in GitHub CI run 52976975041. Later 13 tests passed locally; full 70-case CI pending at report creation. The original POC browser suite remains in progress.

Reproduce an individual listed test from module root (Python requirements-mock.txt, functional Playwright Chromium for B):

```bash
PYTHONPATH=tests python -m unittest -v test_browser_mock.BrowserTests.test_create_both_directions_and_echo
```

Notation: B = test_browser_mock.BrowserTests; S = test_durable_store.DurableStoreTests; W = test_mock_worker.WorkerTests; C = test_draft_contracts.ContractTests; F = test_mock_cabinet.CabinetTests; O = test_operations.OperationsTests; I = test_observer.ObserverTests. Prefix each method below with the corresponding module/class and use the exact unittest command above. Test case source contains synthetic inputs, expected assertions and outcomes. No secrets or real customer data.

| Q | New evidence status | Targeted test(s) | Still required for complete Q |
|---|---|---|---|
| Q01 | PARTIAL | B.test_create_both_directions_and_echo; I.test_scans_both_and_repeat_is_idempotent | Multi-record browser batch, explicit gateway contract and real catalog IDs |
| Q02 | PARTIAL | B.test_create_both_directions_and_echo | Multi-record reverse transfer, verified MYCLIO gateway |
| Q03 | PARTIAL | B.test_move_and_reverse_field_edit; W.test_update_same_id | Both service/duration/resource variants, independent adapter mapping |
| Q04 | PARTIAL | B.test_move_and_reverse_field_edit | Reverse date move, service/duration/resource variants |
| Q05 | PARTIAL | B.test_cancel_both_directions | Approved cancel semantics and external adapter |
| Q06 | PARTIAL | B.test_cancel_both_directions; I.test_removed_source_not_cancellation | Approved cancel semantics and complete snapshot recovery |
| Q07 | PARTIAL | C.test_cancel_requires_explicit_state | Full status compatibility table and transitions |
| Q08 | PARTIAL | S.test_lead_waits; C.test_lead_without_slot | All MYCLIO intake channels and conversion flow |
| Q09 | NOT_RUN | — | Durable lead-to-booking identity lifecycle |
| Q10 | PARTIAL | S.test_durable_enqueue_and_replay; S.test_event_id_reuse_rejected; I.test_scans_both_and_repeat_is_idempotent | Real gateway identity and event revisions |
| Q11 | PARTIAL | B.test_create_both_directions_and_echo; S.test_mapping_unique_and_history | Repeated browser full scan, stable real IDs |
| Q12 | PARTIAL | B.test_create_both_directions_and_echo | Full reverse queue observation via approved adapters |
| Q13 | PARTIAL | I.test_scans_both_and_repeat_is_idempotent; W.test_echo_then_real_reverse_edit | Explicit reverse echo test through browser scanner |
| Q14 | PARTIAL | W.test_echo_then_real_reverse_edit; B.test_move_and_reverse_field_edit | End-to-end true edit after reverse echo |
| Q15 | NOT_RUN | — | Three-way canonical base and independent field merge |
| Q16 | PARTIAL | B.test_conflict_no_overwrite; S.test_readback_conflict_quarantines_tenant | Field-level conflict differences and reviewed operator decision |
| Q17 | NOT_RUN | — | Cancel versus move conflict case and resolution |
| Q18 | PARTIAL | W.test_stale_source_not_written; B.test_concurrent_target_change; S.test_revision_reuse_rejected | External source/target revision semantics |
| Q19 | PARTIAL | S.test_tenant_isolation; B.test_pagination_and_scope; I.test_batch_scope_mismatch_no_jobs | Approved tenant-scoped service/staff/resource registry |
| Q20 | PARTIAL | W.test_ambiguous_candidate_no_create | Complete catalog mapping and missing-ID policy |
| Q21 | PARTIAL | W.test_ambiguous_candidate_no_create | Same-slot distinct bookings and operator resolution |
| Q22 | PARTIAL | S.test_expired_before_send_retries_and_fences_old_token; S.test_retry_limit_and_delay | Transport failures before send and replay loop |
| Q23 | PARTIAL | B.test_lost_response_restart_no_duplicate; S.test_crash_after_send_intent_never_retries | Symmetric response-loss and ambiguous multiple readbacks |
| Q24 | PARTIAL | B.test_concurrent_target_change; F.test_cas_and_scope | External concurrent edits in each direction |
| Q25 | PARTIAL | S.test_concurrent_claim; S.test_crash_after_send_intent_never_retries | Full multiprocess durable worker tests under crash |
| Q26 | PARTIAL | B.test_pagination_and_scope; B.test_incomplete_listing_no_save; F.test_pagination_snapshot_revision | Persisted checkpoints, pagination restart through browser scanner |
| Q27 | PARTIAL | W.test_filter_disappearance_not_cancel; I.test_removed_source_not_cancellation | Filter/date-range disappearance scenarios |
| Q28 | PARTIAL | S.test_daily_cap_survives_restart | Operator-visible quota and real pilot permission |
| Q29 | PARTIAL | S.test_retry_limit_and_delay; B.test_lost_response_restart_no_duplicate | HTTP 429/503, Retry-After, circuit breaker |
| Q30 | PARTIAL | B.test_dom_change_pauses_before_write; O.test_pause_resume_persists | Auth loss/2FA/CAPTCHA fail closed, owner notification, no bypass |
| Q31 | PARTIAL | B.test_dom_change_pauses_before_write; B.test_incomplete_listing_no_save | Comprehensive DOM mutation suite, date control |
| Q32 | NOT_RUN | — | Inventory and echo isolation with old webhook/Google channels |
| Q33 | PARTIAL | O.test_dry_run_no_side_effects; O.test_live_and_assisted_denied; O.test_pause_resume_persists | Full dry-run transfer plan and authorized ASSISTED |
| Q34 | PARTIAL | O.test_role_guard; O.test_scoped_counts_no_payload; S.test_event_id_reuse_rejected | Authenticated identities, gateway RBAC and authorization audit |
| Q35 | PARTIAL | S.test_live_and_pii_rejected; S.test_audit_has_no_payload | Actual notification policy and archive inspection |
| Q36 | PARTIAL | S.test_calendar_and_interval_validation; C.test_naive_timestamp | Timezone/day boundaries, duration and multiple services |
| Q37 | PARTIAL | O.test_dry_run_no_side_effects; S.test_mapping_unique_and_history | Approved historical migration and transfer preview |
| Q38 | NOT_RUN | — | Independently authorized test of site/CRM/apps during outage |
| Q39 | PARTIAL | O.test_pause_resume_persists; O.test_unknown_survives_resume | Cold-start from final ZIP, recovery/runbook |
| Q40 | PARTIAL | S.test_audit_has_no_payload; S.test_mapping_unique_and_history; O.test_delay_and_backlog_alerts | Full operation log, accepted reconciliation and runbook |
| Q41 | NOT_RUN | — | Lead and external visit ambiguity, no phone-based merge |
| Q42 | PARTIAL | B.test_nonfixture_tenant_rejected; I.test_reject_arbitrary_adapter | Complete independent static audit of final packaged adapter paths |

No production criteria certified; 36 PARTIAL, 6 NOT_RUN. Historical .NET acceptance counts remain separate.
