# MYCLIO Universal Bridge — POC 7.3

**Контрольная точка GitHub от 29.12.2026.** Это изолированный проект, не модуль боевого сайта. Пакет разработчика датирован 28.12.2026. Ветка: `universal-bridge`, каталог: `modules/universal-bridge/`.

## С чего начать

1. [HANDOFF.md](HANDOFF.md) — обязательная инструкция для разработчика (архитектура, сборка, тесты, ограничения, матрица Q01–Q42 и план A–F).
2. [Исходное ТЗ от 21.12.2026](ТЗ/MYCLIO_Universal_Bridge_TZ_2026-12-21.md) — сохранено без изменений.
3. [ПРОВЕРКА.md](ПРОВЕРКА.md) — исторические результаты проверок 7.3.
4. [ПРОЧТИ_МЕНЯ.md](ПРОЧТИ_МЕНЯ.md) — инструкция оператора Windows POC.

## Получение исходников

```bash
git clone --branch universal-bridge --single-branch https://github.com/pomogy90-cell/myclio-site.git
cd myclio-site/modules/universal-bridge
```

Для следующей доработки создайте отдельную ветку от `universal-bridge`, например `bridge/next`, и подготовьте PR **в `universal-bridge`**, не в `main`. Не изменяйте другие части репозитория.

## Технологии и статус

- Текущий прототип: C# / .NET 8 / ASP.NET Core, локальная панель HTML/CSS/JavaScript и Chrome DevTools Protocol (CDP).
- `src/SafeInbound.csproj` — проект приложения; `src/PanelBridge.cs`, `src/PanelServer.cs` — панель/операции; `src/RollingSync.cs` — модель периода, сравнение и связи; `src/ProductionBridge*.cs` — контролируемые операции; `src/staging/` — синтетический стенд; `src/panel/` — ресурсы. `tests/` — Python/Playwright harness.
- В пакете от 28.12 описаны 19 пройденных сквозных сценариев на Release DLL и Windows EXE, 7 и 2 более ранних регрессии. Это STAGING, а не LIVE. При импорте в GitHub проведена проверка CRC/SHA-256 архива, синтаксиса JS/Python; .NET SDK в среде импорта отсутствовал, сборка и интеграционные тесты заново не запускались.
- Целевой продукт Python + Playwright, SQLite durable queue, JSON Schema, RBAC, универсальные адаптеры и Q01–Q42 ещё не завершён. Начинать с этапа A из HANDOFF.md, затем B–F. Не переписывать исходное ТЗ.

## Сборка и безопасная проверка

Требуется .NET 8 SDK. Из каталога проекта:

```bash
dotnet restore src/SafeInbound.csproj
dotnet build src/SafeInbound.csproj -c Release --no-restore
MYCLIO_BRIDGE_MODE=ROLLING_UNIT_TEST MYCLIO_POC_ALLOW_LOOPBACK=1 dotnet src/bin/Release/net8.0/MYCLIO-DIKIDI-TwoTab.dll
```

Ожидаемый маркер: `ROLLING_V73_SYNTHETIC_ALL_ASSERTIONS_PASS`.
Для браузерных тестов (Linux): `python3 -m pip install -r tests/requirements.txt`, установить совместимый Chromium/Playwright и выполнить раздел 8 HANDOFF.md. Запускать только с локальными mock-системами и тестовыми данными. Не запускать EXE/DLL без тестового режима для разработки: обычный запуск открывает реальные URL.

## Windows EXE

Оригинальный EXE (47 701 582 байта) сохранён в исходном архиве передачи в библиотеке владельца, **не добавлен в публичный GitHub**. SHA-256: `7f5d0a0b2ef0daedb860fc0473cbd2026f78c7838b4f3a80ddf702f90ffa8797`. Архив содержит неподписанный EXE; не распространять как готовый продукт. Воспроизводимая команда публикации новой сборки приведена в HANDOFF.md (§6.3). Для новой сборки нужен новый прогон тестов и собственный SHA-256. `SHA256SUMS.txt` — оригинальный манифест архива; запись EXE в нём сохранена для истории. Для проверки только импортированных файлов: `grep -v 'MYCLIO-DIKIDI-Panel.exe$' SHA256SUMS.txt | sha256sum -c -`.

## Границы работ

До подтверждения разрешения DIKIDI для конкретного аккаунта и авторизованных локаторов — только MOCK/STAGING. Не обходить защиты, не сохранять учётные данные, токены, профили браузера или данные клиентов в GitHub. Не создавать второй активный канал синхронизации; не менять PHP, CRM, кассу, уведомления, `main`, Timeweb или боевые записи без отдельного согласования. Перед любым боевым подключением — независимая приёмка, резервная копия, откат, разрешённый пилот.
