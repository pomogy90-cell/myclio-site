# MYCLIO Universal Bridge — передача разработчику

**Направление:** 15 / CLIO-EXT-001 / T032, T033  
**Дата пакета:** 28.12.2026  
**Проверенный POC:** PanelVersion 7.3, Windows .NET 8  
**Исходное контрольное ТЗ:** редакция 2.0 от 21.12.2026  
**Назначение пакета:** продолжение разработки, аудит и подготовка интеграции другим разработчиком.

## 0. Главный статус — прочитать до начала работы

Этот архив содержит **работающий и проверенный на синтетическом STAGING POC**, а не завершённый продукт по всему ТЗ.

| Контур | Фактический статус | Что это означает |
|---|---|---|
| Текущий POC | **СДЕЛАНО ЧАСТИЧНО** | Реализованы две очереди новых записей, явный одиночный и пакетный перенос в обе стороны, автоматический обход дат DIKIDI, read-back и постоянные связи ID. |
| STAGING | **PASS ТОЛЬКО ДЛЯ ПЕРЕЧИСЛЕННЫХ ПРОВЕРОК** | 19 сквозных сценариев пройдены на Release DLL и Windows EXE; дополнительно пройдены 7 прежних production22 и 2 two-tab сценария. Все записи синтетические. |
| AUTONOMOUS по ТЗ | **НЕ ЗАВЕРШЕНО** | Целевой Python + Playwright продукт, SQLite-очередь, миграции, JSON Schema, RBAC, полные режимы и Q01–Q42 не реализованы целиком. |
| LIVE_ADAPTER | **BLOCKED_LIVE_ADAPTER** | Не подтверждены разрешение DIKIDI на автоматизацию конкретного аккаунта и реальные авторизованные локаторы календаря/формы. LIVE create/update в настоящих MYCLIO и DIKIDI не выполнялся. |
| PRODUCTION | **NOT_READY / NOT_RUN** | Боевое подключение, пилот и независимая приёмка не проводились. Не запускать этот пакет как боевого автономного робота. |
| Передача на интеграционный аудит | **READY_FOR_INTEGRATION_REVIEW** | Приложены исходники, EXE, тесты, стенд, документация, контрольные суммы и честный перечень пробелов. Это не разрешение на deployment. |

**Запрещено выдавать STAGING PASS за LIVE PASS.** Проверка Windows EXE выполнялась через Wine 11.23 с изолированным host-Chromium/CDP; штатный запуск с реальным Windows Chrome пользователя и настоящими кабинетами этим не доказывается.

## 1. С чего начать следующему разработчику

1. Прочитать этот `HANDOFF.md` целиком.
2. Прочитать неизменённое ТЗ: `ТЗ/MYCLIO_Universal_Bridge_TZ_2026-12-21.md`.
3. Изучить фактические результаты: `ПРОВЕРКА.md`.
4. Для запуска текущей панели использовать `ПРОЧТИ_МЕНЯ.md` и `MYCLIO-DIKIDI-Panel.exe`.
5. Для разработки сначала воспроизвести сборку и тесты по разделам 6–8, не подключая реальные аккаунты.
6. Сверить исторические компоненты MYCLIO и возможные старые каналы синхронизации в управляющем контуре. Не создавать второй активный канал и не отключать существующие функции без отдельной приёмки.
7. Продолжать этапы A–F из раздела 15. Не начинать с LIVE-подключения.

## 2. Состав архива

| Путь | Содержимое |
|---|---|
| `HANDOFF.md` | Единый документ передачи: границы, команды, архитектура, соответствие ТЗ, Q01–Q42 и следующие задачи. |
| `ТЗ/MYCLIO_Universal_Bridge_TZ_2026-12-21.md` | Исходное ТЗ редакции 2.0, скопировано без единого изменения. |
| `MYCLIO-DIKIDI-Panel.exe` | Проверенный автономный Windows EXE текущего POC. |
| `ПРОЧТИ_МЕНЯ.md` | Подробная пользовательская инструкция панели 7.3. |
| `ПРОВЕРКА.md` | Детальный отчёт о функциональных проверках и ограничениях. |
| `src/*.cs`, `src/SafeInbound.csproj` | Полные исходники .NET POC. |
| `src/panel/` | HTML, JavaScript, CSS и локальные шрифты панели; сеть для шрифтов не нужна. |
| `src/staging/` | Локальный синтетический MYCLIO-стенд и ресурсы интерфейса. |
| `tests/run_panel_integration.py` | 19 сквозных браузерных сценариев панели и статические защиты. |
| `tests/run_production22_integration.py` | Семь регрессионных сценариев контролируемой даты. |
| `tests/run_inbound_integration.py` | Два прежних two-tab сценария. |
| `tests/requirements.txt` | Зафиксированная версия Playwright только для текущего Python test harness. Это не зависимости будущего Python-продукта. |
| `web.config` | Вспомогательная конфигурация статического staging-контента, не инструкция боевого deployment. |
| `SHA256SUMS.txt` | SHA-256 всех файлов архива, кроме самого файла контрольных сумм. |

В архиве намеренно **отсутствуют**: `.git`, `.venv`, `bin`, `obj`, `__pycache__`, старые ZIP, evidence и screenshots, Wine, Chrome/Chromium-профили, cookies, tokens, пароли, ключи, реальные отчёты и данные клиентов.

В архиве также **нет файлов целевой реализации** `pyproject.toml`, `requirements.lock`, `core/*.py`, `adapters/*.py`, `storage/migrations/*` и `contracts/*.schema.json`: они ещё не разработаны. Пустые заглушки не подменяют реализацию и поэтому не добавлены.

## 3. Идентичность и версии

### 3.1. Неизменённое ТЗ

```text
Файл: ТЗ/MYCLIO_Universal_Bridge_TZ_2026-12-21.md
SHA-256: 909c543e9e5b96c65a473ba85808fa8d9fb01b455fcebd1cc6462c8f5b116ece
```

При любой передаче дальше сохранять этот файл и хэш без редактирования. Новые решения оформлять отдельными документами, а не переписывать исходное ТЗ задним числом.

### 3.2. Проверенный EXE

```text
Имя в архиве: MYCLIO-DIKIDI-Panel.exe
Имя при publish: MYCLIO-DIKIDI-TwoTab.exe
Размер: 47 701 582 байта
SHA-256: 7f5d0a0b2ef0daedb860fc0473cbd2026f78c7838b4f3a80ddf702f90ffa8797
PanelVersion: 7.3
Формат: PE32+ GUI x86-64
Платформа publish: win-x64, self-contained, compressed single-file
```

### 3.3. Среда и зависимости разработки

| Компонент | Проверенная среда | Требование для продолжения |
|---|---|---|
| .NET SDK | 8.0.428 | .NET 8 SDK; проверять совпадение DLL в `bin` и `obj` после сборки. |
| .NET Runtime | 8.0.34 | Для обычного запуска приложенного EXE на Windows не требуется. |
| Python | 3.12.12 | Нужен только для текущих автотестов; целевое ТЗ требует отдельно Python 3.11+ для нового продукта. |
| Playwright for Python | 1.62.0 | Зафиксирован в `tests/requirements.txt` для воспроизведения текущих тестов. |
| Chromium | `/opt/ms-playwright/chromium-1234/chrome-linux64/chrome` в среде проверки | Для текущего Linux harness; пути см. в разделе 8. |
| Windows | Windows 10/11 x64 — целевая пользовательская среда | Для приложенного EXE нужен установленный Google Chrome. |
| NuGet | Внешних `PackageReference` нет | Используются библиотеки .NET SDK; восстановление всё равно выполнить чисто. |

Git commit не указан: передаваемый каталог не является Git-репозиторием и не содержит `.git`. Не выдумывать commit; при импорте в репозиторий создать отдельную ветку и зафиксировать новый commit после аудита.

## 4. Обычный запуск текущего Windows POC

1. Полностью распаковать ZIP в отдельный каталог. Не запускать EXE из окна архиватора.
2. Закрыть прежние экземпляры моста и их отдельный Chrome. Не запускать несколько версий одновременно.
3. Запустить `MYCLIO-DIKIDI-Panel.exe` двойным нажатием.
4. В отдельном Chrome откроются MYCLIO, DIKIDI и локальная панель.
5. Пользователь самостоятельно входит в MYCLIO и DIKIDI. Пароль в чат, ZIP или панель не передавать.
6. Открыть журнал DIKIDI. Одной вкладки достаточно: после «Обновить» POC сам последовательно выбирает даты через видимый календарь.
7. До переноса проверить полноту покрытия обеих систем. При неполном покрытии Save должен быть заблокирован.

Python, Node.js, .NET SDK и права администратора для обычного запуска готового EXE не нужны. Цифровой подписи издателя нет; проверять SHA-256.

**Важно:** обычный запуск переключает POC на production URL. До отдельной авторизованной проверки реальных интерфейсов не выполнять перенос реальных клиентов. Для разработки использовать только self-test/STAGING harness.

## 5. Остановка, состояние и восстановление

### 5.1. Штатная остановка

Закрыть отдельный Chrome целиком. В self-test тестовый процесс останавливается через `/api/test/shutdown`; этот endpoint доступен только в разрешённом loopback self-test и не является production API.

### 5.2. Каталог состояния production-запуска

```text
%LOCALAPPDATA%\MYCLIO\DIKIDI-Bridge-Custom-Window
```

| Файл | Назначение |
|---|---|
| `panel-startup.log` | Этапы запуска без секретного ключа панели. |
| `panel-startup-error.log` | Техническая ошибка запуска. |
| `panel-runtime.json` | Версия, адрес панели без ключа и CDP-порт. |
| `panel-transfer-decisions.json` | Решения `undecided`, `skip`, `include` по переносам. |
| `panel-record-links.json` | Постоянные пары MYCLIO ID ↔ DIKIDI ID после подтверждения. |
| `panel-duplicate-decisions.json` | Явные решения по совпадениям и конфликтам. |
| `panel-staff-phones.json` | Локально введённые телефоны мастеров для блокировок времени. |
| `panel-last-sync.json` | Последний отображённый результат. |
| `production-import-ledger.json` | Состояние прежнего отдельного контура импорта. |
| `Результаты/` | Локальные отчёты сканирования; полные отчёты могут содержать данные записей. |

Перед техническим восстановлением сделать закрытую резервную копию каталога состояния. Не отправлять его в ZIP/GitHub: там могут быть персональные данные и браузерный профиль.

### 5.3. Что делать после сбоя

- Не повторять Save вслепую.
- При UNKNOWN сначала перечитать целевую систему и сопоставить новый ID и поля.
- Если найдено несколько одинаковых подходящих новых DIKIDI ID, текущий POC присваивает ERROR, не создаёт mapping и ничего автоматически не удаляет. Нужна ручная сверка.
- После ошибки пакета проверить запись ERROR; последующие NOT_RUN не запускались. Перед новым решением нажать «Обновить».
- Исчезновение строки из одного чтения не считать отменой.
- При CAPTCHA, 2FA, блокировке, истечении авторизации или неожиданном интерфейсе остановить внешний канал. Не обходить ограничение.

Это восстановление текущего POC, **не полноценный recovery worker из ТЗ**: устойчивых lease, транзакционной SQLite-очереди и автоматического восстановления незавершённых задач после рестарта здесь нет.

## 6. Чистая сборка и publish текущего POC

Все команды ниже выполнять из корня распакованного пакета. Не подключать боевые аккаунты для сборки и тестов.

### 6.1. Linux / macOS-подобная среда с .NET 8

```bash
rm -rf src/bin src/obj
dotnet restore src/SafeInbound.csproj
dotnet build src/SafeInbound.csproj -c Release --no-restore
```

Ожидаемая управляемая DLL:

```text
src/bin/Release/net8.0/MYCLIO-DIKIDI-TwoTab.dll
```

Проверка, что сборка не оставила рассинхронизированные DLL:

```bash
sha256sum \
  src/bin/Release/net8.0/MYCLIO-DIKIDI-TwoTab.dll \
  src/obj/Release/net8.0/MYCLIO-DIKIDI-TwoTab.dll
cmp \
  src/bin/Release/net8.0/MYCLIO-DIKIDI-TwoTab.dll \
  src/obj/Release/net8.0/MYCLIO-DIKIDI-TwoTab.dll
```

### 6.2. Windows PowerShell

```powershell
Remove-Item -Recurse -Force .\src\bin, .\src\obj -ErrorAction SilentlyContinue
dotnet restore .\src\SafeInbound.csproj
dotnet build .\src\SafeInbound.csproj -c Release --no-restore
```

### 6.3. Публикация нового Windows EXE

```bash
dotnet publish src/SafeInbound.csproj \
  -c Release \
  -r win-x64 \
  --self-contained true \
  -p:PublishSingleFile=true \
  -p:EnableCompressionInSingleFile=true \
  -o ./publish-win-x64
```

Результат: `publish-win-x64/MYCLIO-DIKIDI-TwoTab.exe`. Это новая локальная сборка; её SHA-256 будет отличаться от приложенного EXE. Перед выдачей проверить её отдельно и не присваивать ей результаты тестов старого бинарника.

При ошибках `MSB3021`, `MSB3026`, `MSB3027` или `CS0016` на сетевой/FUSE-ФС скопировать исходники без `bin/obj` в обычный локальный каталог и выполнить restore/build/publish там. DLL нулевого размера или не прошедшую `cmp` использовать запрещено.

## 7. Запуск синтетических модульных проверок

После сборки:

```bash
MYCLIO_BRIDGE_MODE=ROLLING_UNIT_TEST \
MYCLIO_POC_ALLOW_LOOPBACK=1 \
dotnet src/bin/Release/net8.0/MYCLIO-DIKIDI-TwoTab.dll
```

Обязательный маркер успеха:

```text
ROLLING_V73_SYNTHETIC_ALL_ASSERTIONS_PASS
```

Проверяются границы окна `[начало; конец)` по Europe/Moscow, произвольный период, валидация дат, реестры, технические и вероятные дубли, конфликт полей, одновременные разные записи, source conflict, устаревшие решения, неполное покрытие и запрет автоматического delete/replace.

## 8. Запуск браузерных интеграционных тестов

### 8.1. Подготовка

```bash
python3 -m pip install -r tests/requirements.txt
```

Тесты используют только локальные HTTP-стенды и синтетические данные. Не задавать production URL вручную. Для evidence выбрать каталог вне исходников:

```bash
export MYCLIO_TEST_EVIDENCE_DIR=/tmp/myclio-handoff-evidence
mkdir -p "$MYCLIO_TEST_EVIDENCE_DIR"
```

### 8.2. Путь к Chromium в текущем laboratory harness

Скрипты Linux ищут самый новый путь по шаблону:

```text
/opt/ms-playwright/chromium-*/chrome-linux64/chrome
```

Если Chromium установлен иначе, следующему разработчику нужно вынести путь в переменную окружения во всех трёх harness либо адаптировать поиск к своей среде. Это известное ограничение переносимости тестов, а не скрытая зависимость пользовательского EXE.

### 8.3. Полные сценарии на Release DLL

```bash
python3 tests/run_production22_integration.py
python3 tests/run_inbound_integration.py
python3 tests/run_panel_integration.py
```

Последняя команда запускает все 19 сценариев последовательно. Для отдельного сценария:

```bash
MYCLIO_TEST_FLOWS=automatic-period python3 tests/run_panel_integration.py
```

Доступные имена:

```text
normal
degraded
unknown
save-error
time-block
direction-guard
update-unknown
update-mutation
update-date
duplicates
single-two-way
outbound-unknown
outbound-transport-retry
two-way-batch
automatic-period
coverage-source
coverage-target
batch-failure-progress
myclio-review-visible
```

Можно передать несколько через запятую, например:

```bash
MYCLIO_TEST_FLOWS=automatic-period,outbound-unknown,outbound-transport-retry,update-mutation \
python3 tests/run_panel_integration.py
```

Фикстуры используют декабрь 2026 года и подменённое время `MYCLIO_TEST_NOW_UTC`; это намеренно, чтобы сценарии были воспроизводимы после наступления реальных дат.

### 8.4. Холодная проверка приложенного Windows EXE

Лабораторный harness поддерживает запуск EXE через Wine. Типовой шаблон:

```bash
export MYCLIO_TEST_WINDOWS_EXE="$PWD/MYCLIO-DIKIDI-Panel.exe"
export MYCLIO_TEST_WINE=/полный/путь/к/wine
export MYCLIO_TEST_WINESERVER=/полный/путь/к/wineserver
export MYCLIO_TEST_WINE_PREFIX_ROOT=/tmp/myclio-wine-prefixes
export MYCLIO_TEST_WINDOWS_CHROME=/полный/путь/к/chrome
export MYCLIO_TEST_HOST_CHROME=/полный/путь/к/host-chrome
export MYCLIO_TEST_FLOWS=automatic-period
python3 tests/run_panel_integration.py
```

Ожидаемые маркеры:

```text
PANEL_AUTOMATIC_PERIOD_PASS
PANEL_V73_WINDOWS_EXECUTABLE_SUITE_PASS
```

Wine-проверка является дополнительной лабораторной проверкой Windows binary. Она не заменяет приёмку на реальном Windows 10/11 с штатным Chrome.

## 9. Архитектура текущего .NET POC

| Файл | Ответственность |
|---|---|
| `src/Program.cs` | Запуск режимов, поиск/запуск отдельного Chrome, CDP через `ClientWebSocket`, чтение видимого DIKIDI journal, автоматический выбор дат, детализация и повторное чтение. |
| `src/PanelBridge.cs` | Постоянное состояние панели, Refresh, две очереди, решения пользователя, одиночные и пакетные операции, mapping, результаты и блокировки. |
| `src/PanelServer.cs` | Loopback-only Kestrel API панели, случайный `X-Panel-Key`, Host check, CSP, JSON-ответы с фиксированным `Content-Length`. CORS не включён. |
| `src/ProductionBridgeRollingAccess.cs` | Операции rolling-панели: чтение MYCLIO, подготовка форм, один Save, DIKIDI create на видимой тестовой форме, recovery и read-back. |
| `src/ProductionBridge.cs` | Базовый защищённый POC и централизованный MYCLIO Save; прежний контролируемый контур. |
| `src/ProductionBridgePanelAccess.cs` | Узкий адаптер панели к базовому POC; содержит `PanelVersion = 7.3`. |
| `src/RollingSync.cs` | Модель окна, нормализация/классификация, покрытие, реестры, сравнение и правила связей. |
| `src/RollingSyntheticTests.cs` | Автономные модульные проверки без внешних систем. |
| `src/StagingServer.cs` | Локальный MYCLIO-имитатор только для self-test. |
| `src/TwoTabBridge.cs` | Прежний двухвкладочный STAGING_V4 контур. |
| `src/StartupDiagnostics.cs` | Локальная диагностика запуска и Windows MessageBox при фатальной ошибке. |
| `src/panel/*` | Автономный интерфейс панели и локальные шрифты. |
| `src/staging/*` | Синтетические ресурсы интерфейса MYCLIO, не боевой бэкенд. |

### 9.1. Браузерный принцип

- Отдельный Chrome с постоянным профилем для production-запуска и временным изолированным профилем для self-test.
- CDP подключается только к локальному debugging port.
- Команды выполняются через `Runtime.evaluate` с `returnByValue=true`, `awaitPromise=false`, `userGesture=false`.
- Для DIKIDI используются видимый журнал, `data-record-id`, видимый календарь и карточки; скрытые сетевые API DIKIDI не являются каналом синхронизации.
- Автоматический обход дат подтверждает `journal_date` до чтения и после него. Пустой день засчитывается только после подтверждения даты.
- Два чтения grid сравниваются по ID и нормализованным полям. Конфликт двух вариантов одного ID блокирует перенос.
- MYCLIO в текущем POC также заполняется и сохраняется через видимый UI; production-мост не отправляет прямые команды записи в `api/manage.php`.

### 9.2. Очереди и решения

Реестры текущего POC:

- `New` — есть в DIKIDI, нет в MYCLIO;
- `MyclioNew` — есть в MYCLIO, нет в DIKIDI;
- `Review` — совпадения, технические дубли, конфликты и нечитаемые DIKIDI-позиции;
- `MyclioReview` — отменённые/неполные/завершённые MYCLIO-записи и неподтверждённые связи;
- `Linked` — подтверждённые связи;
- `Outside` — вне выбранного окна.

Решения по записи: `undecided`, `skip`, `include`. «Не переносить» меняет только локальное решение; «Вернуть» отменяет его. Направление MYCLIO для DIKIDI → MYCLIO выбирает пользователь; автоматической подстановки нет.

Пакеты запускаются только фразой `ДОБАВИТЬ ВСЁ`, обрабатываются последовательно и независимо для двух направлений. При первой ошибке текущая запись получает ERROR, последующие — NOT_RUN. Повторный вызов во время активной операции отклоняется.

Статусы текущего пакета: QUEUED, SUCCESS, ERROR, NOT_RUN; дополнительно ALREADY_EXISTS и UPDATED для соответствующих существующих контуров. Они **не эквивалентны полному набору состояний ТЗ** RECEIVED, WAITING_DETAILS, READY, PROCESSING, VERIFYING, SYNCED, NO_CHANGE, RETRY_SCHEDULED, NEEDS_REVIEW, CONFLICT, UNKNOWN, BLOCKED, SUPERSEDED, CANCELLED_BEFORE_SEND.

### 9.3. Mapping и антиэхо

Ключевые поля постоянной связи:

```json
{
  "myclio_id": "synthetic-myclio-id",
  "dikidi_id": "synthetic-dikidi-id",
  "confirmed_by_read_back": true,
  "created_by_direction": "myclio_to_dikidi"
}
```

Это поясняющий пример с синтетическими ID, не JSON Schema и не полный canonical base. Фактический JSON может содержать дополнительные технические поля.

Успех признаётся только после отдельного read-back нового ID и полей. При следующем Refresh подтверждённая связь и технический маркер исключают обратную копию. Таймер сам по себе антиэхо не обеспечивает.

Ограничение: нет полноценных `canonical base`, обеих revisions, атомарного журнала связей, tenant-scoped uniqueness и полного conflict engine из разделов 5–8 ТЗ.

### 9.4. Что текущий POC не переносит

- деньги и стоимость как финансовую операцию;
- оплату;
- вознаграждение;
- отметку «Услуга оказана»;
- пароли, cookies, токены и коды 2FA;
- лишние личные заметки, фото и прочие не требуемые механикой данные.

Существующие записи в пакетном контуре не изменяются, не отменяются, не заменяются и не удаляются. Отдельный старый update MYCLIO допускается только для явно выбранной записи, после подтверждения и с сохранением прежнего MYCLIO ID и финансовых полей.

## 10. Фактическое соответствие исходному ТЗ

Статусы ниже относятся к текущему POC и его доказательствам, а не к планам.

| Раздел ТЗ | Статус | Сделано и чего не хватает |
|---|---|---|
| 1. Восстановление работ | **ЧАСТИЧНО / НЕ ПОВТОРЯЛОСЬ** | Исходная инвентаризация сохранена в ТЗ. В этом цикле старые серверные исходники и Timeweb повторно не инвентаризировались; никакие исторические компоненты не отключались. |
| 2. Обязательный результат | **ЧАСТИЧНО** | Двунаправленное создание новых записей доказано на mock/STAGING, но реализация .NET + CDP вместо целевого Python + Playwright. Реальный DIKIDI-адаптер не подтверждён. |
| 3. Потоки и объекты | **ЧАСТИЧНО** | Создание новых записей в обе стороны, time block и отдельный update MYCLIO есть. Полных update/cancel/status/lead→booking/миграции и правил нескольких услуг по ТЗ нет. Деньги не переносятся. |
| 4. Архитектура и интерфейсы | **ЧАСТИЧНО** | Есть отдельные классы, панель, CDP-адаптер и mock UI. Нет Python-ядра, SQLite, миграций, формальных адаптеров observe/lookup/create/update/cancel/verify и согласованного CRM gateway. |
| 5. Контракт и mapping | **ЧАСТИЧНО** | Persistent mapping, read-back, защита от echo и неоднозначного read-back реализованы. Нет JSON Schema, tenant, canonical base, полных revisions, устойчивого idempotency key и конфликт-движка. |
| 6. MYCLIO → DIKIDI | **ЧАСТИЧНО** | На STAGING есть явное создание, один Save, новый ID, read-back и mapping. Нет версионированного входного события, предварительной durable queue, lease, update/cancel и автоматического режима LIVE. |
| 7. DIKIDI → MYCLIO | **ЧАСТИЧНО** | Автоматический диапазон, покрытие, две очереди, явное создание и read-back есть. Нет устойчивого scan journal/checkpoint, фонового планировщика, связанного update/cancel и гарантированного outbox антиэхо на стороне CRM. |
| 8. Очередь и режимы | **ЧАСТИЧНО / В ОСНОВНОМ НЕ СДЕЛАНО** | Есть ручная последовательная пакетная обработка и видимые статусы. Нет SQLite queue, lease, recovery после рестарта, всех режимов MOCK/DRY_RUN/ASSISTED/LIVE/PAUSED, дневного лимита 10, Retry-After и circuit breaker. |
| 9. Управление и безопасность | **ЧАСТИЧНО** | Есть отдельная локальная панель, явные подтверждения, loopback key/Host/CSP, read-only блокировки. Нет интеграции с RBAC CRM, tenant/scope, защищённого production admin UI, политики хранения/ретенции и полного аудита/уведомлений владельца. |
| 10. Q01–Q42 | **ЧАСТИЧНО** | Полный набор не выполнен. Ниже каждый Q отмечен отдельно; отсутствие запуска не скрывается общим числом 19 PASS. |
| 11. Этапы A–F | **В РАБОТЕ, НЕ ЗАВЕРШЕНО** | Текущий POC можно использовать как референс механики для B–D, но он не закрывает целевые этапы. Разбор следующих задач — в разделе 15. |
| 12. Комплект результата | **HANDOFF POC СДЕЛАН; ЦЕЛЕВОЙ КОМПЛЕКТ НЕ СДЕЛАН** | Есть один ZIP текущего POC, исходники, тесты, стенд, документы и SHA. Для итогового ТЗ ещё нужны Python-реализация, lock-файл, схемы, миграции и полный TEST_REPORT Q01–Q42. |
| 13. Интеграция MYCLIO | **NOT_RUN** | Боевой deployment, резервная точка интеграции, закрытый авторизованный DIKIDI-стенд, пилот и LIVE-приёмка не выполнялись. |
| 14. Команда другому чату | **СОХРАНЕНО** | Исходная команда остаётся в неизменённом ТЗ. Настоящий HANDOFF добавляет фактический текущий контекст и не заменяет её. |

## 11. Фактические проверки текущего POC

Полные условия и свойства каждого теста находятся в `ПРОВЕРКА.md`. Здесь сведены маркеры, чтобы следующий разработчик мог сопоставить их с выводом harness.

### 11.1. Девятнадцать сквозных сценариев

Все перечисленные сценарии ранее прошли на Release DLL и на Windows EXE с SHA-256 `7f5d0a0b…8797`; Windows-набор выполнен одним непрерывным прогоном. Это синтетический STAGING, не LIVE.

| № | Сценарий | PASS-маркер |
|---:|---|---|
| 1 | Основной постоянный сценарий | `PANEL_V73_PERSISTENT_FULL_FLOW_PASS` |
| 2 | Деградация чтения и восстановление покрытия | `PANEL_V73_CARD_AND_COVERAGE_RECOVERY_PASS` |
| 3 | UNKNOWN при создании MYCLIO | `PANEL_V73_UNKNOWN_RECOVERY_PASS` |
| 4 | Ошибка сохранения и продолжение работы | `PANEL_V73_SAVE_ERROR_RECOVERY_PASS` |
| 5 | Блокировка времени и телефон мастера | `PANEL_V73_TIME_BLOCK_PASS` |
| 6 | Пустое/неподходящее направление MYCLIO | `PANEL_V73_DIRECTION_GUARD_PASS` |
| 7 | UNKNOWN при отдельном update MYCLIO | `PANEL_V73_UPDATE_UNKNOWN_PASS` |
| 8 | Ручное изменение update-формы и 40 чтений JSON | `PANEL_V73_UPDATE_MUTATION_PASS` |
| 9 | Перенос существующей MYCLIO-записи на другую дату с тем же ID | `PANEL_V73_UPDATE_DATE_PASS` |
| 10 | Дубли, side-by-side сравнение и явное исправление | `PANEL_V73_DUPLICATE_REVIEW_PASS` |
| 11 | Одиночный перенос новых записей в обе стороны | `PANEL_TWO_WAY_SINGLE_PASS` |
| 12 | UNKNOWN при создании DIKIDI | `PANEL_DIKIDI_UNKNOWN_PASS` |
| 13 | Независимые пакеты «Добавить всё» | `PANEL_TWO_WAY_ADD_ALL_PASS` |
| 14 | Автоматическое чтение всех дат выбранного периода | `PANEL_AUTOMATIC_PERIOD_PASS` |
| 15 | Неполное покрытие источника | `PANEL_COVERAGE_SOURCE_TWO_WAY_PASS` |
| 16 | Неполное покрытие цели | `PANEL_COVERAGE_TARGET_TWO_WAY_PASS` |
| 17 | Прогресс пакета и ERROR/NOT_RUN на первой ошибке | `PANEL_BATCH_ERROR_PROGRESS_PASS` |
| 18 | Видимые read-only MYCLIO-блокировки | `PANEL_MYCLIO_REVIEW_VISIBLE_PASS` |
| 19 | Транспортный дубль DIKIDI без ложного SUCCESS/mapping | `PANEL_DIKIDI_TRANSPORT_DUPLICATE_GUARD_PASS` |

Дополнительные доказанные свойства:

- 40 повторных строгих чтений большого `/api/state` после восстановления: валидный JSON, нулевой Save;
- один `save.click()` при моделируемом browser transport retry: два новых ID приводят к ERROR, без mapping и автоматического удаления;
- ошибки JavaScript и неожиданные HTTP ≥ 400 в проверенных панельных сценариях: 0;
- узкий экран 390 px: основные действия остаются доступными;
- после сценариев тестовые процессы закрыты, посторонний Chromium на CDP-порту 9222 не затрагивался.

### 11.2. Семь прежних production22 регрессий

```text
PRODUCTION22_V62_SELECT_SECOND_PASS
PRODUCTION22_V62_UNKNOWN_RECOVERY_PASS
PRODUCTION22_V62_CANCEL_SELECTION_PASS
PRODUCTION22_V62_WRONG_CONFIRMATION_PASS
PRODUCTION22_V62_OCCUPIED_DAY_GUARD_PASS
PRODUCTION22_V62_MANUAL_MUTATION_GUARD_PASS
PRODUCTION22_V62_REPEAT_RUN_PASS
```

### 11.3. Две прежние two-tab регрессии

```text
TWO_TAB_V4_NORMAL_PASS
TWO_TAB_V4_UNKNOWN_RECOVERY_PASS
```

### 11.4. Границы доказательств

Эти PASS не подтверждают:

- реальные авторизованные DIKIDI calendar/create locators;
- LIVE create/update/cancel в настоящих MYCLIO и DIKIDI;
- отключение штатных MYCLIO-уведомлений, FCM, push или Google Calendar;
- штатный полный UI-flow с Windows Chrome пользователя;
- выполнение всех Q01–Q42;
- готовность Python + Playwright продукта;
- отсутствие непокрытых дефектов.

Запрошенный ранее LIVE-тест солярия 28.12.2026 на 20:00 и 20:30 **не выполнен и не должен значиться проверенным**.

## 12. Матрица Q01–Q42 по фактическим доказательствам

Обозначения:

- **PASS (STAGING)** — критерий проверен на синтетическом стенде текущим POC; LIVE этим не доказывается.
- **PARTIAL** — проверена только часть критерия или есть вспомогательный механизм, но полный сценарий не выполнен/не реализован.
- **NOT_RUN** — полный контрольный сценарий не выполнялся; соответствующая функция может отсутствовать.
- **FAIL** — итоговый провал критерия. В финальном наборе известные ранее дефекты были исправлены и перепроверены, поэтому отдельного текущего FAIL нет; это не доказывает отсутствие новых ошибок.

| ID | Статус | Доказательство или незакрытый пробел |
|---|---|---|
| Q01 | **PASS (STAGING)** | MYCLIO → DIKIDI: одиночное и пакетное создание, один Save, новый DIKIDI ID, отдельный read-back полей. |
| Q02 | **PASS (STAGING)** | DIKIDI → MYCLIO: одиночное и пакетное создание, ручное направление, новый MYCLIO ID, read-back полей. |
| Q03 | **NOT_RUN** | Нет MYCLIO → DIKIDI update связанной записи при переносе/смене услуги, мастера и длительности. |
| Q04 | **PARTIAL** | DIKIDI → MYCLIO: проверены перенос даты с тем же ID и явное исправление конфликта; полная матрица услуги/мастера/длительности не закрыта. |
| Q05 | **NOT_RUN** | Отмена MYCLIO → DIKIDI не реализована в двунаправленном контуре. |
| Q06 | **NOT_RUN** | Явная отмена DIKIDI → MYCLIO не реализована; исчезновение строки отменой не считается. |
| Q07 | **PARTIAL** | Недопустимые/отменённые/неявочные/завершённые позиции видимы и read-only; полной двунаправленной таблицы совместимых статусов и её тестов нет. |
| Q08 | **PARTIAL** | Неполные MYCLIO-записи не предлагаются к переносу; заявки всех каналов, WAITING_DETAILS и отдельный тип заявки без слота не реализованы. |
| Q09 | **NOT_RUN** | Цепочка lead_id → booking_id и предотвращение второй карточки не реализованы. |
| Q10 | **PARTIAL** | Повторный запуск и Refresh не создают дубль при подтверждённой связи; версионированное событие MYCLIO и replay event_id не реализованы. |
| Q11 | **PASS (STAGING)** | Повторные чтения DIKIDI и Refresh используют устойчивые ID/mapping; дубли не создаются, source conflict блокируется. |
| Q12 | **PASS (STAGING)** | После MYCLIO → DIKIDI и нового Refresh обратная очередь пуста, запись находится в Linked. |
| Q13 | **PASS (STAGING)** | После DIKIDI → MYCLIO и Refresh не появляется обратная копия в DIKIDI. |
| Q14 | **NOT_RUN** | Подлинное последующее редактирование после echo не проходит полный обратный update-контур. |
| Q15 | **NOT_RUN** | Параллельное редактирование разных полей относительно canonical base не реализовано; ручное сравнение само по себе не закрывает тест. |
| Q16 | **PARTIAL** | Конфликт полей показывается и требует явного решения; параллельные revisions и запрет last-write-wins на уровне двух живых адаптеров не проверены. |
| Q17 | **NOT_RUN** | Сценарий «отмена против переноса» не реализован. |
| Q18 | **PARTIAL** | Ручное изменение формы и устаревшее локальное решение блокируют Save; полноценная source_revision/optimistic concurrency отсутствует. |
| Q19 | **NOT_RUN** | Tenant isolation и одинаковые ID в разных салонах не реализованы/не проверены; совпадение только по имени не используется как подтверждённая связь. |
| Q20 | **PARTIAL** | Точные каталоги, пустое направление и неподходящие справочники блокируют Save; единый статус NEEDS_REVIEW и полный resource mapping не реализованы. |
| Q21 | **PARTIAL** | Две разные записи в одно время не считаются дублем; полный конфликт DIKIDI и сохранение решения оператора для обеих заявок не проверены. |
| Q22 | **NOT_RUN** | Нет устойчивой задачи с ограниченным автоматическим retry после сбоя до внешней операции; ручное восстановление через Refresh не эквивалентно Q22. |
| Q23 | **PASS (STAGING)** | Для обеих сторон после потери ответа выполняется read-back без повторного Save; отдельный transport-retry тест блокирует ложный SUCCESS при двух ID. |
| Q24 | **PARTIAL** | Изменение подготовленной MYCLIO-формы блокирует Save; полный контроль внешнего редактирования во время операции на обеих системах не реализован. |
| Q25 | **NOT_RUN** | Есть запрет одновременной операции панели, но нет параллельных workers, lease и восстановления durable queue после рестарта. |
| Q26 | **PARTIAL** | Неполное покрытие блокирует Save и не приводит к отмене; pagination/checkpoint и их восстановление не реализованы. |
| Q27 | **PARTIAL** | Исчезновение строки не вызывает автоматическую отмену; отдельные сценарии фильтра и смены диапазона с доказательством отсутствия ложной отмены не оформлены как Q27. |
| Q28 | **NOT_RUN** | Дневной лимит 10 создаваемых DIKIDI-записей, его сохранение при перезапуске и видимое превышение не реализованы. |
| Q29 | **PARTIAL** | UNKNOWN/read-back без слепого retry проверен; таймауты 429/503, Retry-After, ограниченные повторы и circuit breaker не реализованы. |
| Q30 | **PARTIAL** | Отсутствие ожидаемых страниц/доступа останавливает операции; отдельные CAPTCHA/2FA/блокировка, PAUSED и уведомление владельца не проверены как полный сценарий. Обхода нет. |
| Q31 | **PARTIAL** | Нечитаемые карточки, source conflict и изменённая форма дают fail closed; системный набор mutations реального UI и защита всех полей не завершены. |
| Q32 | **NOT_RUN** | Старый webhook/Google echo и единый mapping с ними не проверялись; старые контуры не отключались. |
| Q33 | **PARTIAL** | Self-test выполняется только на локальном стенде, запись требует явного подтверждения; полноценных режимов MOCK/DRY_RUN/PAUSED с общей политикой нет. |
| Q34 | **PARTIAL** | Проверены локальный ключ, Host и отказ неавторизованного API-запроса; RBAC, salon scope, replay protection CRM и аудит запрета не реализованы. |
| Q35 | **PARTIAL** | Тесты и пакет используют синтетические данные, секреты/профили в ZIP не включаются. Штатные уведомления MYCLIO не отключены, политика клиентских уведомлений перед LIVE не проверена. |
| Q36 | **PARTIAL** | Проверены Europe/Moscow и границы окна; полный набор часовых поясов, границы суток и варианты длительности/нескольких услуг не закрыты. |
| Q37 | **PARTIAL** | Refresh без Save, реестр совпадений, явный выбор mapping и подтверждённые пакеты есть; отдельная согласованная историческая миграция и полный dry-run отчёт не реализованы. |
| Q38 | **PARTIAL** | Панель переживает ошибку чтения и восстанавливается; независимость реальных CRM, сайта и трёх приложений при недоступном DIKIDI на production не проверялась. |
| Q39 | **PARTIAL** | Чистый холодный запуск из ZIP и восстановление после ошибок проверены; аварийная PAUSED с durable queue/recovery отсутствует. |
| Q40 | **PARTIAL** | Записи разложены по реестрам, пакет показывает QUEUED/SUCCESS/ERROR/NOT_RUN; полного устойчивого журнала всех событий и итоговой сверки ТЗ нет. |
| Q41 | **NOT_RUN** | Внешний визит и сайт-заявка одного клиента, неоднозначность и запрет слияния по телефону как полный lead-сценарий не реализованы. |
| Q42 | **PASS (СТАТИЧЕСКИ)** | В рабочем POC нет адаптеров API DIKIDI, Google Sheets или Google Calendar как канала синхронизации; production Save выполняется через видимый UI. Упоминания Google в staging UI не являются рабочим каналом моста. |

**Итог без выдуманной оценки:** 7 PASS, 22 PARTIAL, 13 NOT_RUN, 0 FAIL в этой ручной матрице. Это количество закрытых критериев, а не процент готовности и не баллы по шкале ТЗ. PARTIAL не засчитывать как PASS.

## 13. Минимальный будущий контракт MYCLIO

Это **предлагаемый контракт для согласования**, а не утверждение, что такой API уже существует. До интеграции сверить его с актуальной CRM в управляющем контуре. Не подключать worker напрямую к `bookings.json`, `manage-events.json`, SQLite/БД или файлам production MYCLIO.

### 13.1. Обязательные свойства шлюза

1. Аутентификация, TLS, минимальная роль и `tenant_id`/scope салона.
2. Валидация JSON Schema, размера, типов, времени и допустимых операций.
3. Версионированные события с устойчивым `event_id`, `source_revision` и курсором; повторная доставка допускается, повторный эффект — нет.
4. Для чтения диапазона — явные `complete`, `next_cursor`, ошибки и покрытие; неполная страница не подтверждает checkpoint.
5. Для входящей команды — `operation_id` и устойчивый `idempotency_key`; ответ содержит реально сохранённый CRM ID и revision.
6. Отдельный read-back по CRM ID. Успешный HTTP-код без сверки сохранённой записи недостаточен.
7. Событие, порождённое входящей командой робота, сохраняет `origin`, `correlation_id` и `causation_id`, чтобы не вернуться обратной копией.
8. Технический статус синхронизации не должен создавать новое бизнес-изменение записи.
9. Безопасные коды ошибок без ПД и секретов; аудит роли, scope, replay и отказов.
10. Финансовые поля, оплата и вознаграждение не входят в разрешённый record для этого робота.

### 13.2. Нормализованное входное событие MYCLIO → worker

Пример только с синтетическими значениями:

```json
{
  "schema_version": "1.0",
  "tenant_id": "salon-synthetic",
  "event_id": "evt-synthetic-0001",
  "origin": "myclio",
  "entity_type": "booking",
  "source_entity_id": "m-synthetic-1",
  "source_revision": "7",
  "operation": "upsert",
  "observed_at": "2026-12-22T06:00:00Z",
  "correlation_id": "corr-synthetic-0001",
  "causation_id": null,
  "record": {
    "booking_id": "m-synthetic-1",
    "lead_id": null,
    "client_ref": "client-synthetic-1",
    "client_name": "ТЕСТ — НЕ РЕАЛЬНЫЙ КЛИЕНТ",
    "client_phone": "+70000000001",
    "service_ids": ["service-synthetic-1"],
    "staff_id": "staff-synthetic-1",
    "resource_id": null,
    "start_at": "2026-12-24T20:00:00+03:00",
    "end_at": "2026-12-24T20:30:00+03:00",
    "state": "planned"
  }
}
```

Правила:

- `operation`: только согласованные `upsert` и `cancel`; неполная заявка не должна превращаться в фиктивный визит.
- `state`: ограниченный enum и отдельная таблица совместимости; неизвестное значение — NEEDS_REVIEW.
- Время всегда содержит offset; зона бизнес-правил — Europe/Moscow.
- `service_ids`, `staff_id`, `resource_id` — только подтверждённые справочные ID, не сопоставление по одному имени.
- `client_name`/`client_phone` передаются только если действительно нужны для разрешённой операции; в логах использовать `client_ref` или маску.
- Дополнительные поля по умолчанию отклоняются или явно игнорируются по схеме; нельзя незаметно расширять состав ПД.

### 13.3. Результат принятия команды MYCLIO

```json
{
  "schema_version": "1.0",
  "operation_id": "op-synthetic-0001",
  "idempotency_key": "salon-synthetic:m-synthetic-1:7:upsert:inbound",
  "status": "SYNCED",
  "entity_id": "m-synthetic-inbound-1",
  "source_revision": "12",
  "external_id": "d-synthetic-1",
  "verified_at": "2026-12-22T06:01:00Z",
  "attempt_count": 1,
  "safe_error_code": null,
  "next_attempt_at": null
}
```

`SYNCED` допустим только после read-back сохранённой CRM-записи. Для неизвестного результата использовать UNKNOWN/NEEDS_REVIEW, а не новый Create. Минимальные безопасные ошибки: `VALIDATION`, `UNAUTHORIZED`, `SCOPE_DENIED`, `REPLAY`, `STALE_REVISION`, `UNKNOWN_REFERENCE`, `CONFLICT`, `TEMPORARILY_UNAVAILABLE`, `UNKNOWN_RESULT`.

### 13.4. Минимальный mapping registry

```json
{
  "schema_version": "1.0",
  "tenant_id": "salon-synthetic",
  "myclio_booking_id": "m-synthetic-1",
  "dikidi_booking_id": "d-synthetic-1",
  "canonical_base_hash": "sha256-of-normalized-approved-base",
  "myclio_revision": "7",
  "dikidi_fingerprint": "normalized-visible-state-hash",
  "origin": "myclio",
  "state": "CONFIRMED",
  "confirmed_at": "2026-12-22T06:01:00Z",
  "last_correlation_id": "corr-synthetic-0001"
}
```

Хранить устойчиво историю связей, не только последнюю строку. Уникальность как минимум по `(tenant_id, myclio_booking_id)` и `(tenant_id, dikidi_booking_id)`; неоднозначная пара требует ручного решения. Хэши не должны становиться способом скрытого хранения ПД в открытых логах.

### 13.5. Минимальные логические операции MYCLIO-адаптера

Названия условны; важен контракт, а не конкретный URL:

| Операция | Вход | Обязательный результат |
|---|---|---|
| `read_events` | tenant, cursor, limit, scope | events, next_cursor, high_watermark, complete, safe errors |
| `read_snapshot` | tenant, range, cursor | normalized records, покрытие/полнота, next_cursor |
| `apply_inbound` | tenant, normalized command, idempotency key, role/scope | operation_id, CRM ID, revision, status |
| `read_back` | tenant, CRM ID, expected revision при наличии | фактически сохранённая normalized record |
| `report_sync_status` | operation_id, external ID, status, correlation | аудит без нового бизнес-события и без обратного echo |

## 14. Целевая архитектура, которую ещё предстоит реализовать

Целевой стек по ТЗ: **Python 3.11+, Playwright с зафиксированными зависимостями, SQLite с миграциями и возможностью последующего переноса на PostgreSQL**. Текущий C# можно использовать как поведенческий референс, но не как доказательство готовности нового стека.

### 14.1. Компоненты

| Компонент | Что должен делать |
|---|---|
| `core/models.py` | Canonical booking/lead/event/result, enums, timezone-aware время, валидация. |
| `core/queue.py` | Обе очереди, атомарные переходы, lease, retry schedule, recovery после рестарта. |
| `core/worker.py` | Один контролируемый жизненный цикл задачи, pause/stop, отсутствие слепых повторов. |
| `core/mapping.py` | Устойчивые связи, canonical base, revisions/fingerprints, уникальность, история. |
| `core/reconcile.py` | NO_CHANGE, новые, совпадения, конфликты, расхождения и покрытие. |
| `core/policy.py` | Режимы, права, лимиты, допустимые поля/статусы, пилот до 10 create в DIKIDI в сутки. |
| `core/audit.py` | Обезличенный аудит событий, решений, переходов и отказов. |
| `adapters/mock_crm` | Полный локальный CRM-контракт на синтетических данных. |
| `adapters/myclio` | Согласованный защищённый gateway, без прямой записи в production-хранилища. |
| `adapters/mock_dikidi` | Локальный браузерный кабинет со стабильными ID и всеми тестовыми сбоями. |
| `adapters/dikidi_browser` | Playwright observe/lookup/create/update/cancel/verify только через разрешённый обычный UI. |
| `storage/migrations` | Версионированные SQLite migrations, транзакции и восстановление. |
| `contracts` | JSON Schema event/result/mapping/snapshot; примеры и negative tests. |
| `tests` | Unit, integration, browser и fixtures; все Q01–Q42 с отдельными маркерами. |

### 14.2. Минимальная модель устойчивой задачи

До внешнего действия задача уже должна быть сохранена со статусом RECEIVED/READY, направлением, tenant, source ID/revision, operation, idempotency key и безопасным payload. Затем:

1. Атомарный claim и lease.
2. Проверка режима, прав, лимита, mapping и более свежей revision.
3. Чтение актуальной цели и проверка покрытия/конфликтов.
4. Не более одного внешнего действия для attempt; переход VERIFYING.
5. Read-back и сравнение нормализованных полей.
6. Атомарное сохранение mapping/base/audit и SYNCED только после подтверждения.
7. При потере ответа — UNKNOWN/read-back; если однозначность недостижима, NEEDS_REVIEW без нового Create.
8. При рестарте lease не должен разрешать слепой повтор уже отправленной операции.

### 14.3. Режимы

| Режим | Обязательное поведение |
|---|---|
| MOCK | Только локальные имитаторы; внешние записи выключены. Режим по умолчанию. |
| DRY_RUN | Только план, классификация и расхождения; ноль внешних Save. |
| ASSISTED | Внешнее действие только после явного подтверждения оператора. |
| LIVE | Автоматический worker только после отдельной приёмки и разрешения владельца. |
| PAUSED | Новые внешние действия запрещены; очередь, mapping и audit сохраняются. Начатая операция завершается контролируемо или становится UNKNOWN. |

Переключение режима должно аудироваться и проверять роль. Наличие слова `LIVE` в конфигурации само по себе не означает готовность адаптера.

## 15. Конкретный план продолжения A–F

### A. Инвентаризация и контракты

- Проверить наличие более новых исходников Universal Bridge и актуальное состояние MYCLIO; не создавать дубликат существующего решения.
- Зафиксировать единственный владелец mapping и перечень активных старых каналов webhook/Google. Не отключать их без отдельной приёмки.
- Согласовать canonical model, JSON Schema event/result/mapping/snapshot, статусы, timezone, lead→booking и справочники ID.
- Оформить threat model, матрицу ролей/scope, политику минимизации ПД и уведомлений.
- Разрешённые входы: только synthetic fixtures. Результат этапа — reviewed contracts, а не подключение к LIVE.

### B. Ядро, SQLite и mock CRM/DIKIDI

- Создать Python-пакет с зафиксированными зависимостями и воспроизводимой установкой.
- Реализовать migrations, durable queue обеих сторон, lease, idempotency, mapping, canonical base, audit и recovery.
- Сделать mock CRM gateway и mock DIKIDI UI; заложить нестабильные ответы, повторные события, пагинацию, UNKNOWN и смену DOM.
- Покрыть unit/integration тестами атомарность, рестарт, повторную доставку, лимиты и отсутствие тихой потери.

### C. Playwright и симметричные операции

- Реализовать `dikidi_browser` сначала против mock UI: observe, lookup, create, update, cancel, verify.
- Добавить строгие ожидания, подтверждение выбранной даты, стабильные ID, read-back и fail closed при неожиданном UI.
- Реализовать MYCLIO adapter к локальному/mock gateway с версионированными событиями, CRM ID/revision и антиэхо origin/correlation.
- Проверить создание, перенос, изменение полей, отмену и допустимые статусы в обе стороны только на стенде.

### D. Конфликты, режимы и эксплуатационная защита

- Реализовать NO_CHANGE, CONFLICT, NEEDS_REVIEW, разные/одинаковые поля, cancel против move и stale revision.
- Ввести MOCK/DRY_RUN/ASSISTED/LIVE/PAUSED, RBAC/scope, replay protection, аудит решений.
- Добавить пилотный лимит до 10 новых DIKIDI-записей в сутки с сохранением при перезапуске, частоту наблюдения, Retry-After и circuit breaker.
- Добавить обезличенные метрики/уведомления владельцу о росте очереди, UNKNOWN, CONFLICT, авторизации и неполном покрытии.
- Проверить, что сайт, CRM, приложения и журнал не зависят от доступности worker/DIKIDI.

### E. Полные Q01–Q42 и упаковка

- Для каждого Q создать отдельную воспроизводимую команду, synthetic fixture, ожидаемый результат и обезличенный журнал.
- Не объединять десятки критериев в один непрозрачный PASS. PARTIAL не приравнивать к PASS.
- Выполнить чистую установку, полный набор тестов, аварийную паузу/recovery и холодный запуск из итогового ZIP.
- Приложить lock-файлы, схемы, migrations, mock UI, README/INSTALL/INTEGRATION/SECURITY/RUNBOOK/TEST_REPORT/HANDOFF и SHA256SUMS.

### F. Передача управляющему контуру

- Передать один ZIP и результаты без секретов и реальных ПД.
- Не выполнять боевой deployment самостоятельно.
- Дальше действует только порядок раздела 13 исходного ТЗ: аудит, разрешение DIKIDI, backup/rollback, закрытый стенд, ASSISTED-пилот, независимая приёмка и отдельное разрешение LIVE.

## 16. Блокеры LIVE и обязательные входы для интегратора

| Блокер | Что должен получить/подтвердить интегратор |
|---|---|
| Разрешённость автоматизации | Подтверждение для конкретного аккаунта DIKIDI, разрешённые диапазоны/частота/операции. Никакого обхода ограничений. |
| Реальный UI | Авторизованный осмотр закрытой тестовой среды; актуальные локаторы журнала, календаря, карточек и create/update/cancel; стабильные ID и возможность read-back. |
| CRM gateway | Согласованный защищённый контракт из раздела 13, роль/scope, revisions, cursor, idempotency, read-back и антиэхо. |
| Справочники | Подтверждённые ID услуг, специалистов, ресурсов, филиала, двух кабин солярия и допуслуг; не сопоставлять только по имени. |
| Уведомления | Политика MYCLIO/DIKIDI, отсутствие тестовых сообщений реальным клиентам и задвоения уведомлений. Не предполагать, что FCM/push отключены. |
| Runtime | Поддерживаемый закрытый Python/Playwright worker; отдельное решение, если shared hosting не поддерживает браузер/runtime. Состояние не в `public_html`. |
| Старые контуры | Единый mapping и отсутствие двух одновременно создающих дубли каналов; отключение старых функций только после приёмки. |
| Windows-приёмка POC | Если POC всё ещё нужен пользователю, отдельно проверить приложенный EXE на реальном Windows 10/11 с штатным Chrome, сначала без Save. |
| Пилот | Закрытый стенд, согласованные синтетические данные, малые партии, лимит, ручной контроль и независимая приёмка. |

До снятия соответствующих блокеров сохранять статус **BLOCKED_LIVE_ADAPTER**. Не компенсировать отсутствие доступа выдуманными production endpoints, селекторами или результатами.

## 17. Ненарушаемые правила безопасности

- Не использовать скрытые сетевые интерфейсы DIKIDI.
- Не обходить CAPTCHA, 2FA, блокировки и ограничения.
- Не маскировать робота под человека и не подделывать поведение или отпечатки.
- Не запрашивать основной пароль в чате.
- Не включать пароли, cookies, localStorage/session storage, токены, коды 2FA, browser profiles и скриншоты реальных клиентов в логи, GitHub, отчёты или ZIP.
- Не выполнять массовое чтение чужих данных; только разрешённый салон, диапазон и минимально необходимые поля.
- Не переносить деньги, оплату, вознаграждение и лишние личные данные.
- Не считать исчезновение записи из текущего сканирования отменой.
- Не повторять Save вслепую после потери ответа.
- Не удалять дубли, тестовые LIVE-записи или внешние записи автоматически при откате.
- Не изменять, отменять, заменять или удалять существующие записи в пакетном контуре текущего POC.
- Не утверждать, что штатные серверные уведомления MYCLIO, FCM, push или Google Calendar отключены.
- Не открывать loopback panel/CDP/debug worker наружу; production gateway требует TLS, RBAC, scope, replay/schema/size checks и ротации секретов.
- Хранить рабочее состояние и резервные копии закрыто, с согласованной ретенцией и шифрованием; юридическую допустимость не объявлять без отдельной проверки.

## 18. Приёмка перед любым production-подключением

1. Проверить ZIP, SHA-256, исходники, зависимости, лицензии, уязвимости и результаты тестов.
2. Сверить код с актуальным MYCLIO и реестром; найти существующие функции и не переписывать их без необходимости.
3. Подтвердить разрешение DIKIDI и обследовать реальный UI на закрытом стенде.
4. Создать backup, точку отката и отдельную ветку; выбрать единственного владельца mapping.
5. Повторить применимые Q на разрешённом стенде: create/update/cancel обеих сторон, конфликты, echo, авторизация, pause/recovery и деградация.
6. Выполнить DRY_RUN действующего диапазона и согласовать существующие связи и первичную миграцию отдельно.
7. Запустить ASSISTED-пилот не более 10 создаваемых в DIKIDI записей в сутки либо с меньшим разрешённым лимитом.
8. Проверить отсутствие потерь, дублей, циклов и ложных отмен; проверить сайт, CRM, журнал, приложения и уведомления.
9. LIVE включать только после отдельного согласования владельца и независимой приёмки.
10. При проблеме — PAUSED, сохранить queue/mapping/audit, откатить только интеграционные правки, внешние записи автоматически не удалять.

## 19. Проверка целостности пакета

### 19.1. Linux

Из корня распакованного пакета:

```bash
sha256sum -c SHA256SUMS.txt
```

Проверка исходного ТЗ:

```bash
printf '%s  %s\n' \
  '909c543e9e5b96c65a473ba85808fa8d9fb01b455fcebd1cc6462c8f5b116ece' \
  'ТЗ/MYCLIO_Universal_Bridge_TZ_2026-12-21.md' | sha256sum -c -
```

Проверка EXE:

```bash
printf '%s  %s\n' \
  '7f5d0a0b2ef0daedb860fc0473cbd2026f78c7838b4f3a80ddf702f90ffa8797' \
  'MYCLIO-DIKIDI-Panel.exe' | sha256sum -c -
file MYCLIO-DIKIDI-Panel.exe
```

Проверка самого ZIP до распаковки:

```bash
unzip -t MYCLIO_Universal_Bridge_Передача_разработчику_7.3_POC.zip
```

### 19.2. Windows PowerShell

```powershell
Get-FileHash .\MYCLIO-DIKIDI-Panel.exe -Algorithm SHA256
Get-FileHash .\ТЗ\MYCLIO_Universal_Bridge_TZ_2026-12-21.md -Algorithm SHA256
```

Сверить значения с разделом 3. Для проверки всех внутренних сумм можно использовать `sha256sum -c SHA256SUMS.txt` в Git Bash/WSL либо эквивалентный PowerShell-скрипт.

SHA-256 самого ZIP передаётся отдельно с файлом: хэш архива нельзя поместить внутрь того же архива без изменения его значения.

## 20. Итог для следующего разработчика

Брать за основу **проверенную бизнес-механику и защитные инварианты POC**, но не переносить механически монолитное состояние панели в целевой продукт. Сначала воспроизвести текущий STAGING, затем разработать Python + Playwright/SQLite архитектуру и закрыть Q01–Q42 по этапам A–F.

Текущий пакет достаточен для аудита и продолжения разработки: есть исполняемый POC, полные текущие исходники, локальные стенды, тесты, неизменённое ТЗ, отчёты и явные пробелы. Он **не является готовым автономным роботом по всему ТЗ, LIVE-ready адаптером или разрешением на боевой deployment**.
