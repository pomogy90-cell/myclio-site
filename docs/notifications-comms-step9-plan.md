# Stage 9 — notifications and communications: preparation / acceptance gates

Base: dec220c245b9e82b3af2bd71bd4f7952c9444f2c (stage 8 run 47060191779, success).
Stage 7 run 47057214524: integration and both native background service jobs passed.
Stage 5 Windows physical acceptance remains paused. Do not deploy or merge main before the agreed stage 10 acceptance. No api/data/ in Git, no overwrite of api/content.json, preserve append-only CRM history.

## Verified baseline
- tests/cross-channel.py: actual application WebRTC in two independent Chromium sessions, fake microphones, inbound/outbound audio RTP bytes, both call directions, receiver opening after offer, mute and hangup; private role/master/direct-recipient routing, logout and token rebinding.
- tests/android/BackgroundPushTest.java: native Firebase service called synthetically without Activity; role/session binding, expiry, notification channels, deep link, cancellation and late offer rejection. Both role builds passed.
- Stage 8 CI repeated browser communications and CRM regressions. No actual Google FCM delivery, physical Android device, iOS or TURN relay verified. Earlier browser test explicitly removes external ICE servers to exercise local peer audio; it does not prove connectivity across mobile networks.

## Source review and remaining work
1. api/fcm-push.php: staging-only opt-in, OAuth and HTTP v1, data-only HIGH priority, TTL 55s for calls/call_end, 86400s for other events; UNREGISTERED removes matching binding. Currently single attempt per recipient, no persistent delivery/retry status. Verify real message envelope via isolated fake transport, classify transient/permanent errors, deduplicate retries, never retry expired calls, keep credentials and tokens out of logs. Do not require real Firebase keys in CI.
2. api/push-routing.php: owner receives relevant management events; admin receives booking/lead; employee receives only booking events tied to own master ID; direct communications target exact recipient. Check reassignment to previous/new master, revocation, stale binding, multiple devices, expired sessions and duplicate/out-of-order deliveries. No lock-screen personal or financial data.
3. api/comms.php and comms/comms.js: current offer/answer/ICE/end exchange, 55s incoming offer window, 60s connection timer, polling every two seconds, optional TURN URL/secret. Server currently validates format/contacts but does not maintain an authoritative call state machine. Add tests for unrelated call IDs, competing/simultaneous offers, stale answer/ICE/end, missed calls, decline, duplicate events, revoked access, reconnect and microphone denial. Preserve ordinary telephone dial and actual bidirectional audio.
4. TURN: test relay-only audio between isolated networks or local TURN fixture; verify short-lived credentials and no public secret. Live TURN deployment/network matrix reserved for stage 10. Do not claim successful cross-network calling from localhost RTP tests.
5. Android: rerun actual native handler tests for owner and employee, notification permission denied, stopped process vs force-stop distinction, foreground/background transitions, tap/deep-link routing, channel separation, late push cancellation, logout, token rotation. Test real app reopen path in emulator where available; physical devices and live delivery remain acceptance gates. Pin native source revision or explicitly version any native changes; verify APK signatures.
6. Client: stage 8 currently has reminder preference and live account refresh, but no native client Firebase handler or client-scoped device bindings. Proposed scope: separate customer confirmation, cancellation and appointment reminder notifications using authenticated client_id only, opt-in reminders, no staff/finance access. Client-to-staff VoIP/chat is not an agreed requirement; do not introduce it by default. No marketing/gift broadcasts without approval.
7. Run stage 1–8 regressions plus stage 9 isolated suite in dedicated CI. Record commit, job logs and artifacts. A successful mock test is not proof of external delivery. Distinguish provider acceptance from device receipt and user opening.

## Stage 10 gates
Only after all development stages: approved staging configuration, actual Firebase project and permitted test devices; Android background/locked screen/normal process death and force-stop behavior, two-way calls over Wi-Fi/mobile across networks, real TURN if needed, customer notifications, iOS acceptance, Windows stage 5 resumption, backup and rollback before any production deployment.

Preparation only. No changes to runtime code, server, Firebase configuration, production accounts or existing app builds in this checkpoint.
