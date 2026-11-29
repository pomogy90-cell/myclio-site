# КЛИО · Android-приложения

Два приложения (WebView-обёртки над myclio.ru):

| Приложение | Каталог | applicationId | Назначение |
|---|---|---|---|
| КЛИО · Владелец | `klio-owner/` | com.klio.salon.owner | Админка владельца (загрузка файлов, скачивание отчётов) |
| КЛИО · Управление | `klio-manage/` | com.klio.salon.manage | Сотрудники: FCM-пуши, PollService, deep-links |

## Сборка локально
1. JDK 17, Android SDK 35 + build-tools 34, Gradle 8.9.
2. `cp local.properties.example local.properties`, указать `sdk.dir`.
3. `gradle assembleRelease` — неподписанный APK.
4. Подпись боевым ключом: задать env `KEYSTORE_FILE`, `KEYSTORE_PASSWORD`, `KEY_ALIAS=staff`, `KEY_PASSWORD` — gradle подпишет сам (см. app/build.gradle). Ключ в репозиторий НЕ коммитить.

## Сборка в CI
Workflows `Build OWNER APK` / `Build EMPLOYEE APK`:
- без флага — тестовый APK, подписанный временным debug-ключом раннера;
- с флагом `sign_release` — подпись боевым ключом из секретов environment `production` (нужно одобрение владельца).

Отпечаток боевой подписи: SHA-256 `16:c9:11:d5:bd:e3:3a:ac:8c:ad:ff:2d:af:6d:a1:67:cc:cb:9b:cb:46:94:57:f4:40:ce:8a:ef:01:b7:a7:73`.
Оба APK подписаны одним ключом — штатное приложение обновляется «поверх» без удаления.
