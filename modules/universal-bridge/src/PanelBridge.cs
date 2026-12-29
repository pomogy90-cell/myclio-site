using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MyclioSafeInbound;

internal sealed record PanelActionResult(bool Ok, string Error = "", int StatusCode = 409)
{
    internal static PanelActionResult Success() => new(true);
}

/// <summary>Постоянная локальная панель скользящей синхронизации DIKIDI → MYCLIO.</summary>
internal sealed class PanelBridge
{
    private readonly object _sync = new();
    private readonly bool _selfTest;
    private readonly string _dataRoot;
    private readonly string _outputDirectory;
    private readonly string _profile;
    private readonly TaskCompletionSource _shutdown = new(TaskCreationOptions.RunContinuationsAsynchronously);

    private PanelServer? _server;
    private StagingServer? _staging;
    private Process? _chrome;
    private int _port;
    private string _manageUrl = "";
    private string _contentUrl = "";

    private RollingWindow? _window;
    private RollingClassification? _classification;
    private List<ScanResult> _scans = new();
    private List<ImportPlan> _plans = new();
    private JsonArray _skipped = new();
    private JsonObject _initialState = new();
    private Dictionary<string, JsonObject> _decisions = new(StringComparer.Ordinal);
    private Dictionary<string, JsonObject> _recordLinks = new(StringComparer.Ordinal);
    private Dictionary<string, JsonObject> _transferDecisions = new(StringComparer.Ordinal);
    private List<string> _directionOptions = new();
    private ImportPlan? _preparedPlan;
    private string _preparedMode = "";
    private string _preparedInternalId = "";
    private Dictionary<string, string> _staffPhones = new(StringComparer.Ordinal);
    private JsonObject _import = NewImport();
    private JsonObject _browser = new();

    private bool _operationActive;
    private bool _hasScan;
    private bool _needsRefresh = true;
    private string _selectedSourceId = "";
    private string _statusCode = "STARTING";
    private string _statusMessage = "Запускаем отдельный Chrome и локальную панель…";
    private string _errorType = "";
    private string _lastRefreshAt = "";
    private string _operationStartedAt = DateTime.UtcNow.ToString("O");
    private long _operationSequence;
    private string _latestLocalReport = "";

    private string _lastSyncStatus = "NOT_ATTEMPTED";
    private string _lastSyncAt = "";
    private string _lastSyncMessage = "Синхронизация ещё не выполнялась.";
    private List<JsonObject> _lastAdded = new();
    private List<JsonObject> _lastDuplicates = new();
    private List<JsonObject> _lastTransferResults = new();

    private PanelBridge(bool selfTest)
    {
        _selfTest = selfTest;
        _dataRoot = Environment.GetEnvironmentVariable("MYCLIO_DATA_DIR") ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MYCLIO", "DIKIDI-Bridge-Custom-Window");
        _outputDirectory = Environment.GetEnvironmentVariable("MYCLIO_POC_OUTPUT_DIR") ?? Path.Combine(_dataRoot, "Результаты");
        _profile = selfTest
            ? Path.Combine(Path.GetTempPath(), "MYCLIO-PANEL-V73-TEST-" + Guid.NewGuid().ToString("N"))
            : Path.Combine(_dataRoot, "ChromeProfile");
    }

    internal static async Task<int> RunAsync()
    {
        var panel = new PanelBridge(Environment.GetEnvironmentVariable("MYCLIO_POC_ALLOW_LOOPBACK") == "1");
        StartupDiagnostics.Trace(panel._dataRoot, "START panel " + ProductionBridge.PanelVersion);
        return await panel.RunCoreAsync();
    }

    private async Task<int> RunCoreAsync()
    {
        Directory.CreateDirectory(_dataRoot);
        Directory.CreateDirectory(_outputDirectory);
        Directory.CreateDirectory(_profile);
        ProductionBridge.PanelConfigureDataRoot(_dataRoot);
        LoadLastSync();
        LoadDecisions();
        LoadRecordLinks();
        LoadTransferDecisions();
        LoadStaffPhones();

        try
        {
            _server = new PanelServer(this, _selfTest);
            await _server.StartAsync();
            StartupDiagnostics.Trace(_dataRoot, "PANEL_SERVER_READY " + _server.BaseUrl);

            if (_selfTest)
            {
                _staging = new StagingServer(_dataRoot, true);
                await _staging.StartAsync();
                _manageUrl = _staging.ManageUrl;
                _contentUrl = _staging.BaseUrl + "api/content.json";
            }
            else
            {
                _manageUrl = ProductionBridge.PanelProductionManageUrl;
                _contentUrl = ProductionBridge.PanelProductionContentUrl;
            }

            var dikidiUrl = _selfTest
                ? Environment.GetEnvironmentVariable("MYCLIO_POC_START_URL") ?? throw new InvalidOperationException("Не задан тестовый журнал.")
                : Program.DikidiStartUrl;
            if (_selfTest && !Program.IsDikidiJournalPage(dikidiUrl, true))
                throw new InvalidOperationException("Недопустимый адрес тестового журнала.");

            StartupDiagnostics.Trace(_dataRoot, "CHROME_PREPARE");
            var launch = await ProductionBridge.PanelPrepareBrowserAsync(_dataRoot, _profile, _manageUrl, dikidiUrl, _selfTest);
            _chrome = launch.Process;
            _port = launch.Port;
            await Program.WaitForCdp(_port, TimeSpan.FromSeconds(35));
            StartupDiagnostics.Trace(_dataRoot, "CHROME_CDP_READY");
            await ProductionBridge.PanelEnsureTabsAsync(_port, _manageUrl, dikidiUrl, _selfTest);
            _browser = await ProductionBridge.PanelDescribeBrowserAsync(_port, _manageUrl, _selfTest);

            await ProductionBridge.PanelCreatePageAsync(_port, _server.BaseUrl);
            await File.WriteAllTextAsync(Path.Combine(_dataRoot, "panel-runtime.json"), new JsonObject
            {
                ["version"] = ProductionBridge.PanelVersion,
                ["panel_url_without_key"] = _server.BaseUrl,
                ["cdp_port"] = _port,
                ["mode"] = _selfTest ? "SELF_TEST" : "PRODUCTION_PANEL_READ_AND_REVIEW"
            }.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
            await Task.Delay(500);
            await ActivatePanelAsync();
            StartupDiagnostics.Trace(_dataRoot, "PANEL_TAB_READY");
            lock (_sync)
            {
                _statusCode = "READY_EMPTY";
                _statusMessage = "Войдите в MYCLIO и DIKIDI и откройте журнал DIKIDI. Задайте период и нажмите «Обновить»: панель сама последовательно прочитает все его даты.";
            }

            var browserClosed = ProductionBridge.PanelWaitForBrowserCloseAsync(_port);
            await Task.WhenAny(browserClosed, _shutdown.Task);
            return 0;
        }
        catch (Exception ex)
        {
            StartupDiagnostics.Trace(_dataRoot, "STARTUP_FAIL " + ex.GetType().Name + ": " + ex.Message);
            lock (_sync)
            {
                _statusCode = "ERROR";
                _statusMessage = ex.Message;
                _errorType = ex.GetType().Name;
            }
            try { await WriteReportAsync("STARTUP_FAIL"); }
            catch (Exception reportError) { StartupDiagnostics.Trace(_dataRoot, "STARTUP_REPORT_FAIL " + reportError.Message); }
            StartupDiagnostics.ShowFatal(ex, _dataRoot);
            return 1;
        }
        finally
        {
            if (_selfTest)
            {
                Program.CloseDedicatedChrome(_chrome);
                Program.TryDeleteProfile(_profile);
            }
            else _chrome?.Dispose();
            if (_server is not null) await _server.DisposeAsync();
            if (_staging is not null) await _staging.DisposeAsync();
        }
    }

    internal Task ShutdownTask => _shutdown.Task;
    internal void RequestShutdown() => _shutdown.TrySetResult();

    private async Task ActivatePanelAsync()
    {
        if (_server is null || _port <= 0) return;
        try
        {
            var pages = await ProductionBridge.PanelGetBrowserPagesAsync(_port);
            var panel = pages.FirstOrDefault(x => x.Url.StartsWith(_server.BaseUrl, StringComparison.OrdinalIgnoreCase));
            if (panel is not null) await ProductionBridge.PanelActivatePageAsync(_port, panel.Id);
        }
        catch { }
    }

    private static JsonObject NewImport() => new()
    {
        ["status"] = "NOT_ATTEMPTED",
        ["write_attempted"] = false,
        ["write_confirmed"] = false
    };

    private bool BeginOperationLocked(string code, string message, out long operationId)
    {
        if (_operationActive)
        {
            operationId = 0;
            return false;
        }
        _operationActive = true;
        _operationSequence++;
        operationId = _operationSequence;
        _operationStartedAt = DateTime.UtcNow.ToString("O");
        _statusCode = code;
        _statusMessage = message;
        _errorType = "";
        return true;
    }

    private void EndOperation(long operationId)
    {
        lock (_sync)
        {
            if (_operationSequence == operationId) _operationActive = false;
        }
    }

    internal PanelActionResult TryStartRefresh(string startLocal = "", string endLocal = "")
    {
        RollingWindow window;
        try
        {
            window = startLocal.Length == 0 && endLocal.Length == 0
                ? RollingSync.CreateWindow(_selfTest)
                : RollingSync.CreateCustomWindow(startLocal, endLocal);
        }
        catch (Exception ex) when (ex is InvalidOperationException or ArgumentException)
        {
            return new PanelActionResult(false, ex.Message, 422);
        }
        long id;
        lock (_sync)
        {
            if (_statusCode is "AWAITING_CONFIRMATION" or "AWAITING_DIRECTION")
                return new PanelActionResult(false, "Сначала подтвердите или отмените уже подготовленную запись.");
            if (!BeginOperationLocked("REFRESHING", "Фиксируем выбранный период и читаем записи…", out id))
                return new PanelActionResult(false, "Другая операция уже выполняется. Дождитесь её завершения.");
            _selectedSourceId = "";
            ClearPreparedLocked();
            _needsRefresh = true;
            _import = NewImport();
        }
        _ = Task.Run(async () =>
        {
            try { await RefreshCoreAsync(window); }
            catch (Exception ex) { await FailOperationAsync("refresh", ex); }
            finally { EndOperation(id); await ActivatePanelAsync(); }
        });
        return PanelActionResult.Success();
    }

    private async Task RefreshCoreAsync(RollingWindow window)
    {
        await ProductionBridge.PanelRequireMyclioReadyAsync(_port, _manageUrl, _selfTest);
        var initialState = await ProductionBridge.PanelReadRollingWindowStateViaUiAsync(_port, _manageUrl, _selfTest, window);
        var scans = await Program.CaptureDikidiWindowAsync(_port, _selfTest, window.Dates, 500, (current, total, date) =>
        {
            lock (_sync)
                _statusMessage = $"DIKIDI: автоматически читаем {date} ({current} из {total}). Открывать даты вручную не нужно.";
        });
        if (scans.Count != window.Dates.Count)
            throw new InvalidOperationException("DIKIDI вернула не все даты выбранного периода. Покрытие не подтверждено; создание записей заблокировано.");

        using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(20) };
        var content = await ProductionBridge.PanelGetContentAsync(http, _contentUrl);
        var uiMeta = await ProductionBridge.PanelBuildRollingUiMetaAsync(_port, _manageUrl, scans, content, _selfTest, window);
        var plans = ProductionBridge.PanelBuildRollingPlans(scans, content, uiMeta, window, out var skipped, _staffPhones);
        var directions = content.GetProperty("prices").EnumerateArray()
            .Select(x => x.GetProperty("cat").GetString() ?? "").Where(x => x.Length > 0)
            .Distinct(StringComparer.Ordinal).OrderBy(x => x, StringComparer.Ordinal).ToList();
        var classification = RollingSync.Classify(window, scans, plans, skipped, initialState, _decisions, _recordLinks);
        lock (_sync) _directionOptions = directions;
        EnrichClassification(classification, plans);
        var browser = await ProductionBridge.PanelDescribeBrowserAsync(_port, _manageUrl, _selfTest);
        lock (_sync)
        {
            _window = window;
            _scans = scans;
            _plans = plans;
            _skipped = skipped;
            _initialState = initialState;
            _classification = classification;
            _browser = browser;
            _hasScan = true;
            _needsRefresh = false;
            _lastRefreshAt = DateTime.UtcNow.ToString("O");
            _statusCode = "READY";
            var coverage = RollingSync.NodeString(classification.Coverage, "complete") == "true" || ProductionBridge.PanelNodeBoolean(classification.Coverage, "complete");
            var eligible = classification.New.Count(x => ProductionBridge.PanelNodeBoolean(x, "eligible"));
            var outboundEligible = classification.MyclioNew.Count(x => ProductionBridge.PanelNodeBoolean(x, "eligible"));
            _statusMessage = !coverage
                ? $"Окно зафиксировано. Покрытие неполное: DIKIDI → MYCLIO {classification.New.Count}, MYCLIO → DIKIDI {classification.MyclioNew.Count}. Создание заблокировано до чтения всех дат."
                : $"Период зафиксирован. DIKIDI → MYCLIO: {classification.New.Count} (доступно {eligible}); MYCLIO → DIKIDI: {classification.MyclioNew.Count} (доступно {outboundEligible}); совпадений {classification.Review.Count + classification.MyclioReview.Count}.";
            _import["status"] = "SCAN_READY";
            _import["window"] = window.Report();
            _import["coverage"] = ProductionBridge.PanelClone(classification.Coverage);
            _import["dikidi_read_mode"] = "AUTOMATIC_SEQUENTIAL_VISIBLE_JOURNAL_UI";
            _import["dikidi_dates_requested"] = window.Dates.Count;
            _import["dikidi_dates_read"] = scans.Count;
            _import["manual_date_tabs_required"] = false;
            _import["records_discovered"] = classification.InWindowRecords().Count();
            _import["new_count"] = classification.New.Count;
            _import["myclio_new_count"] = classification.MyclioNew.Count;
            _import["eligible_count"] = eligible;
            _import["myclio_eligible_count"] = outboundEligible;
            _import["review_count"] = classification.Review.Count;
            _import["myclio_review_count"] = classification.MyclioReview.Count;
            _import["linked_count"] = classification.Linked.Count;
            _import["outside_window_count"] = classification.Outside.Count;
            _import["skipped_records"] = ProductionBridge.PanelClone(skipped);
        }
        await WriteReportAsync("SCAN_READY");
    }

    private void EnrichClassification(RollingClassification classification, List<ImportPlan> plans)
    {
        var bySource = plans.GroupBy(x => x.SourceId, StringComparer.Ordinal).ToDictionary(x => x.Key, x => x.First(), StringComparer.Ordinal);
        foreach (var entry in classification.InWindowRecords())
        {
            var sourceId = ProductionBridge.PanelNodeString(entry, "source_id");
            if (bySource.TryGetValue(sourceId, out var plan))
            {
                entry["target_dir"] = ProductionBridge.PanelNodeString(plan.Payload, "dir");
                entry["target_service"] = ProductionBridge.PanelNodeString(plan.Payload, "service");
                entry["target_client"] = ProductionBridge.PanelNodeString(plan.Payload, "client");
                entry["target_phone"] = ProductionBridge.PanelNodeString(plan.Payload, "phone");
                entry["mapping_kind"] = plan.MappingKind;
                if (ProductionBridge.PanelNodeString(entry, "record_type") == "time_block")
                {
                    var plannedSource = ProductionBridge.PanelClone(entry["source"])!.AsObject();
                    plannedSource["client"] = ProductionBridge.PanelNodeString(plan.Payload, "client");
                    plannedSource["phone"] = ProductionBridge.PanelNodeString(plan.Payload, "phone");
                    plannedSource["service"] = ProductionBridge.PanelNodeString(plan.Payload, "service");
                    entry["planned_source"] = plannedSource;
                }
            }
            var linkedId = ProductionBridge.PanelNodeString(entry, "linked_internal_id");
            if (linkedId.Length == 0 && entry["myclio_matches"]?.AsArray().OfType<JsonObject>().FirstOrDefault() is { } first)
                linkedId = ProductionBridge.PanelNodeString(first, "internal_id");
            if (ProductionBridge.PanelNodeString(entry, "kind") is "linked" or "manual_linked") entry["existing_internal_id"] = linkedId;
        }
        foreach (var entry in classification.New.Concat(classification.MyclioNew))
        {
            var direction = ProductionBridge.PanelNodeString(entry, "direction");
            var key = TransferKey(direction, ProductionBridge.PanelNodeString(entry, "source_id"));
            _transferDecisions.TryGetValue(key, out var decision);
            var action = decision is null ? "undecided" : ProductionBridge.PanelNodeString(decision, "action");
            var targetDirection = decision is null ? "" : ProductionBridge.PanelNodeString(decision, "target_direction");
            entry["transfer_decision"] = action;
            entry["skipped"] = action == "skip";
            entry["batch_direction"] = targetDirection;
            entry["transfer_allowed"] = ProductionBridge.PanelNodeBoolean(entry, "eligible") && action != "skip";
            entry["batch_ready"] = ProductionBridge.PanelNodeBoolean(entry, "transfer_allowed") &&
                (direction == "myclio_to_dikidi" || targetDirection.Length > 0);
            entry["direction_options"] = direction == "dikidi_to_myclio"
                ? new JsonArray(_directionOptions.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray())
                : new JsonArray();
        }
    }

    private static string TransferKey(string direction, string sourceId) => direction + ":" + sourceId;

    internal PanelActionResult TrySelect(string sourceId)
    {
        lock (_sync)
        {
            if (_operationActive) return new PanelActionResult(false, "Дождитесь завершения текущей операции.");
            if (_statusCode is "AWAITING_CONFIRMATION" or "AWAITING_DIRECTION") return new PanelActionResult(false, "Сначала завершите или отмените подготовленную запись.");
            if (_needsRefresh || !_hasScan || _classification is null) return new PanelActionResult(false, "Сначала успешно обновите реестр записей.");
            var entry = _classification.New.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == sourceId);
            if (entry is null || !_plans.Any(x => x.SourceId == sourceId))
                return new PanelActionResult(false, "Эту запись нельзя выбрать как новую: она связана, находится на проверке или устарела.", 404);
            if (ProductionBridge.PanelNodeBoolean(entry, "skipped"))
                return new PanelActionResult(false, "Запись отмечена «Не переносить». Сначала верните её в очередь.");
            _selectedSourceId = sourceId;
            _statusCode = "SELECTED";
            _statusMessage = "Новая запись выбрана. Нажмите «Синхронизировать», чтобы заполнить форму без сохранения.";
            return PanelActionResult.Success();
        }
    }

    internal PanelActionResult TryStartSingleTransfer(string direction, string sourceId)
    {
        if (direction == "dikidi_to_myclio")
        {
            lock (_sync)
            {
                if (_classification is not null && !ProductionBridge.PanelNodeBoolean(_classification.Coverage, "complete"))
                    return new PanelActionResult(false, "Покрытие выбранного периода неполное. Перенос и выбор записи заблокированы до обновления.");
            }
            var selected = TrySelect(sourceId);
            return selected.Ok ? TryStartPrepare() : selected;
        }
        if (direction != "myclio_to_dikidi") return new PanelActionResult(false, "Неизвестное направление переноса.", 422);
        long id;
        ImportPlan plan;
        lock (_sync)
        {
            if (_operationActive) return new PanelActionResult(false, "Дождитесь завершения текущей операции.");
            if (_statusCode is "AWAITING_CONFIRMATION" or "AWAITING_DIRECTION") return new PanelActionResult(false, "Сначала завершите или отмените подготовленную запись.");
            if (_needsRefresh || !_hasScan || _classification is null) return new PanelActionResult(false, "Сначала успешно обновите обе очереди.");
            var entry = _classification.MyclioNew.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == sourceId);
            if (entry is null || !ProductionBridge.PanelNodeBoolean(entry, "eligible"))
                return new PanelActionResult(false, "Эта запись больше не доступна как новая MYCLIO → DIKIDI. Обновите реестр.", 404);
            if (ProductionBridge.PanelNodeBoolean(entry, "skipped")) return new PanelActionResult(false, "Запись отмечена «Не переносить». Сначала верните её в очередь.");
            if (!ProductionBridge.PanelNodeBoolean(_classification.Coverage, "complete"))
                return new PanelActionResult(false, "Покрытие периода неполное. Создание в DIKIDI заблокировано.");
            plan = ProductionBridge.PanelBuildDikidiCreatePlan(entry);
            if (!BeginOperationLocked("PREPARING", "Открываем видимую форму новой записи DIKIDI без сохранения…", out id))
                return new PanelActionResult(false, "Другая операция уже выполняется.");
            _selectedSourceId = sourceId;
            _preparedPlan = plan;
            _preparedMode = "dikidi_create";
            _preparedInternalId = "";
            _import = NewImport();
            _import["status"] = "PREPARING_DIKIDI";
            _import["operation_kind"] = "CREATE_NEW_DIKIDI";
            _import["direction"] = direction;
            _import["plan"] = ProductionBridge.PanelPlanReport(plan);
        }
        _ = Task.Run(async () =>
        {
            try { await PrepareDikidiCoreAsync(plan); }
            catch (Exception ex) { await FailOperationAsync("prepare", ex); }
            finally { EndOperation(id); }
        });
        return PanelActionResult.Success();
    }

    private async Task PrepareDikidiCoreAsync(ImportPlan plan)
    {
        var prefill = await ProductionBridge.PanelPrepareDikidiCreateFormAsync(_port, _selfTest, plan);
        lock (_sync)
        {
            _import["ui_prefill"] = prefill;
            _import["plan"] = ProductionBridge.PanelPlanReport(plan);
            _import["status"] = "AWAITING_CONFIRMATION";
            _statusCode = "AWAITING_CONFIRMATION";
            _statusMessage = "Форма DIKIDI заполнена через видимый интерфейс, но не сохранена. Проверьте вкладку DIKIDI и отдельно подтвердите один Save.";
        }
        await WriteReportAsync("AWAITING_DIKIDI_CONFIRMATION");
    }

    internal PanelActionResult TrySetTransferDecision(string direction, string sourceId, string action)
    {
        if (direction is not ("dikidi_to_myclio" or "myclio_to_dikidi") || action is not ("skip" or "include"))
            return new PanelActionResult(false, "Неизвестное решение по переносу.", 422);
        lock (_sync)
        {
            if (_operationActive) return new PanelActionResult(false, "Дождитесь завершения текущей операции.");
            if (_statusCode is "AWAITING_CONFIRMATION" or "AWAITING_DIRECTION") return new PanelActionResult(false, "Сначала завершите или отмените подготовленную запись.");
            if (_classification is null || _needsRefresh) return new PanelActionResult(false, "Сначала обновите очереди.");
            var entries = direction == "dikidi_to_myclio" ? _classification.New : _classification.MyclioNew;
            var entry = entries.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == sourceId);
            if (entry is null) return new PanelActionResult(false, "Запись не найдена в текущей очереди. Обновите реестр.", 404);
            var key = TransferKey(direction, sourceId);
            _transferDecisions.TryGetValue(key, out var previous);
            var decision = previous is null ? new JsonObject() : ProductionBridge.PanelClone(previous)!.AsObject();
            decision["action"] = action;
            decision["direction"] = direction;
            decision["decided_at_utc"] = DateTime.UtcNow.ToString("O");
            decision["automatic_delete_or_replace"] = false;
            _transferDecisions[key] = decision;
            EnrichClassification(_classification, _plans);
            _selectedSourceId = "";
            _statusCode = "READY";
            _statusMessage = action == "skip"
                ? "Запись отмечена «Не переносить». Одиночный и пакетный перенос для неё заблокированы до явного возврата."
                : "Запись возвращена в очередь. Теперь её можно перенести отдельно или кнопкой «Добавить всё».";
            PersistTransferDecisionsLocked();
        }
        _ = Task.Run(async () => await WriteReportAsync("TRANSFER_DECISION"));
        return PanelActionResult.Success();
    }

    internal PanelActionResult TrySetTransferDirection(string sourceId, string targetDirection)
    {
        targetDirection = targetDirection.Trim();
        lock (_sync)
        {
            if (_operationActive) return new PanelActionResult(false, "Дождитесь завершения текущей операции.");
            if (_statusCode is "AWAITING_CONFIRMATION" or "AWAITING_DIRECTION") return new PanelActionResult(false, "Сначала завершите или отмените подготовленную запись.");
            if (_classification is null || _needsRefresh) return new PanelActionResult(false, "Сначала обновите очереди.");
            var entry = _classification.New.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == sourceId);
            var plan = _plans.FirstOrDefault(x => x.SourceId == sourceId);
            if (entry is null || plan is null) return new PanelActionResult(false, "Запись не найдена в очереди DIKIDI → MYCLIO.", 404);
            if (!_directionOptions.Contains(targetDirection, StringComparer.Ordinal)) return new PanelActionResult(false, "Выберите направление из списка MYCLIO.", 422);
            var required = ProductionBridge.PanelNodeString(plan.Payload, "dir");
            if (required.Length > 0 && targetDirection != required)
                return new PanelActionResult(false, $"Для этой услуги требуется направление «{required}». Автоматическая подмена не выполнена.", 422);
            var key = TransferKey("dikidi_to_myclio", sourceId);
            _transferDecisions.TryGetValue(key, out var previous);
            var decision = previous is null ? new JsonObject() : ProductionBridge.PanelClone(previous)!.AsObject();
            decision["action"] = previous is null ? "undecided" : ProductionBridge.PanelNodeString(previous, "action");
            decision["direction"] = "dikidi_to_myclio";
            decision["target_direction"] = targetDirection;
            decision["direction_confirmed_by_user"] = true;
            decision["decided_at_utc"] = DateTime.UtcNow.ToString("O");
            _transferDecisions[key] = decision;
            EnrichClassification(_classification, _plans);
            _statusCode = "READY";
            _statusMessage = $"Для записи выбрано направление «{targetDirection}». Сохранения ещё не было.";
            PersistTransferDecisionsLocked();
        }
        return PanelActionResult.Success();
    }

    internal PanelActionResult TryResolveDuplicate(string sourceId, string action, string internalId)
    {
        if (action == "keep_dikidi") return TryStartUpdate(sourceId, internalId);
        lock (_sync)
        {
            if (_operationActive) return new PanelActionResult(false, "Дождитесь завершения текущей операции.");
            if (_needsRefresh || !_hasScan || _classification is null || _window is null)
                return new PanelActionResult(false, "Перед решением по дублю обновите реестр.");
            if (action is not ("keep_myclio" or "keep_dikidi" or "postpone"))
                return new PanelActionResult(false, "Неизвестное действие с совпадением.", 422);
            var entry = _classification.Review.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == sourceId);
            if (entry is null) return new PanelActionResult(false, "Эта запись уже не находится в очереди проверки. Обновите реестр.", 404);
            var matches = entry["myclio_matches"]?.AsArray().OfType<JsonObject>().ToList() ?? new List<JsonObject>();
            if (action == "keep_myclio" && !matches.Any(x => ProductionBridge.PanelNodeString(x, "internal_id") == internalId))
                return new PanelActionResult(false, "Сначала явно выберите существующую запись MYCLIO, которую нужно оставить основной.", 422);
            if (action == "keep_dikidi" && matches.Count == 0)
                return new PanelActionResult(false, "Для записи без совпадения действие «Оставить DIKIDI» не требуется.", 422);
            if (action == "keep_myclio" && internalId.Length == 0)
                return new PanelActionResult(false, "Не выбран MYCLIO ID.", 422);

            var decision = new JsonObject
            {
                ["action"] = action,
                ["internal_id"] = action == "keep_myclio" ? internalId : "",
                ["source_fingerprint"] = RollingSync.Fingerprint(JsonDocument.Parse(entry["source"]!.ToJsonString()).RootElement),
                ["decided_at_utc"] = DateTime.UtcNow.ToString("O"),
                ["writes_to_dikidi"] = false,
                ["writes_to_myclio"] = false
            };
            _decisions[sourceId] = decision;
            _classification = RollingSync.Classify(_window, _scans, _plans, _skipped, _initialState, _decisions, _recordLinks);
            EnrichClassification(_classification, _plans);
            _selectedSourceId = "";
            ClearPreparedLocked();
            _statusCode = "READY";
            _statusMessage = action switch
            {
                "keep_myclio" => "Выбрана основная запись MYCLIO. Локальная связь сохранена; удаление и замена не выполнялись.",
                "keep_dikidi" => "Готовим исправление выбранной записи MYCLIO по DIKIDI; сохранение потребует отдельного подтверждения.",
                _ => "Решение отложено. Запись остаётся в реестре проверки и не переносится."
            };
            _import["duplicate_resolution"] = ProductionBridge.PanelClone(decision);
            _import["duplicate_resolution_source_key"] = Program.ShortHash(sourceId);
            PersistDecisionsLocked();
        }
        _ = Task.Run(async () => await WriteReportAsync("DUPLICATE_DECISION"));
        return PanelActionResult.Success();
    }

    private PanelActionResult TryStartUpdate(string sourceId, string internalId)
    {
        long id;
        ImportPlan plan;
        lock (_sync)
        {
            if (_operationActive) return new PanelActionResult(false, "Дождитесь завершения текущей операции.");
            if (_statusCode is "AWAITING_CONFIRMATION" or "AWAITING_DIRECTION")
                return new PanelActionResult(false, "Сначала подтвердите или отмените уже подготовленную запись.");
            if (_needsRefresh || !_hasScan || _classification is null || _window is null)
                return new PanelActionResult(false, "Перед исправлением обновите реестр.");
            if (!ProductionBridge.PanelNodeBoolean(_classification.Coverage, "complete"))
                return new PanelActionResult(false, "Покрытие выбранного периода неполное. Исправление MYCLIO заблокировано.");
            var entry = _classification.Review.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == sourceId);
            if (entry is null) return new PanelActionResult(false, "Эта запись уже не находится в очереди проверки. Обновите реестр.", 404);
            if (internalId.Length == 0 || !(entry["myclio_matches"]?.AsArray().OfType<JsonObject>().Any(x => ProductionBridge.PanelNodeString(x, "internal_id") == internalId) ?? false))
                return new PanelActionResult(false, "Явно выберите существующую запись MYCLIO, которую нужно исправить по DIKIDI.", 422);
            var sourcePlan = _plans.FirstOrDefault(x => x.SourceId == sourceId);
            if (sourcePlan is null || !ProductionBridge.PanelRollingWriteAllowed(sourcePlan, _selfTest))
                return new PanelActionResult(false, "Для этой записи нет полного проверенного плана исправления.", 422);
            var target = _initialState["items"]?.AsArray().OfType<JsonObject>().FirstOrDefault(x =>
                !ProductionBridge.PanelNodeBoolean(x, "deleted") && ProductionBridge.PanelNodeString(x, "id") == internalId);
            if (target is null) return new PanelActionResult(false, "Выбранная MYCLIO исчезла из исходного чтения. Обновите реестр.", 409);
            plan = ProductionBridge.PanelBuildUpdatePlan(sourcePlan, target, internalId);
            if (!BeginOperationLocked("PREPARING", "Открываем выбранную существующую запись MYCLIO и готовим исправление без сохранения…", out id))
                return new PanelActionResult(false, "Другая операция уже выполняется.");
            _selectedSourceId = sourceId;
            _preparedPlan = plan;
            _preparedMode = "update";
            _preparedInternalId = internalId;
            _import = NewImport();
            _import["status"] = "PREPARING_UPDATE";
            _import["operation_kind"] = "UPDATE_EXISTING";
            _import["direction"] = "dikidi_to_myclio";
            _import["window"] = _window.Report();
            _import["plan"] = ProductionBridge.PanelPlanReport(plan);
        }
        _ = Task.Run(async () =>
        {
            try { await PrepareUpdateCoreAsync(plan); }
            catch (Exception ex) { await FailOperationAsync("prepare", ex); }
            finally { EndOperation(id); }
        });
        return PanelActionResult.Success();
    }

    private async Task PrepareUpdateCoreAsync(ImportPlan plan)
    {
        var prefill = await ProductionBridge.PanelPrefillRollingUpdateMyclioFormAsync(_port, _manageUrl, plan, _selfTest);
        lock (_sync)
        {
            _import["ui_prefill"] = prefill;
            _import["status"] = "AWAITING_UPDATE_CONFIRMATION";
            _statusCode = "AWAITING_CONFIRMATION";
            _statusMessage = "Существующая запись MYCLIO заполнена для исправления, но не сохранена. Проверьте форму и подтвердите один Save с прежним ID.";
        }
        await WriteReportAsync("AWAITING_UPDATE_CONFIRMATION");
    }

    internal PanelActionResult TryStartPrepare()
    {
        long id;
        ImportPlan plan;
        var completeDirection = false;
        lock (_sync)
        {
            if (_statusCode == "AWAITING_CONFIRMATION")
                return new PanelActionResult(false, "Форма уже подготовлена. Подтвердите или отмените сохранение.");
            if (_statusCode == "AWAITING_DIRECTION")
            {
                if (_preparedPlan is null || _preparedMode != "create") return new PanelActionResult(false, "Подготовленная форма не найдена. Обновите реестр.");
                plan = _preparedPlan;
                if (!BeginOperationLocked("PREPARING", "Проверяем выбранное вами направление и заполняем услугу со специалистом без сохранения…", out id))
                    return new PanelActionResult(false, "Другая операция уже выполняется.");
                _import["status"] = "COMPLETING_PREFILL";
                completeDirection = true;
            }
            else
            {
                if (_needsRefresh || !_hasScan || _classification is null)
                    return new PanelActionResult(false, "Реестр устарел. Нажмите «Обновить» перед новой синхронизацией.");
                var selected = _plans.FirstOrDefault(x => x.SourceId == _selectedSourceId);
                var newEntry = _classification.New.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == _selectedSourceId);
                if (selected is null || newEntry is null) return new PanelActionResult(false, "Сначала выберите одну новую запись.");
                if (!ProductionBridge.PanelNodeBoolean(_classification.Coverage, "complete"))
                    return new PanelActionResult(false, "Покрытие выбранного периода неполное. Восстановите доступ к журналу и повторите «Обновить»: панель снова сама прочитает все даты.");
                if (!ProductionBridge.PanelNodeBoolean(newEntry, "eligible"))
                    return new PanelActionResult(false, "Запись больше не доступна как новая. Для блокировки времени сначала укажите телефон мастера.");
                if (ProductionBridge.PanelNodeBoolean(newEntry, "skipped"))
                    return new PanelActionResult(false, "Запись отмечена «Не переносить». Сначала верните её в очередь.");
                if (!ProductionBridge.PanelRollingWriteAllowed(selected, _selfTest))
                    return new PanelActionResult(false, "План записи неполон. Проверьте обязательные поля и телефон мастера.", 422);
                plan = selected;
                if (!BeginOperationLocked("PREPARING", "Открываем форму с нейтральным направлением и заполняем основные поля без сохранения…", out id))
                    return new PanelActionResult(false, "Другая операция уже выполняется. Повторное нажатие не запущено.");
                _preparedPlan = plan;
                _preparedMode = "create";
                _preparedInternalId = "";
                _import = NewImport();
                _import["status"] = "PREPARING";
                _import["operation_kind"] = "CREATE_NEW";
                _import["direction"] = "dikidi_to_myclio";
                _import["window"] = _window?.Report();
                _import["plan"] = ProductionBridge.PanelPlanReport(plan);
            }
        }
        _ = Task.Run(async () =>
        {
            try
            {
                if (completeDirection) await CompletePrepareCoreAsync(plan);
                else await PrepareCoreAsync(plan);
            }
            catch (Exception ex) { await FailOperationAsync("prepare", ex); }
            finally { EndOperation(id); }
        });
        return PanelActionResult.Success();
    }

    private async Task PrepareCoreAsync(ImportPlan plan)
    {
        var prefill = await ProductionBridge.PanelPrefillRollingMyclioFormAsync(_port, _manageUrl, plan, _selfTest);
        lock (_sync)
        {
            _import["ui_prefill"] = prefill;
            _import["status"] = "AWAITING_DIRECTION";
            _statusCode = "AWAITING_DIRECTION";
            _statusMessage = "Основные поля заполнены, направление намеренно оставлено пустым. Выберите направление во вкладке MYCLIO, затем нажмите «Заполнить услугу» в панели. Сохранения ещё не было.";
        }
        await WriteReportAsync("AWAITING_DIRECTION");
    }

    private async Task CompletePrepareCoreAsync(ImportPlan plan)
    {
        var completed = await ProductionBridge.PanelCompleteRollingPrefillAsync(_port, _manageUrl, plan, _selfTest);
        lock (_sync)
        {
            _import["ui_completed_prefill"] = completed;
            _import["plan"] = ProductionBridge.PanelPlanReport(plan);
            _import["status"] = "AWAITING_CONFIRMATION";
            if (_classification is not null) EnrichClassification(_classification, _plans);
            _statusCode = "AWAITING_CONFIRMATION";
            _statusMessage = "Направление выбрано вами; услуга и специалист заполнены и проверены. Сохранения ещё не было. Подтвердите одну запись в панели.";
        }
        await WriteReportAsync("AWAITING_CONFIRMATION");
    }

    internal PanelActionResult TryStartConfirm(string sourceId, string confirmation)
    {
        long id;
        ImportPlan plan;
        string mode;
        lock (_sync)
        {
            if (_statusCode != "AWAITING_CONFIRMATION" || _preparedPlan is null || _classification is null)
                return new PanelActionResult(false, "Нет подготовленной формы. Сначала завершите подготовку записи.");
            if (_preparedPlan.SourceId != sourceId)
                return new PanelActionResult(false, "Подтверждение относится к другой записи. Повторите подготовку.");
            if (!string.Equals(confirmation.Trim(), ProductionBridge.PanelRollingConfirmPhrase(_selfTest), StringComparison.Ordinal))
                return new PanelActionResult(false, "Фраза не совпала. Сохранение не запускалось.", 422);
            mode = _preparedMode;
            if (mode == "create" && !_classification.New.Any(x => ProductionBridge.PanelNodeString(x, "source_id") == sourceId && ProductionBridge.PanelNodeBoolean(x, "eligible") && !ProductionBridge.PanelNodeBoolean(x, "skipped")))
                return new PanelActionResult(false, "Запись больше не является доступной новой. Сохранение запрещено; обновите реестр.");
            if (mode == "dikidi_create" && !_classification.MyclioNew.Any(x => ProductionBridge.PanelNodeString(x, "source_id") == sourceId && ProductionBridge.PanelNodeBoolean(x, "eligible") && !ProductionBridge.PanelNodeBoolean(x, "skipped")))
                return new PanelActionResult(false, "Запись больше не доступна для MYCLIO → DIKIDI. Сохранение запрещено; обновите реестр.");
            if (mode == "dikidi_create" && !ProductionBridge.PanelNodeBoolean(_classification.Coverage, "complete"))
                return new PanelActionResult(false, "Покрытие периода неполное. Создание в DIKIDI запрещено.");
            if (mode == "update")
            {
                var review = _classification.Review.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == sourceId);
                if (review is null || !(review["myclio_matches"]?.AsArray().OfType<JsonObject>().Any(x => ProductionBridge.PanelNodeString(x, "internal_id") == _preparedInternalId) ?? false))
                    return new PanelActionResult(false, "Выбранная для исправления запись больше не доступна. Обновите реестр.");
                if (!ProductionBridge.PanelNodeBoolean(_classification.Coverage, "complete"))
                    return new PanelActionResult(false, "Покрытие периода стало неполным. Сохранение запрещено.");
            }
            if (mode is not ("create" or "update" or "dikidi_create") ||
                (mode == "dikidi_create" ? !ProductionBridge.PanelDikidiWriteAllowed(_preparedPlan) : !ProductionBridge.PanelRollingWriteAllowed(_preparedPlan, _selfTest)))
                return new PanelActionResult(false, "План записи неполон или устарел.", 422);
            plan = _preparedPlan;
            if (!BeginOperationLocked("SAVING", mode == "dikidi_create"
                    ? "Повторно проверяем видимую форму DIKIDI; выполняем не более одного Save…"
                    : "Повторно проверяем форму и выбранный день; выполняем не более одного Save…", out id))
                return new PanelActionResult(false, "Сохранение уже выполняется. Второй запрос не запущен.");
            _import["write_confirmed"] = true;
            _import["status"] = mode == "update" ? "SAVING_UPDATE" : mode == "dikidi_create" ? "SAVING_DIKIDI" : "SAVING";
        }
        _ = Task.Run(async () =>
        {
            try
            {
                if (mode == "update") await ConfirmUpdateCoreAsync(plan);
                else if (mode == "dikidi_create") await ConfirmDikidiCoreAsync(plan);
                else await ConfirmCoreAsync(plan);
            }
            catch (Exception ex) { await FailOperationAsync("confirm", ex); }
            finally { EndOperation(id); await ActivatePanelAsync(); }
        });
        return PanelActionResult.Success();
    }

    private async Task ConfirmCoreAsync(ImportPlan plan)
    {
        JsonObject initialDayState;
        JsonObject import;
        string[] beforeIds;
        var date = ProductionBridge.PanelNodeString(plan.Payload, "date");
        lock (_sync)
        {
            initialDayState = ProductionBridge.PanelSliceTargetState(_initialState, date);
            import = _import;
            beforeIds = ProductionBridge.PanelItemsOnDate(initialDayState, date).Where(x => !ProductionBridge.PanelNodeBoolean(x, "deleted"))
                .Select(x => ProductionBridge.PanelNodeString(x, "id")).Where(x => x.Length > 0).OrderBy(x => x, StringComparer.Ordinal).ToArray();
        }

        var recheck = await ProductionBridge.PanelRecheckRollingPrefillAsync(_port, _manageUrl, plan, initialDayState, _selfTest);
        lock (_sync) _import["form_recheck"] = recheck;
        var initialResponse = await ProductionBridge.PanelImportRollingOnceWithRecoveryAsync(_port, _manageUrl, plan, initialDayState, import, allowSave: true, _selfTest);
        if (initialResponse["item"] is not JsonObject createdItem)
            throw new InvalidOperationException("Интерфейс MYCLIO не позволил подтвердить сохранённую запись.");
        var internalId = ProductionBridge.PanelNodeString(createdItem, "id");
        if (internalId.Length == 0) throw new InvalidOperationException("В карточке MYCLIO не найден внутренний ID.");
        var duplicate = ProductionBridge.PanelNodeBoolean(initialResponse, "duplicate");
        var recovered = ProductionBridge.PanelNodeBoolean(initialResponse, "recovered_after_unknown");
        lock (_sync)
        {
            _import["initial_result"] = initialResponse;
            _import["internal_id"] = internalId;
            _import["created_now"] = !duplicate && !recovered;
            _import["recovered_after_unknown"] = recovered;
        }

        var readBack = await ProductionBridge.PanelReadBackRollingRequiredAsync(_port, _manageUrl, plan, internalId, _selfTest);
        ProductionBridge.PanelWriteLedger(plan, internalId);
        lock (_sync)
        {
            _import["read_back"] = readBack;
            RecordLinkLocked(internalId, plan.SourceId, "dikidi_to_myclio");
        }

        var duplicateResponse = await ProductionBridge.PanelImportRollingOnceWithRecoveryAsync(_port, _manageUrl, plan, initialDayState, import, allowSave: false, _selfTest);
        if (!ProductionBridge.PanelNodeBoolean(duplicateResponse, "duplicate"))
            throw new InvalidOperationException("Повторная проверка не распознала существующую запись.");
        if (ProductionBridge.PanelNodeString(duplicateResponse["item"]?.AsObject(), "id") != internalId)
            throw new InvalidOperationException("Повторная проверка вернула другой внутренний ID.");
        lock (_sync)
        {
            _import["duplicate_check"] = new JsonObject
            {
                ["duplicate_recognized"] = true,
                ["same_internal_id"] = true,
                ["second_save_sent"] = false,
                ["snapshot_unchanged"] = ProductionBridge.PanelNodeString(duplicateResponse, "snapshot_hash") == ProductionBridge.PanelNodeString(readBack, "snapshot_hash")
            };
        }
        var afterDuplicate = await ProductionBridge.PanelReadBackRollingRequiredAsync(_port, _manageUrl, plan, internalId, _selfTest);
        lock (_sync)
        {
            _import["after_duplicate"] = new JsonObject
            {
                ["matching_source_marker_count"] = ProductionBridge.PanelNodeInt(afterDuplicate, "matching_source_marker_count"),
                ["fields_match"] = ProductionBridge.PanelNodeBoolean(afterDuplicate, "fields_match")
            };
        }

        var finalDayState = await ProductionBridge.PanelReadRollingDayStateViaUiAsync(_port, _manageUrl, _selfTest, date);
        var existingAfter = ProductionBridge.PanelItemsOnDate(finalDayState, date).Where(x => !ProductionBridge.PanelNodeBoolean(x, "deleted")).ToList();
        var afterIds = existingAfter.Select(x => ProductionBridge.PanelNodeString(x, "id")).OrderBy(x => x, StringComparer.Ordinal).ToArray();
        var expectedIds = beforeIds.Concat(new[] { internalId }).Distinct().OrderBy(x => x, StringComparer.Ordinal).ToArray();
        if (!afterIds.SequenceEqual(expectedIds))
            throw new InvalidOperationException("Состав записей выбранного дня изменился не так, как ожидалось. Дополнительных сохранений мост не выполнял.");

        var stamp = DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff");
        var ui = await ProductionBridge.PanelVerifyMyclioUiAsync(_port, _manageUrl, plan, internalId, _selfTest, _outputDirectory, stamp);
        var browser = await ProductionBridge.PanelDescribeBrowserAsync(_port, _manageUrl, _selfTest);
        if (!ProductionBridge.PanelNodeBoolean(browser, "same_browser_instance") ||
            !ProductionBridge.PanelNodeBoolean(browser, "myclio_tab_open") || !ProductionBridge.PanelNodeBoolean(browser, "dikidi_tab_open"))
            throw new InvalidOperationException("После переноса не найдены MYCLIO и DIKIDI в одном Chrome.");

        var row = ResultRow(plan, internalId, duplicate ? "ALREADY_EXISTS" : recovered ? "ADDED_AFTER_UNKNOWN" : "ADDED");
        lock (_sync)
        {
            _import["target_day_existing_before"] = beforeIds.Length;
            _import["target_day_existing_after"] = existingAfter.Count;
            _initialState = MergeDayState(_initialState, finalDayState, date);
            _import["ui_read_back"] = ui;
            _import["status"] = "PASS";
            _browser = browser;
            _lastSyncAt = DateTime.UtcNow.ToString("O");
            _lastAdded = duplicate ? new List<JsonObject>() : new List<JsonObject> { row };
            _lastDuplicates = duplicate ? new List<JsonObject> { row } : new List<JsonObject>();
            _lastTransferResults = new List<JsonObject> { TransferResultRow(plan, duplicate ? "ALREADY_EXISTS" : "SUCCESS", duplicate ? "Запись уже связана; новый Save не выполнялся." : "Запись найдена в MYCLIO; ID и поля подтверждены read-back.", internalId) };
            _lastSyncStatus = duplicate ? "NO_CHANGES" : "ADDED";
            _lastSyncMessage = duplicate
                ? "Запись уже была в MYCLIO. Новое сохранение не выполнялось; дубль не создан."
                : recovered
                    ? "Добавлена одна запись. Результат подтверждён обратным чтением после нечитаемого ответа; повторного Save не было."
                    : "Добавлена одна запись. Другие записи дня сохранены; поля подтверждены обратным чтением MYCLIO.";
            _statusCode = duplicate ? "NO_CHANGES" : "SUCCESS";
            _statusMessage = _lastSyncMessage;
            _needsRefresh = true;
            ClearPreparedLocked();
        }
        await PersistLastSyncAsync();
        await WriteReportAsync(duplicate ? "NO_CHANGES" : "PASS");
    }

    private async Task ConfirmDikidiCoreAsync(ImportPlan plan)
    {
        var recheck = await ProductionBridge.PanelRecheckDikidiCreateFormAsync(_port, _selfTest, plan);
        lock (_sync)
        {
            _import["form_recheck"] = recheck;
            _import["write_attempted"] = true;
        }
        var response = await ProductionBridge.PanelCreateDikidiOnceWithRecoveryAsync(_port, _selfTest, plan);
        var dikidiId = ProductionBridge.PanelNodeString(response, "dikidi_id");
        if (dikidiId.Length == 0) throw new InvalidOperationException("DIKIDI не вернула подтверждённый ID через read-back.");
        var readBack = await ProductionBridge.PanelReadBackDikidiRequiredAsync(_port, _selfTest, plan, dikidiId);
        var recovered = ProductionBridge.PanelNodeBoolean(response, "recovered_after_unknown");
        var row = DikidiResultRow(plan, dikidiId, recovered ? "ADDED_AFTER_UNKNOWN" : "ADDED");
        lock (_sync)
        {
            _import["initial_result"] = response;
            _import["read_back"] = readBack;
            _import["dikidi_id"] = dikidiId;
            _import["status"] = "PASS";
            RecordLinkLocked(plan.SourceId, dikidiId, "myclio_to_dikidi");
            _lastSyncAt = DateTime.UtcNow.ToString("O");
            _lastAdded = new List<JsonObject> { row };
            _lastDuplicates = new List<JsonObject>();
            _lastTransferResults = new List<JsonObject> { TransferResultRow(plan, "SUCCESS", "Запись найдена в DIKIDI; ID и поля подтверждены read-back.", dikidiId) };
            _lastSyncStatus = "ADDED";
            _lastSyncMessage = recovered
                ? "Запись MYCLIO найдена в DIKIDI после неизвестного результата Save. Новый DIKIDI ID и поля подтверждены отдельным read-back; повторного Save не было."
                : "Запись MYCLIO перенесена в DIKIDI. Новый DIKIDI ID и поля подтверждены обратным чтением; повторного Save не было.";
            _statusCode = "SUCCESS";
            _statusMessage = _lastSyncMessage;
            _needsRefresh = true;
            ClearPreparedLocked();
        }
        await PersistLastSyncAsync();
        await WriteReportAsync("PASS");
    }

    private static JsonObject DikidiResultRow(ImportPlan plan, string dikidiId, string result)
    {
        var row = ResultRow(plan, dikidiId, result);
        row["direction"] = "myclio_to_dikidi";
        row["myclio_id"] = plan.SourceId;
        row["dikidi_id"] = dikidiId;
        row["target_id"] = dikidiId;
        return row;
    }

    private static JsonObject TransferResultRow(ImportPlan plan, string status, string message, string targetId = "") => new()
    {
        ["direction"] = ProductionBridge.PanelNodeString(plan.Payload, "direction") is { Length: > 0 } direction
            ? direction
            : plan.MappingKind.StartsWith("myclio_to_dikidi", StringComparison.Ordinal) ? "myclio_to_dikidi" : "dikidi_to_myclio",
        ["source_id"] = plan.SourceId,
        ["status"] = status,
        ["message"] = message,
        ["target_id"] = targetId,
        ["read_back_verified"] = status == "SUCCESS"
    };

    private async Task ConfirmUpdateCoreAsync(ImportPlan plan)
    {
        var internalId = ProductionBridge.PanelNodeString(plan.Payload, "id");
        var originalDate = ProductionBridge.PanelNodeString(plan.Payload, "original_date");
        var targetDate = ProductionBridge.PanelNodeString(plan.Payload, "date");
        var originalInitial = ProductionBridge.PanelSliceTargetState(_initialState, originalDate);
        var targetInitial = originalDate == targetDate ? originalInitial : ProductionBridge.PanelSliceTargetState(_initialState, targetDate);
        string[] Ids(JsonObject state, string day) => ProductionBridge.PanelItemsOnDate(state, day)
            .Where(x => !ProductionBridge.PanelNodeBoolean(x, "deleted")).Select(x => ProductionBridge.PanelNodeString(x, "id"))
            .Where(x => x.Length > 0).OrderBy(x => x, StringComparer.Ordinal).ToArray();
        var beforeOriginal = Ids(originalInitial, originalDate);
        var beforeTarget = Ids(targetInitial, targetDate);

        var recheck = await ProductionBridge.PanelRecheckRollingUpdatePrefillAsync(_port, _manageUrl, plan, originalInitial, _selfTest);
        lock (_sync) _import["form_recheck"] = recheck;
        var response = await ProductionBridge.PanelUpdateRollingOnceWithRecoveryAsync(_port, _manageUrl, plan, _import, _selfTest);
        if (response["item"] is not JsonObject updated || ProductionBridge.PanelNodeString(updated, "id") != internalId)
            throw new InvalidOperationException("MYCLIO не подтвердила исправление с прежним внутренним ID.");
        var recovered = ProductionBridge.PanelNodeBoolean(response, "recovered_after_unknown");
        lock (_sync)
        {
            _import["initial_result"] = response;
            _import["internal_id"] = internalId;
            _import["updated_now"] = true;
            _import["recovered_after_unknown"] = recovered;
        }
        var readBack = await ProductionBridge.PanelReadBackRollingUpdateRequiredAsync(_port, _manageUrl, plan, internalId, _selfTest);
        ProductionBridge.PanelWriteLedgerAfterUpdate(plan, internalId);
        lock (_sync) _import["read_back"] = readBack;

        var finalOriginal = await ProductionBridge.PanelReadRollingDayStateViaUiAsync(_port, _manageUrl, _selfTest, originalDate);
        var finalTarget = originalDate == targetDate
            ? finalOriginal
            : await ProductionBridge.PanelReadRollingDayStateViaUiAsync(_port, _manageUrl, _selfTest, targetDate);
        var afterOriginal = Ids(finalOriginal, originalDate);
        var afterTarget = Ids(finalTarget, targetDate);
        var expectedOriginal = originalDate == targetDate
            ? beforeOriginal
            : beforeOriginal.Where(x => x != internalId).OrderBy(x => x, StringComparer.Ordinal).ToArray();
        var expectedTarget = originalDate == targetDate
            ? beforeTarget
            : beforeTarget.Concat(new[] { internalId }).Distinct().OrderBy(x => x, StringComparer.Ordinal).ToArray();
        if (!afterOriginal.SequenceEqual(expectedOriginal) || !afterTarget.SequenceEqual(expectedTarget))
            throw new InvalidOperationException("Состав записей после исправления отличается от ожидаемого. Повторный Save не выполнялся; требуется ручная проверка.");

        var stamp = DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff");
        var ui = await ProductionBridge.PanelVerifyMyclioUiAsync(_port, _manageUrl, plan, internalId, _selfTest, _outputDirectory, stamp);
        var browser = await ProductionBridge.PanelDescribeBrowserAsync(_port, _manageUrl, _selfTest);
        if (!ProductionBridge.PanelNodeBoolean(browser, "same_browser_instance") ||
            !ProductionBridge.PanelNodeBoolean(browser, "myclio_tab_open") || !ProductionBridge.PanelNodeBoolean(browser, "dikidi_tab_open"))
            throw new InvalidOperationException("После исправления не найдены MYCLIO и DIKIDI в одном Chrome.");

        var row = ResultRow(plan, internalId, recovered ? "UPDATED_AFTER_UNKNOWN" : "UPDATED");
        lock (_sync)
        {
            _import["target_day_existing_before"] = beforeTarget.Length;
            _import["target_day_existing_after"] = afterTarget.Length;
            _import["same_internal_id"] = true;
            _import["financial_fields_preserved_on_update"] = true;
            _import["ui_read_back"] = ui;
            _import["status"] = "PASS";
            _initialState = MergeDayState(_initialState, finalOriginal, originalDate);
            if (originalDate != targetDate) _initialState = MergeDayState(_initialState, finalTarget, targetDate);
            _browser = browser;
            var review = _classification?.Review.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == plan.SourceId);
            var fingerprint = "";
            if (review?["source"] is JsonObject source)
            {
                using var document = JsonDocument.Parse(source.ToJsonString());
                fingerprint = RollingSync.Fingerprint(document.RootElement);
            }
            var decision = new JsonObject
            {
                ["action"] = "keep_dikidi",
                ["internal_id"] = internalId,
                ["source_fingerprint"] = fingerprint,
                ["decided_at_utc"] = DateTime.UtcNow.ToString("O"),
                ["writes_to_dikidi"] = false,
                ["writes_to_myclio"] = true,
                ["confirmed_single_update"] = true,
                ["same_internal_id"] = true,
                ["automatic_delete"] = false
            };
            _decisions[plan.SourceId] = decision;
            _import["duplicate_resolution"] = ProductionBridge.PanelClone(decision);
            RecordLinkLocked(internalId, plan.SourceId, "dikidi_to_myclio");
            PersistDecisionsLocked();
            _lastSyncAt = DateTime.UtcNow.ToString("O");
            _lastAdded = new List<JsonObject> { row };
            _lastDuplicates = new List<JsonObject>();
            _lastTransferResults = new List<JsonObject> { TransferResultRow(plan, "UPDATED", "Существующая запись MYCLIO исправлена с прежним ID; финансовые поля сохранены.", internalId) };
            _lastSyncStatus = "UPDATED";
            _lastSyncMessage = recovered
                ? "Исправлена одна существующая запись после нечитаемого ответа. Прежний MYCLIO ID и поля подтверждены read-back; повторного Save не было."
                : "Исправлена одна существующая запись MYCLIO. Внутренний ID сохранён, поля подтверждены read-back; другие записи не удалялись.";
            _statusCode = "SUCCESS";
            _statusMessage = _lastSyncMessage;
            _needsRefresh = true;
            ClearPreparedLocked();
        }
        await PersistLastSyncAsync();
        await WriteReportAsync("UPDATED");
    }

    internal PanelActionResult TryStartBatch(string direction, string confirmation)
    {
        if (direction is not ("dikidi_to_myclio" or "myclio_to_dikidi")) return new PanelActionResult(false, "Неизвестное направление пакетного переноса.", 422);
        if (!string.Equals(confirmation.Trim(), "ДОБАВИТЬ ВСЁ", StringComparison.Ordinal))
            return new PanelActionResult(false, "Для пакетного переноса введите точно: ДОБАВИТЬ ВСЁ.", 422);
        long id;
        List<ImportPlan> batch;
        lock (_sync)
        {
            if (_operationActive) return new PanelActionResult(false, "Другая операция уже выполняется.");
            if (_statusCode is "AWAITING_CONFIRMATION" or "AWAITING_DIRECTION") return new PanelActionResult(false, "Сначала завершите или отмените подготовленную запись.");
            if (_needsRefresh || !_hasScan || _classification is null) return new PanelActionResult(false, "Перед «Добавить всё» обновите обе очереди.");
            if (!ProductionBridge.PanelNodeBoolean(_classification.Coverage, "complete")) return new PanelActionResult(false, "Неполное покрытие блокирует пакетный перенос в обе стороны.");
            var entries = (direction == "dikidi_to_myclio" ? _classification.New : _classification.MyclioNew)
                .Where(x => ProductionBridge.PanelNodeBoolean(x, "eligible") && !ProductionBridge.PanelNodeBoolean(x, "skipped")).ToList();
            if (entries.Count == 0) return new PanelActionResult(false, "Нет доступных записей: всё уже перенесено, связано или отмечено «Не переносить».", 422);
            if (direction == "dikidi_to_myclio" && entries.Any(x => !ProductionBridge.PanelNodeBoolean(x, "batch_ready")))
                return new PanelActionResult(false, "Перед «Добавить всё» выберите направление MYCLIO у каждой непропущенной записи.", 422);
            batch = new List<ImportPlan>();
            foreach (var entry in entries)
            {
                var sourceId = ProductionBridge.PanelNodeString(entry, "source_id");
                if (direction == "myclio_to_dikidi")
                {
                    batch.Add(ProductionBridge.PanelBuildDikidiCreatePlan(entry));
                    continue;
                }
                var sourcePlan = _plans.FirstOrDefault(x => x.SourceId == sourceId) ?? throw new InvalidOperationException("План записи устарел; обновите реестр.");
                var payload = ProductionBridge.PanelClone(sourcePlan.Payload)!.AsObject();
                payload["dir"] = ProductionBridge.PanelNodeString(entry, "batch_direction");
                payload["direction"] = direction;
                payload["direction_confirmed_in_panel"] = true;
                batch.Add(new ImportPlan(sourcePlan.Source, payload, sourcePlan.MappingKind + "+explicit_user_batch"));
            }
            if (!BeginOperationLocked("BATCH_RUNNING", $"Подтверждён пакет: {batch.Count} новых записей {DirectionTitle(direction)}. Выполняем по одной с read-back…", out id))
                return new PanelActionResult(false, "Другая операция уже выполняется.");
            _selectedSourceId = "";
            ClearPreparedLocked();
            _import = NewImport();
            _import["status"] = "BATCH_RUNNING";
            _import["operation_kind"] = "USER_CONFIRMED_BULK_CREATE_ONLY";
            _import["direction"] = direction;
            _import["write_confirmed"] = true;
            _import["planned_count"] = batch.Count;
            _lastTransferResults = batch.Select(x => TransferResultRow(x, "QUEUED", "Ожидает своей очереди; Save ещё не выполнялся.")).ToList();
        }
        _ = Task.Run(async () =>
        {
            try { await RunBatchCoreAsync(direction, batch); }
            catch (Exception ex) { await FailOperationAsync("batch", ex); }
            finally { EndOperation(id); await ActivatePanelAsync(); }
        });
        return PanelActionResult.Success();
    }

    private static string DirectionTitle(string direction) => direction == "dikidi_to_myclio" ? "DIKIDI → MYCLIO" : "MYCLIO → DIKIDI";

    private async Task RunBatchCoreAsync(string direction, List<ImportPlan> batch)
    {
        var results = new List<JsonObject>();
        var added = new List<JsonObject>();
        for (var index = 0; index < batch.Count; index++)
        {
            var plan = batch[index];
            lock (_sync)
            {
                _statusMessage = $"{DirectionTitle(direction)}: запись {index + 1} из {batch.Count}. Только один Save для текущей записи, затем read-back.";
                _import["current_index"] = index + 1;
                _import["current_source_id"] = plan.SourceId;
            }
            try
            {
                JsonObject row;
                string targetId;
                if (direction == "dikidi_to_myclio")
                {
                    var completed = await ExecuteInboundBatchItemAsync(plan);
                    targetId = completed.TargetId;
                    row = completed.Row;
                }
                else
                {
                    var completed = await ExecuteOutboundBatchItemAsync(plan);
                    targetId = completed.TargetId;
                    row = completed.Row;
                }
                added.Add(row);
                results.Add(TransferResultRow(plan, "SUCCESS", "Перенос подтверждён обратным чтением противоположной системы.", targetId));
            }
            catch (Exception ex)
            {
                results.Add(TransferResultRow(plan, "ERROR", ex.Message + " Повторный Save не выполнялся."));
                for (var rest = index + 1; rest < batch.Count; rest++) results.Add(TransferResultRow(batch[rest], "NOT_RUN", "Не запускалось после ошибки предыдущей записи."));
                await FinishBatchAsync(direction, results, added, ex.Message);
                return;
            }
            lock (_sync)
            {
                var progress = results.Select(x => ProductionBridge.PanelClone(x)!.AsObject()).ToList();
                progress.AddRange(batch.Skip(results.Count).Select(x => TransferResultRow(x, "QUEUED", "Ожидает своей очереди; Save ещё не выполнялся.")));
                _lastTransferResults = progress;
                _import["batch_results"] = new JsonArray(progress.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray());
            }
        }
        await FinishBatchAsync(direction, results, added, "");
    }

    private async Task<(string TargetId, JsonObject Row)> ExecuteInboundBatchItemAsync(ImportPlan plan)
    {
        var date = ProductionBridge.PanelNodeString(plan.Payload, "date");
        JsonObject initialDay;
        string[] beforeIds;
        lock (_sync)
        {
            initialDay = ProductionBridge.PanelSliceTargetState(_initialState, date);
            beforeIds = ProductionBridge.PanelItemsOnDate(initialDay, date).Where(x => !ProductionBridge.PanelNodeBoolean(x, "deleted"))
                .Select(x => ProductionBridge.PanelNodeString(x, "id")).Where(x => x.Length > 0).OrderBy(x => x, StringComparer.Ordinal).ToArray();
        }
        var prefill = await ProductionBridge.PanelPrefillRollingMyclioBatchFormAsync(_port, _manageUrl, plan, _selfTest);
        var recheck = await ProductionBridge.PanelRecheckRollingPrefillAsync(_port, _manageUrl, plan, initialDay, _selfTest);
        lock (_sync)
        {
            _import["last_prefill"] = prefill;
            _import["last_form_recheck"] = recheck;
            _import["write_attempted"] = true;
        }
        var response = await ProductionBridge.PanelImportRollingOnceWithRecoveryAsync(_port, _manageUrl, plan, initialDay, _import, allowSave: true, _selfTest);
        if (response["item"] is not JsonObject item || ProductionBridge.PanelNodeBoolean(response, "duplicate"))
            throw new InvalidOperationException("MYCLIO не подтвердила создание именно новой записи.");
        var internalId = ProductionBridge.PanelNodeString(item, "id");
        if (internalId.Length == 0) throw new InvalidOperationException("MYCLIO не вернула внутренний ID.");
        var readBack = await ProductionBridge.PanelReadBackRollingRequiredAsync(_port, _manageUrl, plan, internalId, _selfTest);
        ProductionBridge.PanelWriteLedger(plan, internalId);
        var finalDay = await ProductionBridge.PanelReadRollingDayStateViaUiAsync(_port, _manageUrl, _selfTest, date);
        var afterIds = ProductionBridge.PanelItemsOnDate(finalDay, date).Where(x => !ProductionBridge.PanelNodeBoolean(x, "deleted"))
            .Select(x => ProductionBridge.PanelNodeString(x, "id")).OrderBy(x => x, StringComparer.Ordinal).ToArray();
        var expected = beforeIds.Concat(new[] { internalId }).Distinct().OrderBy(x => x, StringComparer.Ordinal).ToArray();
        if (!afterIds.SequenceEqual(expected)) throw new InvalidOperationException("После пакетного создания состав дня MYCLIO отличается от ожидаемого.");
        var row = ResultRow(plan, internalId, "ADDED");
        row["direction"] = "dikidi_to_myclio";
        lock (_sync)
        {
            _initialState = MergeDayState(_initialState, finalDay, date);
            _import["last_read_back"] = readBack;
            RecordLinkLocked(internalId, plan.SourceId, "dikidi_to_myclio");
        }
        return (internalId, row);
    }

    private async Task<(string TargetId, JsonObject Row)> ExecuteOutboundBatchItemAsync(ImportPlan plan)
    {
        var prefill = await ProductionBridge.PanelPrepareDikidiCreateFormAsync(_port, _selfTest, plan);
        var recheck = await ProductionBridge.PanelRecheckDikidiCreateFormAsync(_port, _selfTest, plan);
        lock (_sync)
        {
            _import["last_prefill"] = prefill;
            _import["last_form_recheck"] = recheck;
            _import["write_attempted"] = true;
        }
        var response = await ProductionBridge.PanelCreateDikidiOnceWithRecoveryAsync(_port, _selfTest, plan);
        var dikidiId = ProductionBridge.PanelNodeString(response, "dikidi_id");
        if (dikidiId.Length == 0) throw new InvalidOperationException("DIKIDI не вернула ID новой записи.");
        var readBack = await ProductionBridge.PanelReadBackDikidiRequiredAsync(_port, _selfTest, plan, dikidiId);
        var row = DikidiResultRow(plan, dikidiId, "ADDED");
        lock (_sync)
        {
            _import["last_read_back"] = readBack;
            RecordLinkLocked(plan.SourceId, dikidiId, "myclio_to_dikidi");
        }
        return (dikidiId, row);
    }

    private async Task FinishBatchAsync(string direction, List<JsonObject> results, List<JsonObject> added, string error)
    {
        lock (_sync)
        {
            _lastTransferResults = results.Select(x => ProductionBridge.PanelClone(x)!.AsObject()).ToList();
            _lastAdded = added.Select(x => ProductionBridge.PanelClone(x)!.AsObject()).ToList();
            _lastDuplicates = new List<JsonObject>();
            _lastSyncAt = DateTime.UtcNow.ToString("O");
            _lastSyncStatus = error.Length > 0 ? added.Count > 0 ? "PARTIAL" : "ERROR" : "ADDED";
            _lastSyncMessage = error.Length > 0
                ? $"Пакет остановлен: подтверждено {added.Count} из {results.Count}. {error} Оставшиеся записи не запускались; нажмите «Обновить»."
                : $"Пакет завершён: {added.Count} записей {DirectionTitle(direction)} перенесены и подтверждены read-back. Нажмите «Обновить»: связанные записи не появятся как новые в обратную сторону.";
            _statusCode = error.Length > 0 ? "ERROR" : "SUCCESS";
            _statusMessage = _lastSyncMessage;
            _errorType = error.Length > 0 ? "BATCH_ITEM_ERROR" : "";
            _import["status"] = error.Length > 0 ? "PARTIAL_OR_FAILED" : "PASS";
            _import["error_message"] = error;
            _import["batch_results"] = new JsonArray(results.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray());
            _needsRefresh = true;
            ClearPreparedLocked();
        }
        await PersistLastSyncAsync();
        await WriteReportAsync(error.Length > 0 ? "BATCH_FAIL" : "BATCH_PASS");
    }

    private static JsonObject MergeDayState(JsonObject fullState, JsonObject dayState, string date)
    {
        var result = ProductionBridge.PanelClone(fullState)!.AsObject();
        var items = result["items"]?.AsArray().OfType<JsonObject>()
            .Where(x => ProductionBridge.PanelNodeString(x, "date") != date)
            .Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToList() ?? new List<JsonNode?>();
        items.AddRange(ProductionBridge.PanelItemsOnDate(dayState, date).Select(x => (JsonNode?)ProductionBridge.PanelClone(x)));
        result["items"] = new JsonArray(items.ToArray());
        return result;
    }

    private void ClearPreparedLocked()
    {
        _preparedPlan = null;
        _preparedMode = "";
        _preparedInternalId = "";
    }

    internal PanelActionResult TryCancel()
    {
        lock (_sync)
        {
            if (_operationActive) return new PanelActionResult(false, "Операция уже выполняется и не может быть отменена этой кнопкой.");
            if (_statusCode is not ("AWAITING_CONFIRMATION" or "AWAITING_DIRECTION")) return new PanelActionResult(false, "Сейчас нет ожидающего подтверждения сохранения.");
            _import["status"] = "CANCELED_BY_USER";
            _import["write_confirmed"] = false;
            _import["write_attempted"] = false;
            var targetSystem = _preparedMode == "dikidi_create" ? "DIKIDI" : "MYCLIO";
            ClearPreparedLocked();
            _statusCode = "CANCELED";
            _statusMessage = $"Подготовка отменена. Сохранение в {targetSystem} не выполнялось; панель готова к продолжению.";
            _errorType = "";
        }
        _ = Task.Run(async () => await WriteReportAsync("CANCELED"));
        return PanelActionResult.Success();
    }

    private async Task FailOperationAsync(string stage, Exception ex)
    {
        var writeAttempted = false;
        lock (_sync)
        {
            writeAttempted = ProductionBridge.PanelNodeBoolean(_import, "write_attempted");
            _import["status"] = "FAIL";
            _import["error_type"] = ex.GetType().Name;
            _import["error_message"] = ex.Message;
            _statusCode = "ERROR";
            _statusMessage = ex.Message;
            _errorType = ex.GetType().Name;
            _needsRefresh = true;
            if (stage == "confirm" && _preparedPlan is not null)
                _lastTransferResults = new List<JsonObject> { TransferResultRow(_preparedPlan, "ERROR", ex.Message + " Повторный Save не выполнялся.") };
            ClearPreparedLocked();
            _selectedSourceId = "";
            if (stage == "confirm")
            {
                _lastSyncStatus = "ERROR";
                _lastSyncAt = DateTime.UtcNow.ToString("O");
                _lastSyncMessage = writeAttempted
                    ? "Сохранение могло быть отправлено, но результат требует проверки. Повторный Save не выполнялся. Нажмите «Обновить»."
                    : "Синхронизация остановлена до сохранения. Нажмите «Обновить», чтобы продолжить.";
                _lastAdded = new List<JsonObject>();
                _lastDuplicates = new List<JsonObject>();
            }
        }
        if (stage == "confirm") await PersistLastSyncAsync();
        await WriteReportAsync("FAIL");
    }

    private static JsonObject ResultRow(ImportPlan plan, string internalId, string result)
    {
        var payload = plan.Payload;
        return new JsonObject
        {
            ["source_id"] = plan.SourceId,
            ["internal_id"] = internalId,
            ["direction"] = plan.MappingKind.StartsWith("myclio_to_dikidi", StringComparison.Ordinal) ? "myclio_to_dikidi" : "dikidi_to_myclio",
            ["myclio_id"] = plan.MappingKind.StartsWith("myclio_to_dikidi", StringComparison.Ordinal) ? plan.SourceId : internalId,
            ["dikidi_id"] = plan.MappingKind.StartsWith("myclio_to_dikidi", StringComparison.Ordinal) ? internalId : plan.SourceId,
            ["target_id"] = internalId,
            ["date"] = ProductionBridge.PanelNodeString(payload, "date"),
            ["start"] = ProductionBridge.PanelNodeString(payload, "start"),
            ["end"] = ProductionBridge.PanelNodeString(payload, "end"),
            ["client"] = ProductionBridge.PanelNodeString(payload, "client"),
            ["phone"] = ProductionBridge.PanelNodeString(payload, "phone"),
            ["service"] = ProductionBridge.PanelNodeString(payload, "service"),
            ["staff"] = ProductionBridge.PanelNodeString(payload, "spec"),
            ["result"] = result,
            ["read_back_verified"] = true
        };
    }

    internal PanelActionResult TrySetStaffPhone(string staff, string phone)
    {
        staff = staff.Trim();
        phone = phone.Trim();
        var digits = new string(phone.Where(char.IsDigit).ToArray());
        if (staff.Length == 0 || staff.Length > 80) return new PanelActionResult(false, "Не указан мастер для телефона.", 422);
        if (phone.Length > 30 || digits.Length is < 10 or > 15 || phone.Any(c => !(char.IsDigit(c) || c is '+' or '-' or '(' or ')' or ' ')))
            return new PanelActionResult(false, "Укажите телефон мастера: от 10 до 15 цифр, можно с +, пробелами и скобками.", 422);
        lock (_sync)
        {
            if (_operationActive) return new PanelActionResult(false, "Дождитесь завершения текущей операции.");
            if (_statusCode is "AWAITING_CONFIRMATION" or "AWAITING_DIRECTION") return new PanelActionResult(false, "Сначала завершите или отмените подготовленную запись.");
            if (_needsRefresh || !_hasScan || _classification is null || _window is null) return new PanelActionResult(false, "Сначала обновите реестр.");
            var matching = _plans.Where(x => Program.GetString(x.Source, "record_type") == "time_block" &&
                ProductionBridge.PanelNodeString(x.Payload, "spec") == staff).ToList();
            if (matching.Count == 0) return new PanelActionResult(false, "Этот мастер не найден среди блокировок времени текущего периода.", 404);
            _staffPhones[staff] = phone;
            foreach (var plan in matching) plan.Payload["phone"] = phone;
            _classification = RollingSync.Classify(_window, _scans, _plans, _skipped, _initialState, _decisions, _recordLinks);
            EnrichClassification(_classification, _plans);
            _selectedSourceId = "";
            _statusCode = "READY";
            _statusMessage = "Телефон мастера сохранён локально. Теперь явно выберите блокировку времени для переноса как записи мастера на себя.";
            _import["staff_phone_mapping_updated"] = true;
            PersistStaffPhonesLocked();
        }
        _ = Task.Run(async () => await WriteReportAsync("STAFF_PHONE_SAVED"));
        return PanelActionResult.Success();
    }

    private static JsonArray CloneEntries(IEnumerable<JsonObject> entries, string selectedSourceId)
    {
        var rows = new JsonArray();
        foreach (var entry in entries)
        {
            var row = ProductionBridge.PanelClone(entry)!.AsObject();
            row["selected"] = ProductionBridge.PanelNodeString(row, "source_id") == selectedSourceId;
            rows.Add(row);
        }
        return rows;
    }

    internal JsonObject GetState()
    {
        lock (_sync)
        {
            var newRows = _classification is null ? new JsonArray() : CloneEntries(_classification.New, _selectedSourceId);
            var myclioNewRows = _classification is null ? new JsonArray() : CloneEntries(_classification.MyclioNew, _selectedSourceId);
            var reviewRows = _classification is null ? new JsonArray() : CloneEntries(_classification.Review, _selectedSourceId);
            var myclioReviewRows = _classification is null ? new JsonArray() : CloneEntries(_classification.MyclioReview, "");
            var linkedRows = _classification is null ? new JsonArray() : CloneEntries(_classification.Linked, _selectedSourceId);
            var outsideRows = _classification is null ? new JsonArray() : CloneEntries(_classification.Outside, "");
            var records = new JsonArray();
            foreach (var row in newRows.Concat(reviewRows).Concat(linkedRows)) records.Add(ProductionBridge.PanelClone(row));
            var selectedPlan = _plans.FirstOrDefault(x => x.SourceId == _selectedSourceId);
            ImportPlan? outboundSelectedPlan = null;
            if (_preparedPlan is null && _classification is not null)
            {
                var outbound = _classification.MyclioNew.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == _selectedSourceId);
                if (outbound is not null) outboundSelectedPlan = ProductionBridge.PanelBuildDikidiCreatePlan(outbound);
            }
            var displayPlan = _preparedPlan ?? selectedPlan ?? outboundSelectedPlan;
            var selectedEntry = _classification?.New.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == _selectedSourceId)
                ?? _classification?.MyclioNew.FirstOrDefault(x => ProductionBridge.PanelNodeString(x, "source_id") == _selectedSourceId);
            var coverage = _classification is null ? new JsonObject { ["complete"] = false, ["days"] = new JsonArray() } : ProductionBridge.PanelClone(_classification.Coverage)!.AsObject();
            var awaitingDirection = _statusCode == "AWAITING_DIRECTION";
            var writeAllowed = displayPlan is not null && (_preparedMode == "dikidi_create"
                ? ProductionBridge.PanelDikidiWriteAllowed(displayPlan)
                : ProductionBridge.PanelRollingWriteAllowed(displayPlan, _selfTest));
            var canSync = !_operationActive && _statusCode != "AWAITING_CONFIRMATION" && _preparedMode != "dikidi_create" &&
                          (awaitingDirection && _preparedPlan is not null ||
                           !awaitingDirection && selectedPlan is not null && selectedEntry is not null && ProductionBridge.PanelNodeBoolean(selectedEntry, "eligible") &&
                           !ProductionBridge.PanelNodeBoolean(selectedEntry, "skipped") && writeAllowed && !_needsRefresh);
            var state = new JsonObject
            {
                ["version"] = ProductionBridge.PanelVersion,
                ["mode"] = _selfTest ? "PANEL_CUSTOM_WINDOW_SELF_TEST" : "PRODUCTION_PANEL_SINGLE_CONFIRMED_WRITES",
                ["self_test"] = _selfTest,
                ["target_date"] = _window?.StartLocal.ToString("yyyy-MM-dd") ?? "",
                ["target_date_ru"] = _window?.StartLocal.ToString("dd.MM.yyyy HH:mm:ss") ?? "Период задаётся в панели",
                ["confirm_phrase"] = ProductionBridge.PanelRollingConfirmPhrase(_selfTest),
                ["suggested_window"] = RollingSync.CreateWindow(_selfTest).Report(),
                ["window"] = _window?.Report() ?? new JsonObject
                {
                    ["start_local_display"] = "Задайте начало",
                    ["end_local_display"] = "Задайте конец",
                    ["timezone"] = "Europe/Moscow",
                    ["interval"] = "[start; end)",
                    ["calendar_dates"] = new JsonArray()
                },
                ["coverage"] = coverage,
                ["write_policy"] = new JsonObject
                {
                    ["self_test_writes"] = _selfTest,
                    ["production_rolling_writes"] = true,
                    ["single_confirmed_create"] = true,
                    ["single_confirmed_update"] = true,
                    ["user_confirmed_bulk_create"] = true,
                    ["dikidi_visible_ui_create"] = true,
                    ["bulk_automatic_writes"] = false,
                    ["selected_write_allowed"] = writeAllowed,
                    ["message"] = _selfTest
                        ? "Два направления проверяются только на изолированном стенде. Это не подтверждение LIVE."
                        : "Создаются только новые записи после вашего действия и подтверждения. «Добавить всё» не изменяет, не отменяет и не удаляет существующие записи. DIKIDI — только через видимую форму и read-back."
                },
                ["operation"] = new JsonObject
                {
                    ["id"] = _operationSequence,
                    ["code"] = _statusCode,
                    ["message"] = _statusMessage,
                    ["busy"] = _operationActive,
                    ["error_type"] = _errorType,
                    ["updated_at_utc"] = _operationStartedAt
                },
                ["browser"] = ProductionBridge.PanelClone(_browser),
                ["registries"] = new JsonObject
                {
                    ["new"] = newRows,
                    ["myclio_new"] = myclioNewRows,
                    ["review"] = reviewRows,
                    ["myclio_review"] = myclioReviewRows,
                    ["linked"] = linkedRows,
                    ["counts"] = new JsonObject
                    {
                        ["new"] = newRows.Count,
                        ["myclio_new"] = myclioNewRows.Count,
                        ["review"] = reviewRows.Count,
                        ["myclio_review"] = myclioReviewRows.Count,
                        ["linked"] = linkedRows.Count
                    }
                },
                ["scan"] = new JsonObject
                {
                    ["has_data"] = _hasScan,
                    ["stale"] = _needsRefresh,
                    ["last_refresh_at_utc"] = _lastRefreshAt,
                    ["records_discovered"] = records.Count,
                    ["client_count"] = records.Count(x => ProductionBridge.PanelNodeString(x!.AsObject(), "record_type") == "booking"),
                    ["block_count"] = records.Count(x => ProductionBridge.PanelNodeString(x!.AsObject(), "record_type") == "time_block"),
                    ["details_read"] = records.Count(x => ProductionBridge.PanelNodeBoolean(x!.AsObject(), "details_read")),
                    ["new_count"] = newRows.Count,
                    ["eligible_count"] = newRows.Count(x => ProductionBridge.PanelNodeBoolean(x!.AsObject(), "eligible")),
                    ["myclio_new_count"] = myclioNewRows.Count,
                    ["myclio_eligible_count"] = myclioNewRows.Count(x => ProductionBridge.PanelNodeBoolean(x!.AsObject(), "eligible")),
                    ["myclio_review_count"] = myclioReviewRows.Count,
                    ["batch_ready_inbound"] = newRows.Count(x => ProductionBridge.PanelNodeBoolean(x!.AsObject(), "batch_ready")),
                    ["batch_ready_outbound"] = myclioNewRows.Count(x => ProductionBridge.PanelNodeBoolean(x!.AsObject(), "batch_ready")),
                    ["review_count"] = reviewRows.Count,
                    ["linked_count"] = linkedRows.Count,
                    ["outside_window_count"] = outsideRows.Count,
                    ["records"] = records,
                    ["outside_records"] = outsideRows
                },
                ["selection"] = new JsonObject
                {
                    ["source_id"] = _selectedSourceId,
                    ["prepared_source_id"] = _preparedPlan?.SourceId ?? "",
                    ["prepared_mode"] = _preparedMode,
                    ["prepared_internal_id"] = _preparedInternalId,
                    ["plan"] = displayPlan is null ? null : ProductionBridge.PanelPlanReport(displayPlan),
                    ["can_sync"] = canSync,
                    ["write_allowed"] = writeAllowed,
                    ["write_blocked_reason"] = displayPlan is null || writeAllowed ? "" : "Заполните обязательные поля; для блокировки времени нужен телефон мастера.",
                    ["awaiting_direction"] = awaitingDirection,
                    ["awaiting_confirmation"] = _statusCode == "AWAITING_CONFIRMATION",
                    ["needs_refresh"] = _needsRefresh
                },
                ["transfer"] = new JsonObject
                {
                    ["directions"] = new JsonArray("dikidi_to_myclio", "myclio_to_dikidi"),
                    ["direction_options"] = new JsonArray(_directionOptions.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray()),
                    ["batch_confirm_phrase"] = "ДОБАВИТЬ ВСЁ",
                    ["inbound_count"] = newRows.Count,
                    ["outbound_count"] = myclioNewRows.Count,
                    ["inbound_ready"] = newRows.Count(x => ProductionBridge.PanelNodeBoolean(x!.AsObject(), "batch_ready")),
                    ["outbound_ready"] = myclioNewRows.Count(x => ProductionBridge.PanelNodeBoolean(x!.AsObject(), "batch_ready")),
                    ["decision_count"] = _transferDecisions.Count,
                    ["confirmed_link_count"] = _recordLinks.Count,
                    ["results"] = new JsonArray(_lastTransferResults.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray()),
                    ["existing_update_delete_cancel"] = false
                },
                ["decisions"] = new JsonObject
                {
                    ["count"] = _decisions.Count,
                    ["transfer_count"] = _transferDecisions.Count,
                    ["confirmed_links"] = _recordLinks.Count,
                    ["storage"] = "LOCAL_AUDITED_DECISIONS_AND_CONFIRMED_ID_LINKS",
                    ["automatic_delete_or_replace"] = false
                },
                ["staff_phones"] = new JsonObject
                {
                    ["configured_count"] = _staffPhones.Count,
                    ["storage"] = "LOCAL_ONLY_PANEL_STAFF_PHONES",
                    ["included_in_sanitized_reports"] = false
                },
                ["last_sync"] = new JsonObject
                {
                    ["status"] = _lastSyncStatus,
                    ["completed_at_utc"] = _lastSyncAt,
                    ["message"] = _lastSyncMessage,
                    ["added"] = new JsonArray(_lastAdded.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray()),
                    ["duplicates"] = new JsonArray(_lastDuplicates.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray()),
                    ["transfer_results"] = new JsonArray(_lastTransferResults.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray()),
                    ["added_count"] = _lastAdded.Count,
                    ["duplicate_count"] = _lastDuplicates.Count
                },
                ["latest_local_report"] = _latestLocalReport,
                ["dikidi_create_supported"] = true,
                ["writes_to_dikidi"] = ProductionBridge.PanelNodeBoolean(_import, "write_attempted") &&
                    ProductionBridge.PanelNodeString(_import, "direction") == "myclio_to_dikidi",
                ["financial_fields_transferred"] = false
            };
            if (_selfTest && _staging is not null) state["test_stats"] = _staging.GetStatsSnapshot();
            return state;
        }
    }

    private string LastSyncPath => Path.Combine(_dataRoot, "panel-last-sync.json");
    private string DecisionsPath => Path.Combine(_dataRoot, "panel-duplicate-decisions.json");
    private string RecordLinksPath => Path.Combine(_dataRoot, "panel-record-links.json");
    private string TransferDecisionsPath => Path.Combine(_dataRoot, "panel-transfer-decisions.json");
    private string StaffPhonesPath => Path.Combine(_dataRoot, "panel-staff-phones.json");

    private void LoadRecordLinks()
    {
        if (!File.Exists(RecordLinksPath)) return;
        try
        {
            var saved = JsonNode.Parse(File.ReadAllText(RecordLinksPath))?.AsObject();
            var items = saved?["items"]?.AsObject();
            if (items is null) return;
            _recordLinks = items.Where(x => x.Value is JsonObject).ToDictionary(x => x.Key, x => ProductionBridge.PanelClone(x.Value)!.AsObject(), StringComparer.Ordinal);
            if (_recordLinks.Any(x => ProductionBridge.PanelNodeString(x.Value, "myclio_id") != x.Key ||
                                      ProductionBridge.PanelNodeString(x.Value, "dikidi_id").Length == 0 ||
                                      !ProductionBridge.PanelNodeBoolean(x.Value, "confirmed_by_read_back")))
                throw new InvalidOperationException("Локальный реестр связей содержит неполную, противоречивую или не подтверждённую read-back пару ID.");
        }
        catch (Exception ex) when (ex is JsonException or IOException)
        {
            throw new InvalidOperationException("Локальный реестр связей повреждён. Создание новых записей остановлено до исправления файла вне ZIP.", ex);
        }
    }

    private void RecordLinkLocked(string myclioId, string dikidiId, string direction)
    {
        if (myclioId.Length == 0 || dikidiId.Length == 0) throw new InvalidOperationException("Нельзя сохранить связь без обоих подтверждённых ID.");
        if (_recordLinks.TryGetValue(myclioId, out var old) &&
            (ProductionBridge.PanelNodeString(old, "dikidi_id") != dikidiId))
            throw new InvalidOperationException("MYCLIO ID уже связан с другим DIKIDI ID. Связь не перезаписана.");
        if (_recordLinks.Any(x => x.Key != myclioId && ProductionBridge.PanelNodeString(x.Value, "dikidi_id") == dikidiId))
            throw new InvalidOperationException("DIKIDI ID уже связан с другой записью MYCLIO. Связь не перезаписана.");
        _recordLinks[myclioId] = new JsonObject
        {
            ["myclio_id"] = myclioId,
            ["dikidi_id"] = dikidiId,
            ["created_by_direction"] = direction,
            ["confirmed_by_read_back"] = true,
            ["confirmed_at_utc"] = DateTime.UtcNow.ToString("O"),
            ["automatic_delete_or_replace"] = false
        };
        var saved = new JsonObject
        {
            ["version"] = 1,
            ["local_only"] = true,
            ["items"] = new JsonObject(_recordLinks.OrderBy(x => x.Key, StringComparer.Ordinal)
                .Select(x => new KeyValuePair<string, JsonNode?>(x.Key, ProductionBridge.PanelClone(x.Value))).ToArray())
        };
        var temp = RecordLinksPath + ".tmp";
        File.WriteAllText(temp, saved.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        File.Move(temp, RecordLinksPath, true);
    }

    private void LoadTransferDecisions()
    {
        if (!File.Exists(TransferDecisionsPath)) return;
        try
        {
            var saved = JsonNode.Parse(File.ReadAllText(TransferDecisionsPath))?.AsObject();
            var items = saved?["items"]?.AsObject();
            if (items is null) return;
            _transferDecisions = items.Where(x => x.Value is JsonObject)
                .ToDictionary(x => x.Key, x => ProductionBridge.PanelClone(x.Value)!.AsObject(), StringComparer.Ordinal);
        }
        catch (Exception ex) when (ex is JsonException or IOException)
        {
            throw new InvalidOperationException("Локальный файл решений «Перенести / Не переносить» повреждён. Операции остановлены.", ex);
        }
    }

    private void PersistTransferDecisionsLocked()
    {
        var saved = new JsonObject
        {
            ["version"] = 1,
            ["local_only"] = true,
            ["automatic_delete_or_replace"] = false,
            ["items"] = new JsonObject(_transferDecisions.OrderBy(x => x.Key, StringComparer.Ordinal)
                .Select(x => new KeyValuePair<string, JsonNode?>(x.Key, ProductionBridge.PanelClone(x.Value))).ToArray())
        };
        var temp = TransferDecisionsPath + ".tmp";
        File.WriteAllText(temp, saved.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        File.Move(temp, TransferDecisionsPath, true);
    }

    private void LoadStaffPhones()
    {
        if (!File.Exists(StaffPhonesPath)) return;
        try
        {
            var saved = JsonNode.Parse(File.ReadAllText(StaffPhonesPath))?.AsObject();
            var items = saved?["items"]?.AsObject();
            if (items is null) return;
            _staffPhones = items.Where(x => x.Value is JsonValue)
                .ToDictionary(x => x.Key, x => ProductionBridge.PanelNodeString(items, x.Key), StringComparer.Ordinal);
        }
        catch (Exception ex) when (ex is JsonException or IOException)
        {
            throw new InvalidOperationException("Локальный файл телефонов мастеров повреждён. Запись блокировок остановлена до исправления файла вне ZIP.", ex);
        }
    }

    private void PersistStaffPhonesLocked()
    {
        var items = new JsonObject();
        foreach (var pair in _staffPhones.OrderBy(x => x.Key, StringComparer.Ordinal)) items[pair.Key] = pair.Value;
        var saved = new JsonObject { ["version"] = 1, ["local_only"] = true, ["items"] = items };
        var temp = StaffPhonesPath + ".tmp";
        File.WriteAllText(temp, saved.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        File.Move(temp, StaffPhonesPath, true);
    }

    private void LoadLastSync()
    {
        if (!File.Exists(LastSyncPath)) return;
        try
        {
            var saved = JsonNode.Parse(File.ReadAllText(LastSyncPath))?.AsObject();
            if (saved is null) return;
            _lastSyncStatus = ProductionBridge.PanelNodeString(saved, "status");
            _lastSyncAt = ProductionBridge.PanelNodeString(saved, "completed_at_utc");
            _lastSyncMessage = ProductionBridge.PanelNodeString(saved, "message");
            _lastAdded = saved["added"]?.AsArray().OfType<JsonObject>().Select(x => ProductionBridge.PanelClone(x)!.AsObject()).ToList() ?? new();
            _lastDuplicates = saved["duplicates"]?.AsArray().OfType<JsonObject>().Select(x => ProductionBridge.PanelClone(x)!.AsObject()).ToList() ?? new();
            _lastTransferResults = saved["transfer_results"]?.AsArray().OfType<JsonObject>().Select(x => ProductionBridge.PanelClone(x)!.AsObject()).ToList() ?? new();
        }
        catch (Exception ex) when (ex is JsonException or IOException)
        {
            _lastSyncMessage = "Прежний результат панели не прочитан. Перед новой синхронизацией обновите список.";
        }
    }

    private void LoadDecisions()
    {
        if (!File.Exists(DecisionsPath)) return;
        try
        {
            var saved = JsonNode.Parse(File.ReadAllText(DecisionsPath))?.AsObject();
            var items = saved?["items"]?.AsObject();
            if (items is null) return;
            _decisions = items.Where(x => x.Value is JsonObject).ToDictionary(x => x.Key, x => ProductionBridge.PanelClone(x.Value)!.AsObject(), StringComparer.Ordinal);
        }
        catch (Exception ex) when (ex is JsonException or IOException)
        {
            throw new InvalidOperationException("Локальный реестр решений по дублям повреждён. Новые операции остановлены; проверьте файл вне ZIP.", ex);
        }
    }

    private void PersistDecisionsLocked()
    {
        var saved = new JsonObject
        {
            ["version"] = 1,
            ["automatic_delete_or_replace"] = false,
            ["items"] = new JsonObject(_decisions.OrderBy(x => x.Key, StringComparer.Ordinal)
                .Select(x => new KeyValuePair<string, JsonNode?>(x.Key, ProductionBridge.PanelClone(x.Value))).ToArray())
        };
        var temp = DecisionsPath + ".tmp";
        File.WriteAllText(temp, saved.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        File.Move(temp, DecisionsPath, true);
    }

    private async Task PersistLastSyncAsync()
    {
        JsonObject saved;
        lock (_sync)
        {
            saved = new JsonObject
            {
                ["version"] = 1,
                ["status"] = _lastSyncStatus,
                ["completed_at_utc"] = _lastSyncAt,
                ["message"] = _lastSyncMessage,
                ["added"] = new JsonArray(_lastAdded.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray()),
                ["duplicates"] = new JsonArray(_lastDuplicates.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray()),
                ["transfer_results"] = new JsonArray(_lastTransferResults.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray())
            };
        }
        var temp = LastSyncPath + ".tmp";
        await File.WriteAllTextAsync(temp, saved.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        File.Move(temp, LastSyncPath, true);
    }

    private async Task WriteReportAsync(string result)
    {
        JsonObject local;
        JsonObject summary;
        string stamp;
        lock (_sync)
        {
            stamp = DateTime.UtcNow.ToString("yyyyMMdd-HHmmss-fff");
            var writeAttempted = ProductionBridge.PanelNodeBoolean(_import, "write_attempted");
            var writeDirection = ProductionBridge.PanelNodeString(_import, "direction");
            var writesToDikidi = writeAttempted && writeDirection == "myclio_to_dikidi";
            var writesToMyclio = writeAttempted && writeDirection != "myclio_to_dikidi";
            var registries = _classification is null ? new JsonObject() : new JsonObject
            {
                ["new"] = CloneEntries(_classification.New, _selectedSourceId),
                ["myclio_new"] = CloneEntries(_classification.MyclioNew, _selectedSourceId),
                ["review"] = CloneEntries(_classification.Review, _selectedSourceId),
                ["myclio_review"] = CloneEntries(_classification.MyclioReview, ""),
                ["linked"] = CloneEntries(_classification.Linked, _selectedSourceId),
                ["outside_window"] = CloneEntries(_classification.Outside, "")
            };
            local = new JsonObject
            {
                ["experiment"] = "MYCLIO-DIKIDI-Persistent-Panel-Custom-Window",
                ["version"] = ProductionBridge.PanelVersion,
                ["created_at_utc"] = _operationStartedAt,
                ["completed_at_utc"] = DateTime.UtcNow.ToString("O"),
                ["mode"] = _selfTest ? "PANEL_CUSTOM_WINDOW_SELF_TEST" : "PRODUCTION_PANEL_SINGLE_CONFIRMED_WRITES",
                ["window"] = _window?.Report(),
                ["coverage"] = _classification is null ? null : ProductionBridge.PanelClone(_classification.Coverage),
                ["result"] = result,
                ["error_type"] = _errorType.Length > 0 ? _errorType : null,
                ["error_message"] = result == "FAIL" || result == "STARTUP_FAIL" ? _statusMessage : null,
                ["writes_to_dikidi"] = writesToDikidi,
                ["writes_to_dikidi_production"] = !_selfTest && writesToDikidi,
                ["writes_to_dikidi_staging"] = _selfTest && writesToDikidi,
                ["writes_to_myclio_production"] = !_selfTest && writesToMyclio,
                ["writes_to_myclio_staging"] = _selfTest && writesToMyclio,
                ["automatic_delete_or_replace"] = false,
                ["privacy"] = "LOCAL_FULL_REPORT_NO_PASSWORDS_COOKIES_SESSION_STORAGE_OR_TOKENS",
                ["browser"] = ProductionBridge.PanelClone(_browser),
                ["panel_operation"] = new JsonObject
                {
                    ["code"] = _statusCode,
                    ["message"] = _statusMessage,
                    ["sequence"] = _operationSequence,
                    ["selected_source_id"] = _selectedSourceId,
                    ["needs_refresh"] = _needsRefresh
                },
                ["production_import"] = ProductionBridge.PanelClone(_import),
                ["registries"] = registries,
                ["duplicate_decisions"] = new JsonObject(_decisions.OrderBy(x => x.Key, StringComparer.Ordinal)
                    .Select(x => new KeyValuePair<string, JsonNode?>(x.Key, ProductionBridge.PanelClone(x.Value))).ToArray()),
                ["transfer_decisions"] = new JsonObject(_transferDecisions.OrderBy(x => x.Key, StringComparer.Ordinal)
                    .Select(x => new KeyValuePair<string, JsonNode?>(x.Key, ProductionBridge.PanelClone(x.Value))).ToArray()),
                ["confirmed_record_links"] = new JsonObject(_recordLinks.OrderBy(x => x.Key, StringComparer.Ordinal)
                    .Select(x => new KeyValuePair<string, JsonNode?>(x.Key, ProductionBridge.PanelClone(x.Value))).ToArray()),
                ["last_sync"] = new JsonObject
                {
                    ["status"] = _lastSyncStatus,
                    ["completed_at_utc"] = _lastSyncAt,
                    ["message"] = _lastSyncMessage,
                    ["added"] = new JsonArray(_lastAdded.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray()),
                    ["duplicates"] = new JsonArray(_lastDuplicates.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray()),
                    ["transfer_results"] = new JsonArray(_lastTransferResults.Select(x => (JsonNode?)ProductionBridge.PanelClone(x)).ToArray())
                },
                ["pages"] = new JsonArray(_scans.Select(x => (JsonNode?)JsonNode.Parse(x.Local.GetRawText())).ToArray())
            };
            if (_staging is not null) local["staging_stats"] = _staging.GetStatsSnapshot();
            else local["production_note"] = "Штатные уведомления MYCLIO не отключались; мост не вызывает их отдельно. Создание DIKIDI выполняется только через видимую форму после действия пользователя. Существующие записи не удаляются и не отменяются; пакетный перенос создаёт только новые записи.";

            summary = new JsonObject
            {
                ["experiment"] = "MYCLIO-DIKIDI-Persistent-Panel-Custom-Window",
                ["version"] = ProductionBridge.PanelVersion,
                ["created_at_utc"] = _operationStartedAt,
                ["completed_at_utc"] = DateTime.UtcNow.ToString("O"),
                ["mode"] = local["mode"]?.GetValue<string>(),
                ["window"] = _window?.Report(),
                ["coverage"] = _classification is null ? null : ProductionBridge.PanelClone(_classification.Coverage),
                ["result"] = result,
                ["error_type"] = local["error_type"]?.GetValue<string>(),
                ["writes_to_dikidi"] = writesToDikidi,
                ["writes_to_dikidi_production"] = !_selfTest && writesToDikidi,
                ["writes_to_dikidi_staging"] = _selfTest && writesToDikidi,
                ["writes_to_myclio_production"] = local["writes_to_myclio_production"]?.GetValue<bool>(),
                ["writes_to_myclio_staging"] = local["writes_to_myclio_staging"]?.GetValue<bool>(),
                ["automatic_delete_or_replace"] = false,
                ["privacy"] = "SANITIZED_SUMMARY_NO_CLIENT_VALUES_OR_CREDENTIALS",
                ["browser"] = ProductionBridge.PanelClone(_browser),
                ["operation_code"] = _statusCode,
                ["record_key"] = _preparedPlan is null ? "" : Program.ShortHash(_preparedPlan.SourceId),
                ["records_discovered"] = _classification?.InWindowRecords().Count() ?? 0,
                ["new_count"] = _classification?.New.Count ?? 0,
                ["myclio_new_count"] = _classification?.MyclioNew.Count ?? 0,
                ["eligible_count"] = _classification?.New.Count(x => ProductionBridge.PanelNodeBoolean(x, "eligible")) ?? 0,
                ["myclio_eligible_count"] = _classification?.MyclioNew.Count(x => ProductionBridge.PanelNodeBoolean(x, "eligible")) ?? 0,
                ["review_count"] = _classification?.Review.Count ?? 0,
                ["myclio_review_count"] = _classification?.MyclioReview.Count ?? 0,
                ["linked_count"] = _classification?.Linked.Count ?? 0,
                ["outside_window_count"] = _classification?.Outside.Count ?? 0,
                ["duplicate_decisions_count"] = _decisions.Count,
                ["transfer_decisions_count"] = _transferDecisions.Count,
                ["confirmed_record_links_count"] = _recordLinks.Count,
                ["write_confirmed"] = ProductionBridge.PanelNodeBoolean(_import, "write_confirmed"),
                ["write_attempted"] = writeAttempted,
                ["last_sync_status"] = _lastSyncStatus,
                ["last_sync_added_count"] = _lastAdded.Count,
                ["last_sync_duplicate_count"] = _lastDuplicates.Count,
                ["staging_stats"] = _staging?.GetStatsSnapshot(),
                ["pages"] = new JsonArray(_scans.Select(x => (JsonNode?)JsonNode.Parse(x.Public.GetRawText())).ToArray())
            };
        }

        var localPath = Path.Combine(_outputDirectory, $"dikidi-existing-records-{stamp}.json");
        var publicPath = Path.Combine(_outputDirectory, $"dikidi-scan-summary-{stamp}.json");
        var textPath = Path.Combine(_outputDirectory, $"dikidi-scan-summary-{stamp}.txt");
        await File.WriteAllTextAsync(localPath, local.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        await File.WriteAllTextAsync(publicPath, summary.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        var lines = new[]
        {
            "MYCLIO ↔ DIKIDI — две очереди новых записей, версия " + ProductionBridge.PanelVersion,
            "Результат: " + result,
            "Начало окна (Москва): " + ProductionBridge.PanelNodeString(_window?.Report(), "start_local_display"),
            "Конец окна, исключая (Москва): " + ProductionBridge.PanelNodeString(_window?.Report(), "end_local_display"),
            "Интервал: [выбранное начало; выбранный конец)",
            "DIKIDI: создание только новых записей через видимый UI после явного подтверждения; существующие записи, отмены и удаления мостом не изменялись.",
            "Деньги, оплата и вознаграждение: не переносились.",
            "Автоматическое удаление или замена MYCLIO: не выполнялись.",
            "Есть в DIKIDI, нет в MYCLIO: " + summary["new_count"]?.GetValue<int>(),
            "Есть в MYCLIO, нет в DIKIDI: " + summary["myclio_new_count"]?.GetValue<int>(),
            "На проверке совпадений: " + (summary["review_count"]?.GetValue<int>() + summary["myclio_review_count"]?.GetValue<int>()),
            "Уже связаны: " + summary["linked_count"]?.GetValue<int>(),
            "За пределами окна: " + summary["outside_window_count"]?.GetValue<int>(),
            "Попытка сохранения MYCLIO: " + summary["writes_to_myclio_staging"]?.GetValue<bool>() + " (staging); production: " + summary["writes_to_myclio_production"]?.GetValue<bool>(),
            "Попытка сохранения DIKIDI: " + summary["writes_to_dikidi_staging"]?.GetValue<bool>() + " (staging); production: " + summary["writes_to_dikidi_production"]?.GetValue<bool>(),
            "Добавлено за последнюю синхронизацию: " + summary["last_sync_added_count"]?.GetValue<int>()
        };
        await File.WriteAllTextAsync(textPath, string.Join(Environment.NewLine, lines), Program.Utf8NoBom);
        lock (_sync) _latestLocalReport = localPath;
    }
}
