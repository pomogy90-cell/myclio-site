# Stage 8 — client application / preparation checkpoint
Base: 88e808b91024e1b9892fba4a06122ec049bbfb3e (stage 7 CI run 47057214524: three jobs success). Stage 5 physical acceptance remains paused; physical Android, real FCM and TURN verification remain release gates for stage 10. No deployment, no production data.

## Source inventory
Library archives inspected and CRC valid:
- klio-christmas-v4.zip SHA256 555bc874d98d6c277456d19724c55a88cdec5ffc6e2d790638c44d11c2695a35: index.html, account/site-account-christmas-v4.js, api/client-account.php.
- klio-christmas-v41.zip SHA256 57655f3a9c6b2774d9642b9642808c7c82b583555c9f972e88fb6d28fa1478dd: index.html, account/site-account-christmas-v41.js. It is a frontend patch, not the complete server distribution.
Existing branch app/index.html still uses local PROF and file-origin fallback; account/loyalty-preview.js explicitly skips file origins. The archive API uses server client_id, HttpOnly cookie klio_client_session, SQLite outside public root, and visit filtering by exact client_id. Its visit response currently lacks pending requests; CRM read errors collapse to empty visits. Archived V4 has calendar-based gift activation: do not enable real gifts on deployment by default.

## Implementation sequence
1. Recover V4 API and V4.1 UI with a selective merge, preserving current booking contracts, master selection, all previous stage changes and site design. Run scripts/merge-loyalty-v41.py only on verified matching anchors in an isolated candidate; never overwrite production index or content blindly.
2. Use one account store and server-authenticated session across site and native client; preserve login/password and fixed +7 number flow, no SMS requirement. No local authoritative client ID or password, no linking by unverified phone. Use a trusted same-origin HTTPS WebView with no insecure file-origin auth, TLS bypass or production credentials in tests.
3. Client UI retains original design; integrate account view, autocompletion, pending request and confirmed/completed/canceled/no-show states, personal visit history and server-projected discounts. Distinguish empty history from unavailable data.
4. Existing server lead contract remains authoritative; no reservation before confirmation. Loyalty lifecycle is server-controlled; real campaign disabled pending approval.
5. Test using independent site/app sessions, synthetic registered clients and guests: register, login, restart, logout/expiry, identity spoofing and cross-account isolation, autofill cleanup, parallel pending requests, idempotent retries, CRM confirmation, history/status updates, discount quote/reserve/release/consume and no exposure of staff/financial secrets. Then build APK and verify package, signature and original assets. Retain stage 1–7 regression in CI.
6. iOS and physical Android acceptance, real Firebase and staging integration remain explicitly unverified until the appropriate release gate.

Preparation only: no application code or live site modified in this checkpoint.
