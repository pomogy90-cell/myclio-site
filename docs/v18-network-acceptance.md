# Network acceptance / Firebase staging (V18)
User authorized preparation for online acceptance on the isolated Timeweb test site. Production myclio.ru and Windows remain untouched.

## Required access
The Firebase connector is not connected; the linked workstation is offline. GitHub alone cannot deploy to the Timeweb account or configure its cron. Do not copy production customer data into staging. Use HTTPS with valid TLS; do not bypass certificate checks. All three candidate Android shells target only https://klio-test.tw1.ru (Timeweb myclio_test/public_html). CI independently checks TLS and public test routes. Do not publish until the vhost and certificate are verified. Existing production Firebase project klio-salon is not presumed to be a separate test project.

## Firebase
Create or select a dedicated non-production project. Register these Android package names exactly:
- com.klio.salon.manage.ownerpreview
- com.klio.salon.employee.preview
- com.klio.salon.client.preview

The confirmed project is klio-test-f6099. In repository Actions Secrets set KLIO_STAGING_GOOGLE_SERVICES_JSON to the latest downloaded Android configuration containing all three package names. The build selects the matching entry and verifies the project ID. Legacy per-role secrets are supported. Set KLIO_REQUIRE_STAGING_FCM=1 when configuring a mandatory network build; otherwise an unconfigured build is technical only. Android configuration is client-side; never use a service-account JSON as google-services.json. All three builds must agree on the staging project ID. If disabled/unconfigured, artifacts are technical only. Do not publish a configured test APK outside the authorized test group.

Server service account must have only the permissions needed for FCM send (HTTP v1), be stored in a private file OUTSIDE the web document root, permissions 0600, owned/readable by the server process. Set KLIO_STAGING_FCM_FILE to that absolute path and KLIO_STAGING_FIREBASE_PROJECT_ID to the same project; set KLIO_STAGING_PUSH_ENABLED=1 on staging only. No secret in source, chat, CI artifacts, public folders or logs. Old api/data/fcm-staging.json location is no longer accepted. Verify both web runtime and CLI have same environment. Configure staging cron for php api/push-worker.php (once per minute), avoid multiple overlapping workers. Actual call offers use immediate send and 55s TTL.

## Deployment gate
1. Confirm staging address and permissions. Backup staging files and databases incl private stores; verify restore and separate data from production. Preserve api/data, api/content.json, api/rating.json. Never rsync --delete indiscriminately. Server document root only approved runtime paths, not scripts/tests/.git/docs/secret files; protect api/data via server config and verify HTTP access denied. 
2. On staging run php scripts/staging-preflight.php from the private checkout (script assumes checkout site root matches deployed tree). Run PHP lint and authenticated test-only accounts, confirm content, booking, finance, and tax draft. 
3. Rebuild all three APK with matching Firebase configuration. Install on physical devices, grant notification permission, sign in as test owner/staff/customer. Verify foreground/background/locked notifications, cancel/missed calls, user isolation, role-specific registration and logout, device receipt (not merely provider accepted), real Wi-Fi/mobile networks and TURN. 
4. FNS official XSD link returns 403 from web and CI; do not present draft XML as official. Install trusted source XSD outside document root, configure KLIO_USN_XSD_FILE and independently check control ratios. No real tax submission in staging.
5. Only report acceptance with actual evidence; no production migration until explicit release approval.
