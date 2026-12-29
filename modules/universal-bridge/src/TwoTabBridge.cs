using System.Diagnostics;
using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MyclioSafeInbound;

internal sealed record BrowserPage(string Id, string Url, string Socket);
internal sealed record BrowserLaunch(int Port, Process? Process);
internal sealed record ServiceMap(string Dir, string Service, string Kind);
internal sealed record ImportPlan(JsonElement Source, JsonObject Payload, string MappingKind)
{
    internal string SourceId => Program.GetString(Source, "source_id");
}

internal static class TwoTabBridge
{
    private const string Version = "4.0";
    private static readonly Dictionary<string, ServiceMap> ServiceAliases = new(StringComparer.Ordinal)
    {
        ["Массаж релакс 20"] = new("Массаж и СПА", "Релакс 20", "explicit_alias"),
        ["Массаж релакс 30"] = new("Массаж и СПА", "Релакс 30", "explicit_alias"),
        ["Массаж спины фитнес женский"] = new("Массаж и СПА", "Спины женский", "explicit_alias")
    };

    internal static async Task<int> RunAsync()
    {
        Console.OutputEncoding = Encoding.UTF8;
        Console.InputEncoding = Encoding.UTF8;
        var selfTest = Environment.GetEnvironmentVariable("MYCLIO_POC_ALLOW_LOOPBACK") == "1";
        var noPause = Environment.GetEnvironmentVariable("MYCLIO_POC_NO_PAUSE") == "1";
        var dataRoot = Environment.GetEnvironmentVariable("MYCLIO_DATA_DIR") ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MYCLIO", "DIKIDI-Bridge");
        var outputDirectory = Environment.GetEnvironmentVariable("MYCLIO_POC_OUTPUT_DIR") ?? Path.Combine(dataRoot, "Результаты");
        var profile = selfTest
            ? Path.Combine(Path.GetTempPath(), "MYCLIO-TWO-TAB-" + Guid.NewGuid().ToString("N"))
            : Path.Combine(dataRoot, "ChromeProfile");
        Directory.CreateDirectory(dataRoot);
        Directory.CreateDirectory(outputDirectory);
        Directory.CreateDirectory(profile);

        var startedAt = DateTime.UtcNow;
        var stamp = startedAt.ToString("yyyyMMdd-HHmmss");
        var scans = new List<ScanResult>();
        var import = new JsonObject { ["status"] = "NOT_ATTEMPTED" };
        var browser = new JsonObject();
        StagingServer? staging = null;
        Process? chrome = null;
        var cdpPort = 0;
        var cdpReady = false;
        string? failure = null;
        string? failureMessage = null;

        PrintHeader();
        try
        {
            staging = new StagingServer(dataRoot, selfTest);
            await staging.StartAsync();
            var dikidiUrl = selfTest
                ? Environment.GetEnvironmentVariable("MYCLIO_POC_START_URL") ?? throw new InvalidOperationException("Не задан тестовый журнал.")
                : Program.DikidiStartUrl;
            if (selfTest && !Program.IsDikidiJournalPage(dikidiUrl, true)) throw new InvalidOperationException("Недопустимый адрес тестового журнала.");

            var launch = await PrepareBrowserAsync(dataRoot, profile, staging.ManageUrl, dikidiUrl, selfTest);
            chrome = launch.Process;
            cdpPort = launch.Port;
            await Program.WaitForCdp(cdpPort, TimeSpan.FromSeconds(35));
            cdpReady = true;
            await EnsureTabsAsync(cdpPort, staging.ManageUrl, dikidiUrl, selfTest);
            browser = await DescribeBrowserAsync(cdpPort, staging, selfTest);
            await WaitForMyclioReadyAsync(cdpPort, staging);

            Console.WriteLine("ДЕЙСТВИЯ ВЛАДЕЛЬЦА:");
            Console.WriteLine("1. В открывшемся отдельном Chrome самостоятельно войдите в DIKIDI Business.");
            Console.WriteLine("2. На вкладке DIKIDI откройте журнал с УЖЕ СУЩЕСТВУЮЩИМИ записями.");
            Console.WriteLine("3. В DIKIDI ничего не создавайте, не переносите и не отменяйте.");
            Console.WriteLine("4. Вернитесь в это окно и нажмите Enter.");
            Console.WriteLine("Вкладка MYCLIO — изолированный локальный тест, не рабочая админка.");
            Console.WriteLine();
            if (!noPause) Console.ReadLine();

            scans = await Program.CaptureAllowedPages(cdpPort, selfTest);
            if (scans.Count == 0) throw new InvalidOperationException("Вкладка журнала DIKIDI не найдена. Откройте журнал и повторите запуск.");

            using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(15) };
            var content = await GetContentAsync(http, staging);
            var initialState = await GetStateAsync(http, staging);
            var plans = BuildPlans(scans, content, initialState["meta"]!.AsObject(), out var skipped);
            import["records_discovered"] = scans.Sum(x => Program.GetRecords(x.Local).Count);
            import["eligible_records"] = plans.Count;
            import["skipped_records"] = skipped;
            var plan = plans.FirstOrDefault() ?? throw new InvalidOperationException(
                "Нет клиентской записи, которую можно безопасно перенести: проверьте полноту данных и точный mapping услуги/мастера.");

            import["plan"] = PlanReport(plan);
            PrintPlan(plan);
            var initialResponse = await PostImportWithReadBackRecoveryAsync(http, staging, plan);
            import["initial_result"] = initialResponse;
            if (initialResponse["item"] is not JsonObject createdItem) throw new InvalidOperationException("Стенд не вернул созданную запись.");
            var internalId = NodeString(createdItem, "id");
            if (internalId.Length == 0) throw new InvalidOperationException("Стенд не вернул внутренний ID.");
            import["internal_id"] = internalId;
            import["created_now"] = !NodeBoolean(initialResponse, "duplicate") && !NodeBoolean(initialResponse, "recovered_after_unknown");
            import["recovered_after_unknown"] = NodeBoolean(initialResponse, "recovered_after_unknown");

            var readBack = await ReadBackRequiredAsync(http, staging, plan, internalId);
            import["read_back"] = readBack;

            var duplicateResponse = await PostImportWithReadBackRecoveryAsync(http, staging, plan);
            if (!NodeBoolean(duplicateResponse, "duplicate"))
                throw new InvalidOperationException("Повторный импорт не распознан как дубль.");
            if (NodeString(duplicateResponse["item"]?.AsObject(), "id") != internalId)
                throw new InvalidOperationException("Повторный импорт вернул другой внутренний ID.");
            import["duplicate_check"] = new JsonObject
            {
                ["duplicate_recognized"] = true,
                ["same_internal_id"] = true,
                ["version_unchanged"] = NodeInt(duplicateResponse, "version") == NodeInt(readBack, "version")
            };
            var afterDuplicate = await ReadBackRequiredAsync(http, staging, plan, internalId);
            import["after_duplicate"] = new JsonObject
            {
                ["matching_external_id_count"] = NodeInt(afterDuplicate, "matching_external_id_count"),
                ["fields_match"] = NodeBoolean(afterDuplicate, "fields_match")
            };
            if (NodeInt(afterDuplicate, "matching_external_id_count") != 1)
                throw new InvalidOperationException("После повторного импорта количество связанных записей не равно одной.");

            import["ui_read_back"] = await VerifyMyclioUiAsync(cdpPort, staging, plan, internalId, selfTest, outputDirectory, stamp);
            browser = await DescribeBrowserAsync(cdpPort, staging, selfTest);
            if (!NodeBoolean(browser, "same_browser_instance") || !NodeBoolean(browser, "myclio_tab_open") || !NodeBoolean(browser, "dikidi_tab_open"))
                throw new InvalidOperationException("После синхронизации не найдены обе вкладки одного Chrome.");
            import["status"] = "PASS";
        }
        catch (Exception ex)
        {
            failure = ex.GetType().Name;
            failureMessage = ex.Message;
            import["status"] = "FAIL";
            Console.WriteLine("ОСТАНОВЛЕНО: " + ex.Message);
        }

        if (staging is not null) import["staging_stats"] = staging.GetStatsSnapshot();
        var localReport = BuildLocalReport(scans, import, browser, failure, failureMessage, selfTest, startedAt);
        var publicReport = BuildPublicReport(scans, import, browser, failure, selfTest, startedAt);
        var localPath = Path.Combine(outputDirectory, $"dikidi-existing-records-{stamp}.json");
        var publicPath = Path.Combine(outputDirectory, $"dikidi-scan-summary-{stamp}.json");
        var txtPath = Path.Combine(outputDirectory, $"dikidi-scan-summary-{stamp}.txt");
        await File.WriteAllTextAsync(localPath, localReport.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        await File.WriteAllTextAsync(publicPath, publicReport.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        await File.WriteAllTextAsync(txtPath, BuildSummary(import, failure), Program.Utf8NoBom);

        Console.WriteLine();
        Console.WriteLine(failure is null ? "ДВУХВКЛАДОЧНЫЙ ТЕСТ ЗАВЕРШЁН УСПЕШНО." : "ТЕСТ ОСТАНОВЛЕН С ОШИБКОЙ.");
        Console.WriteLine("DIKIDI: только чтение. Рабочая MYCLIO: не использовалась.");
        Console.WriteLine("Ручная пересылка JSON между вкладками не выполняется: данные передаёт локальный мост.");
        Console.WriteLine("Полный локальный отчёт: " + localPath);
        Console.WriteLine("Обезличенная сводка: " + publicPath);

        if (!selfTest && cdpReady)
        {
            Console.WriteLine();
            Console.WriteLine("Обе вкладки остаются открыты для вашей визуальной проверки.");
            Console.WriteLine("Не закрывайте это окно программы, пока просматриваете MYCLIO: оно обслуживает локальный стенд.");
            Console.WriteLine("Когда закончите, закройте отдельный Chrome — программа завершится автоматически.");
            await WaitForBrowserCloseAsync(cdpPort);
        }

        if (selfTest)
        {
            Program.CloseDedicatedChrome(chrome);
            Program.TryDeleteProfile(profile);
        }
        else chrome?.Dispose();
        if (staging is not null) await staging.DisposeAsync();
        return failure is null ? 0 : 1;
    }

    private static void PrintHeader()
    {
        Console.WriteLine("==============================================================");
        Console.WriteLine("MYCLIO ← DIKIDI — ДВУХВКЛАДОЧНЫЙ ИЗОЛИРОВАННЫЙ ТЕСТ");
        Console.WriteLine("==============================================================");
        Console.WriteLine("Один Chrome: локальная MYCLIO staging + существующий журнал DIKIDI.");
        Console.WriteLine("Переносится только одна полностью сопоставленная клиентская запись.");
        Console.WriteLine("Боевые MYCLIO, уведомления, деньги и записи DIKIDI не затрагиваются.");
        Console.WriteLine();
    }

    private static async Task<BrowserLaunch> PrepareBrowserAsync(string dataRoot, string profile, string manageUrl, string dikidiUrl, bool selfTest)
    {
        var runtimePath = Path.Combine(dataRoot, "browser-runtime.json");
        if (!selfTest && File.Exists(runtimePath))
        {
            try
            {
                var runtime = JsonNode.Parse(await File.ReadAllTextAsync(runtimePath))?.AsObject();
                var savedPort = NodeInt(runtime, "cdp_port");
                if (savedPort > 0 && await IsCdpAliveAsync(savedPort)) return new BrowserLaunch(savedPort, null);
            }
            catch (Exception ex) when (ex is JsonException or IOException) { }
        }

        var port = Program.GetFreePort();
        var chromePath = Program.FindChrome();
        var process = Program.StartChrome(chromePath, port, profile, new[] { manageUrl }, selfTest);
        await Program.WaitForCdp(port, TimeSpan.FromSeconds(35));
        if (!selfTest)
            await File.WriteAllTextAsync(runtimePath, new JsonObject { ["cdp_port"] = port, ["profile"] = "dedicated_persistent" }.ToJsonString(), Program.Utf8NoBom);
        return new BrowserLaunch(port, process);
    }

    private static async Task<bool> IsCdpAliveAsync(int port)
    {
        try
        {
            using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(2) };
            using var response = await http.GetAsync($"http://127.0.0.1:{port}/json/version");
            return response.IsSuccessStatusCode;
        }
        catch { return false; }
    }

    private static async Task EnsureTabsAsync(int port, string manageUrl, string dikidiUrl, bool selfTest)
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url));
        if (myclio is null) await CreatePageAsync(port, manageUrl);
        else if (!SameDocument(myclio.Url, manageUrl))
        {
            await using var cdp = new CdpClient(new Uri(myclio.Socket));
            await cdp.ConnectAsync();
            await cdp.NavigateAsync(manageUrl);
        }

        pages = await GetBrowserPagesAsync(port);
        var dikidi = pages.FirstOrDefault(x => Program.IsDikidiJournalPage(x.Url, selfTest));
        if (dikidi is null)
        {
            var existingDikidi = pages.FirstOrDefault(x => Program.IsDikidiHost(x.Url));
            if (existingDikidi is not null)
            {
                await using var cdp = new CdpClient(new Uri(existingDikidi.Socket));
                await cdp.ConnectAsync();
                await cdp.NavigateAsync(dikidiUrl);
            }
            else await CreatePageAsync(port, dikidiUrl);
        }
        await Task.Delay(700);
        pages = await GetBrowserPagesAsync(port);
        dikidi = pages.FirstOrDefault(x => Program.IsDikidiJournalPage(x.Url, selfTest));
        if (dikidi is not null) await ActivatePageAsync(port, dikidi.Id);
    }

    private static async Task<IReadOnlyList<BrowserPage>> GetBrowserPagesAsync(int port)
    {
        using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(5) };
        var json = await http.GetStringAsync($"http://127.0.0.1:{port}/json/list");
        using var document = JsonDocument.Parse(json);
        return document.RootElement.EnumerateArray()
            .Where(x => x.GetProperty("type").GetString() == "page")
            .Select(x => new BrowserPage(
                x.GetProperty("id").GetString() ?? "",
                x.GetProperty("url").GetString() ?? "",
                x.GetProperty("webSocketDebuggerUrl").GetString() ?? ""))
            .Where(x => x.Id.Length > 0 && x.Socket.Length > 0)
            .ToArray();
    }

    private static async Task CreatePageAsync(int port, string url)
    {
        using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(8) };
        using var response = await http.PutAsync($"http://127.0.0.1:{port}/json/new?" + Uri.EscapeDataString(url), null);
        if (!response.IsSuccessStatusCode) throw new InvalidOperationException("Chrome не смог создать требуемую вкладку.");
    }

    private static async Task ActivatePageAsync(int port, string id)
    {
        using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(5) };
        using var response = await http.GetAsync($"http://127.0.0.1:{port}/json/activate/{id}");
        if (!response.IsSuccessStatusCode) throw new InvalidOperationException("Не удалось показать вкладку MYCLIO.");
    }

    private static bool IsMyclioPage(string url) =>
        Program.IsLoopbackUrl(url) && Uri.TryCreate(url, UriKind.Absolute, out var uri) &&
        uri.AbsolutePath.Equals("/app/manage.html", StringComparison.OrdinalIgnoreCase);

    private static bool SameDocument(string left, string right)
    {
        if (!Uri.TryCreate(left, UriKind.Absolute, out var a) || !Uri.TryCreate(right, UriKind.Absolute, out var b)) return false;
        return a.Scheme == b.Scheme && a.Host == b.Host && a.Port == b.Port && a.AbsolutePath == b.AbsolutePath;
    }

    private static async Task WaitForMyclioReadyAsync(int port, StagingServer staging)
    {
        var diagnostic = "вкладка не найдена";
        for (var attempt = 0; attempt < 80; attempt++)
        {
            var pages = await GetBrowserPagesAsync(port);
            var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url) && SameDocument(x.Url, staging.ManageUrl));
            if (myclio is not null)
            {
                await using var cdp = new CdpClient(new Uri(myclio.Socket));
                await cdp.ConnectAsync();
                var state = await cdp.EvaluateAsync("(() => ({ready:!!document.querySelector('#mngNew'), text:(document.querySelector('#klioManage')||{}).innerText||document.body.innerText||'', errors:window.__myclioStagingErrors||[]}))()");
                diagnostic = Program.GetString(state, "text");
                if (diagnostic.Length > 700) diagnostic = diagnostic[..700];
                var errors = state.GetProperty("errors").GetArrayLength();
                if (errors > 0) diagnostic += " · errors=" + state.GetProperty("errors").ToString();
                if (Program.GetBoolean(state, "ready")) return;
            }
            await Task.Delay(250);
        }
        throw new TimeoutException("Локальный интерфейс MYCLIO не загрузился. " + diagnostic);
    }

    private static async Task<JsonObject> DescribeBrowserAsync(int port, StagingServer staging, bool selfTest)
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url) && SameDocument(x.Url, staging.ManageUrl));
        var dikidi = pages.FirstOrDefault(x => Program.IsDikidiJournalPage(x.Url, selfTest));
        return new JsonObject
        {
            ["same_browser_instance"] = myclio is not null && dikidi is not null,
            ["myclio_tab_open"] = myclio is not null,
            ["dikidi_tab_open"] = dikidi is not null,
            ["page_count"] = pages.Count,
            ["tabs"] = new JsonArray(pages.Select(x => (JsonNode)new JsonObject
            {
                ["kind"] = x == myclio ? "myclio_staging" : x == dikidi ? "dikidi_journal" : "other",
                ["url_without_query_or_fragment"] = SafeUrl(x.Url)
            }).ToArray())
        };
    }

    private static string SafeUrl(string url)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri)) return "";
        var path = string.Join("/", uri.AbsolutePath.Split('/').Select(x => int.TryParse(x, out _) ? ":id" : x));
        return $"{uri.Scheme}://{uri.Host}{(uri.IsDefaultPort ? "" : ":" + uri.Port)}{path}";
    }

    private static async Task WaitForBrowserCloseAsync(int port)
    {
        while (await IsCdpAliveAsync(port)) await Task.Delay(1000);
    }

    private static async Task<JsonElement> GetContentAsync(HttpClient http, StagingServer staging)
    {
        using var document = JsonDocument.Parse(await http.GetStringAsync(staging.BaseUrl + "api/content.json"));
        return document.RootElement.Clone();
    }

    private static List<ImportPlan> BuildPlans(List<ScanResult> scans, JsonElement content, JsonObject meta, out JsonArray skipped)
    {
        var plans = new List<ImportPlan>();
        var skippedRows = new List<JsonObject>();
        foreach (var scan in scans)
        foreach (var record in Program.GetRecords(scan.Local))
        {
            var sourceId = Program.GetString(record, "source_id");
            var reasons = new List<string>();
            if (Program.GetString(record, "record_type") != "booking") reasons.Add("not_client_booking");
            if (Program.GetString(record, "status") != "planned") reasons.Add("status_not_planned");
            if (Program.GetBoolean(record, "review_required")) reasons.Add("source_review_required");
            if (sourceId.Length == 0) reasons.Add("missing_source_id");

            var serviceMap = reasons.Count == 0 ? MapService(Program.GetString(record, "service"), content) : null;
            if (reasons.Count == 0 && serviceMap is null) reasons.Add("service_mapping_missing");
            var staff = Program.GetString(record, "staff");
            if (reasons.Count == 0 && serviceMap is not null && !AssignmentAllowed(meta, staff, serviceMap.Dir, serviceMap.Service))
                reasons.Add("staff_mapping_or_assignment_missing");

            if (reasons.Count > 0)
            {
                skippedRows.Add(new JsonObject
                {
                    ["source_id"] = sourceId,
                    ["record_key"] = Program.ShortHash(sourceId.Length > 0 ? sourceId : Program.GetString(record, "client")),
                    ["reasons"] = new JsonArray(reasons.Distinct().Select(x => (JsonNode?)JsonValue.Create(x)).ToArray())
                });
                continue;
            }

            var payload = new JsonObject
            {
                ["action"] = "save",
                ["id"] = "",
                ["source_id"] = sourceId,
                ["import_key"] = "dikidi:" + sourceId,
                ["date"] = Program.GetString(record, "date"),
                ["start"] = Program.GetString(record, "start"),
                ["end"] = Program.GetString(record, "end"),
                ["client"] = Program.GetString(record, "client"),
                ["phone"] = Program.GetString(record, "phone"),
                ["dir"] = serviceMap!.Dir,
                ["service"] = serviceMap.Service,
                ["services"] = new JsonArray(serviceMap.Service),
                ["spec"] = staff,
                ["comment"] = $"DIKIDI ID: {sourceId} · изолированный тестовый перенос",
                ["done"] = 0,
                ["amount"] = null,
                ["pay"] = null,
                ["reward"] = null,
                ["state"] = "",
                ["src"] = "dikidi"
            };
            plans.Add(new ImportPlan(record, payload, serviceMap.Kind));
        }
        skipped = new JsonArray(skippedRows.Select(x => (JsonNode?)x).ToArray());
        return plans.OrderBy(x => x.MappingKind == "exact_catalog" ? 0 : 1)
            .ThenBy(x => NodeString(x.Payload, "date"), StringComparer.Ordinal)
            .ThenBy(x => NodeString(x.Payload, "start"), StringComparer.Ordinal)
            .ThenBy(x => x.SourceId, StringComparer.Ordinal).ToList();
    }

    private static ServiceMap? MapService(string sourceService, JsonElement content)
    {
        var value = sourceService.Trim();
        foreach (var category in content.GetProperty("prices").EnumerateArray())
        foreach (var row in category.GetProperty("rows").EnumerateArray())
        {
            var name = row[0].GetString()?.Trim() ?? "";
            if (name == value) return new ServiceMap(category.GetProperty("cat").GetString() ?? "", name, "exact_catalog");
        }
        return ServiceAliases.TryGetValue(value, out var map) ? map : null;
    }

    private static bool AssignmentAllowed(JsonObject meta, string staff, string dir, string service)
    {
        var profiles = meta["master_profiles"] as JsonArray ?? meta["master_profiles_view"] as JsonArray;
        var profile = profiles?.OfType<JsonObject>().FirstOrDefault(x => NodeString(x, "name") == staff && NodeBoolean(x, "active"));
        if (profile is null) return false;
        if (!NodeBoolean(profile, "configured")) return true;
        return profile["services"]?.AsArray().OfType<JsonObject>().Any(x => NodeString(x, "dir") == dir && NodeString(x, "name") == service) == true;
    }

    private static JsonObject PlanReport(ImportPlan plan) => new()
    {
        ["source_id"] = plan.SourceId,
        ["mapping_kind"] = plan.MappingKind,
        ["source_service"] = Program.GetString(plan.Source, "service"),
        ["source_staff"] = Program.GetString(plan.Source, "staff"),
        ["source_date"] = Program.GetString(plan.Source, "date"),
        ["source_start"] = Program.GetString(plan.Source, "start"),
        ["source_end"] = Program.GetString(plan.Source, "end"),
        ["source_duration_minutes"] = Program.GetString(plan.Source, "duration_minutes"),
        ["payload"] = Clone(plan.Payload)
    };

    private static void PrintPlan(ImportPlan plan)
    {
        Console.WriteLine("ВЫБРАНА ОДНА ЗАПИСЬ ДЛЯ ТЕСТОВОГО ПЕРЕНОСА:");
        Console.WriteLine($"DIKIDI ID: {plan.SourceId}");
        Console.WriteLine($"{NodeString(plan.Payload, "date")} {NodeString(plan.Payload, "start")}–{NodeString(plan.Payload, "end")}");
        Console.WriteLine($"Клиент: {NodeString(plan.Payload, "client")}");
        Console.WriteLine($"Услуга DIKIDI: {Program.GetString(plan.Source, "service")}");
        Console.WriteLine($"Услуга MYCLIO staging: {NodeString(plan.Payload, "service")} ({plan.MappingKind})");
        Console.WriteLine($"Специалист: {NodeString(plan.Payload, "spec")}");
        Console.WriteLine("Телефон: " + (NodeString(plan.Payload, "phone") is { Length: > 0 } phone ? phone : "не отображён, оставляем пустым"));
        Console.WriteLine("Деньги, оплата и вознаграждение: не переносятся.");
        Console.WriteLine();
    }

    private static async Task<JsonObject> PostImportWithReadBackRecoveryAsync(HttpClient http, StagingServer staging, ImportPlan plan)
    {
        try
        {
            return await PostImportAsync(http, staging, plan);
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or IOException)
        {
            await Task.Delay(400);
            JsonObject? state = null;
            try { state = await GetStateAsync(http, staging); }
            catch (Exception readError) when (readError is HttpRequestException or TaskCanceledException or IOException) { }
            var found = state is null ? null : FindImported(state, plan.SourceId, out _);
            if (found is not null && MatchesExpected(found, plan))
            {
                return new JsonObject
                {
                    ["ok"] = true,
                    ["duplicate"] = false,
                    ["recovered_after_unknown"] = true,
                    ["retry_sent"] = false,
                    ["version"] = NodeInt(state, "version"),
                    ["item"] = Clone(found)
                };
            }
            throw new InvalidOperationException(
                "Результат сохранения неизвестен, а обратное чтение не подтвердило запись. Повторная отправка НЕ выполнялась; остановка для проверки.", ex);
        }
    }

    private static async Task<JsonObject> PostImportAsync(HttpClient http, StagingServer staging, ImportPlan plan)
    {
        using var request = new HttpRequestMessage(HttpMethod.Post, staging.BaseUrl + "api/manage.php");
        request.Headers.Add("X-Token", staging.Token);
        request.Content = new StringContent(plan.Payload.ToJsonString(), Program.Utf8NoBom, "application/json");
        using var response = await http.SendAsync(request);
        var raw = await response.Content.ReadAsStringAsync();
        JsonObject? result = null;
        try { result = JsonNode.Parse(raw)?.AsObject(); }
        catch (JsonException) { }
        if (!response.IsSuccessStatusCode)
            throw new InvalidOperationException("Тестовый MYCLIO API отклонил запись: " + (result is null ? $"HTTP {(int)response.StatusCode}" : NodeString(result, "err")));
        if (result is null)
            throw new HttpRequestException("Тестовый MYCLIO API вернул нечитаемый ответ; результат сохранения неизвестен.");
        if (!NodeBoolean(result, "ok"))
            throw new InvalidOperationException("Тестовый MYCLIO API отклонил запись: " + NodeString(result, "err"));
        return result;
    }

    private static async Task<JsonObject> GetStateAsync(HttpClient http, StagingServer staging)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, staging.BaseUrl + "api/manage.php?action=state&since=0");
        request.Headers.Add("X-Token", staging.Token);
        using var response = await http.SendAsync(request);
        var raw = await response.Content.ReadAsStringAsync();
        var state = JsonNode.Parse(raw)?.AsObject() ?? throw new InvalidOperationException("Тестовый MYCLIO API вернул пустой state.");
        if (!response.IsSuccessStatusCode || !NodeBoolean(state, "ok"))
            throw new InvalidOperationException("Не удалось прочитать тестовый MYCLIO: " + NodeString(state, "err"));
        return state;
    }

    private static async Task<JsonObject> ReadBackRequiredAsync(HttpClient http, StagingServer staging, ImportPlan plan, string internalId)
    {
        var state = await GetStateAsync(http, staging);
        var item = FindImported(state, plan.SourceId, out var count);
        if (count != 1 || item is null) throw new InvalidOperationException("Обратное чтение нашло не одну, а " + count + " записей с этим DIKIDI ID.");
        if (NodeString(item, "id") != internalId) throw new InvalidOperationException("Обратное чтение вернуло другой внутренний ID.");
        if (!MatchesExpected(item, plan)) throw new InvalidOperationException("Обратное чтение MYCLIO не совпало с исходной записью.");
        return new JsonObject
        {
            ["matching_external_id_count"] = count,
            ["fields_match"] = true,
            ["internal_id"] = internalId,
            ["version"] = NodeInt(state, "version"),
            ["item"] = Clone(item)
        };
    }

    private static JsonObject? FindImported(JsonObject state, string sourceId, out int count)
    {
        JsonObject? found = null;
        count = 0;
        foreach (var item in state["items"]?.AsArray().OfType<JsonObject>() ?? Enumerable.Empty<JsonObject>())
        {
            if (NodeString(item, "external_id") != sourceId || NodeBoolean(item, "deleted")) continue;
            count++;
            found = item;
        }
        return found is null ? null : Clone(found)!.AsObject();
    }

    private static bool MatchesExpected(JsonObject actual, ImportPlan plan)
    {
        foreach (var field in new[] { "date", "start", "end", "client", "phone", "dir", "service", "spec", "comment", "state" })
            if (NodeString(actual, field) != NodeString(plan.Payload, field)) return false;
        return NodeString(actual, "external_id") == plan.SourceId &&
               NodeString(actual, "import_key") == NodeString(plan.Payload, "import_key") &&
               NodeString(actual, "src") == "dikidi" && NodeInt(actual, "done") == 0 &&
               actual["amount"] is null && actual["pay"] is null && actual["reward"] is null;
    }

    private static async Task<JsonObject> VerifyMyclioUiAsync(int port, StagingServer staging, ImportPlan plan, string internalId,
        bool selfTest, string outputDirectory, string stamp)
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url) && SameDocument(x.Url, staging.ManageUrl))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO staging исчезла перед обратной проверкой.");
        await using var cdp = new CdpClient(new Uri(myclio.Socket));
        await cdp.ConnectAsync();
        if (selfTest) await cdp.SetViewportAsync(1440, 1000);
        await cdp.NavigateAsync(staging.ManageUrl + "?open=" + Uri.EscapeDataString(internalId));
        await Task.Delay(900);

        JsonElement ui = default;
        var found = false;
        for (var attempt = 0; attempt < 60; attempt++)
        {
            ui = await cdp.EvaluateAsync(UiReadBackScript(internalId));
            if (Program.GetBoolean(ui, "card_found") && Program.GetString(ui, "card_id") == internalId)
            {
                found = true;
                break;
            }
            await Task.Delay(250);
        }
        if (!found) throw new InvalidOperationException("Карточка импортированной записи не открылась в интерфейсе MYCLIO.");
        if (!UiFieldsMatch(ui, plan)) throw new InvalidOperationException("Поля карточки MYCLIO не совпали с записью DIKIDI.");
        var errors = ui.GetProperty("errors");
        if (errors.GetArrayLength() > 0)
            throw new InvalidOperationException("В интерфейсе MYCLIO обнаружены ошибки: " + string.Join("; ", errors.EnumerateArray().Select(x => x.ToString())));

        string? screenshotName = null;
        if (selfTest)
        {
            var bytes = await cdp.CaptureScreenshotAsync();
            screenshotName = $"myclio-ui-readback-{stamp}.png";
            await File.WriteAllBytesAsync(Path.Combine(outputDirectory, screenshotName), bytes);
        }
        await ActivatePageAsync(port, myclio.Id);
        return new JsonObject
        {
            ["card_found"] = true,
            ["fields_match"] = true,
            ["internal_id"] = internalId,
            ["source_banner"] = Program.GetString(ui, "source_banner"),
            ["console_and_resource_errors"] = errors.GetArrayLength(),
            ["screenshot"] = screenshotName
        };
    }

    private static string UiReadBackScript(string internalId) => $$"""
(() => {
  const wanted = {{JsonSerializer.Serialize(internalId)}};
  const card = document.querySelector('#mngCardModal');
  const value = id => { const el = document.getElementById(id); return el ? String(el.value || '') : ''; };
  const service = document.querySelector('#mcSvcList select');
  return {
    ready: !!document.querySelector('#mngNew'),
    card_found: !!card,
    card_id: card ? String(card.dataset.bid || '') : '',
    date: value('mcDate'),
    start: value('mcStart'),
    duration: Number(value('mcDur') || 0),
    client: value('mcClient'),
    phone: value('mcPhone'),
    dir: value('mcDir'),
    spec: value('mcSpec'),
    service: service ? String(service.value || '') : '',
    comment: value('mcComm'),
    header: card ? String(card.querySelector('.dt')?.innerText || '') : '',
    source_banner: card ? String(card.querySelector('.dk-src')?.innerText || '') : '',
    errors: Array.isArray(window.__myclioStagingErrors) ? window.__myclioStagingErrors : [{type:'instrumentation',message:'missing'}]
  };
})()
""";

    private static bool UiFieldsMatch(JsonElement ui, ImportPlan plan)
    {
        foreach (var field in new[] { "date", "start", "client", "phone", "dir", "spec", "service", "comment" })
            if (Program.GetString(ui, field) != NodeString(plan.Payload, field)) return false;
        var start = ToMinutes(NodeString(plan.Payload, "start"));
        var end = ToMinutes(NodeString(plan.Payload, "end"));
        return Program.GetInt(ui, "duration") == end - start &&
               Program.GetString(ui, "header").Contains(NodeString(plan.Payload, "start") + "–" + NodeString(plan.Payload, "end"), StringComparison.Ordinal) &&
               Program.GetString(ui, "source_banner").Contains("изолированный локальный тест", StringComparison.OrdinalIgnoreCase);
    }

    private static int ToMinutes(string value) =>
        TimeSpan.TryParseExact(value, @"hh\:mm", null, out var time) ? (int)time.TotalMinutes : -1;

    private static JsonObject BuildLocalReport(List<ScanResult> scans, JsonObject import, JsonObject browser,
        string? failure, string? failureMessage, bool selfTest, DateTime startedAt)
    {
        return new JsonObject
        {
            ["experiment"] = "MYCLIO-DIKIDI-Two-Tab-Staging",
            ["version"] = Version,
            ["created_at_utc"] = startedAt.ToString("O"),
            ["completed_at_utc"] = DateTime.UtcNow.ToString("O"),
            ["mode"] = "TWO_TAB_STAGING_IMPORT",
            ["writes_to_dikidi"] = false,
            ["writes_to_myclio_production"] = false,
            ["writes_to_myclio_staging"] = import["initial_result"] is not null,
            ["privacy"] = "LOCAL_FULL_REPORT_NO_CREDENTIALS_COOKIES_OR_TOKENS",
            ["self_test"] = selfTest,
            ["result"] = failure is null && NodeString(import, "status") == "PASS" ? "PASS" : "FAIL",
            ["error_type"] = failure,
            ["error_message"] = failureMessage,
            ["browser"] = Clone(browser),
            ["staging_import"] = Clone(import),
            ["pages"] = new JsonArray(scans.Select(x => (JsonNode?)JsonNode.Parse(x.Local.GetRawText())).ToArray())
        };
    }

    private static JsonObject BuildPublicReport(List<ScanResult> scans, JsonObject import, JsonObject browser,
        string? failure, bool selfTest, DateTime startedAt)
    {
        var plan = import["plan"] as JsonObject;
        var duplicate = import["duplicate_check"] as JsonObject;
        var after = import["after_duplicate"] as JsonObject;
        var readBack = import["read_back"] as JsonObject;
        var ui = import["ui_read_back"] as JsonObject;
        var publicImport = new JsonObject
        {
            ["status"] = NodeString(import, "status"),
            ["record_key"] = plan is null ? "" : Program.ShortHash(NodeString(plan, "source_id")),
            ["internal_id"] = NodeString(import, "internal_id"),
            ["mapping_kind"] = plan is null ? "" : NodeString(plan, "mapping_kind"),
            ["created_now"] = NodeBoolean(import, "created_now"),
            ["recovered_after_unknown"] = NodeBoolean(import, "recovered_after_unknown"),
            ["read_back_fields_match"] = readBack is not null && NodeBoolean(readBack, "fields_match"),
            ["duplicate_recognized"] = duplicate is not null && NodeBoolean(duplicate, "duplicate_recognized"),
            ["same_internal_id"] = duplicate is not null && NodeBoolean(duplicate, "same_internal_id"),
            ["matching_external_id_count"] = after is null ? 0 : NodeInt(after, "matching_external_id_count"),
            ["ui_card_found"] = ui is not null && NodeBoolean(ui, "card_found"),
            ["ui_fields_match"] = ui is not null && NodeBoolean(ui, "fields_match"),
            ["ui_error_count"] = ui is null ? 0 : NodeInt(ui, "console_and_resource_errors"),
            ["staging_stats"] = Clone(import["staging_stats"])
        };
        return new JsonObject
        {
            ["experiment"] = "MYCLIO-DIKIDI-Two-Tab-Staging",
            ["version"] = Version,
            ["created_at_utc"] = startedAt.ToString("O"),
            ["completed_at_utc"] = DateTime.UtcNow.ToString("O"),
            ["mode"] = "TWO_TAB_STAGING_IMPORT",
            ["writes_to_dikidi"] = false,
            ["writes_to_myclio_production"] = false,
            ["writes_to_myclio_staging"] = import["initial_result"] is not null,
            ["privacy"] = "SANITIZED_SUMMARY_NO_CLIENT_VALUES",
            ["self_test"] = selfTest,
            ["result"] = failure is null && NodeString(import, "status") == "PASS" ? "PASS" : "FAIL",
            ["error_type"] = failure,
            ["browser"] = Clone(browser),
            ["staging_import"] = publicImport,
            ["pages"] = new JsonArray(scans.Select(x => (JsonNode?)JsonNode.Parse(x.Public.GetRawText())).ToArray())
        };
    }

    private static string BuildSummary(JsonObject import, string? failure)
    {
        var lines = new List<string>
        {
            "MYCLIO ← DIKIDI — двухвкладочный изолированный тест, версия " + Version,
            "Результат: " + (failure is null && NodeString(import, "status") == "PASS" ? "PASS" : "FAIL"),
            "DIKIDI: только чтение существующих записей.",
            "Рабочая MYCLIO: не использовалась.",
            "MYCLIO staging: одна сопоставленная запись, read-back и повтор без дубля.",
            "FCM, почта, Google Calendar и внешние уведомления: отключены."
        };
        if (import["plan"] is JsonObject plan && plan["payload"] is JsonObject payload)
        {
            lines.Add("DIKIDI ID: " + NodeString(plan, "source_id"));
            lines.Add("Внутренний ID: " + NodeString(import, "internal_id"));
            lines.Add($"Данные: {NodeString(payload, "date")} {NodeString(payload, "start")}–{NodeString(payload, "end")} · {NodeString(payload, "client")} · {NodeString(payload, "service")} · {NodeString(payload, "spec")}");
        }
        if (failure is not null) lines.Add("Тип ошибки: " + failure);
        return string.Join(Environment.NewLine, lines);
    }

    private static string NodeString(JsonObject? item, string name)
    {
        if (item?[name] is not JsonValue value) return "";
        if (value.TryGetValue<string>(out var text)) return text ?? "";
        if (value.TryGetValue<int>(out var number)) return number.ToString();
        if (value.TryGetValue<long>(out var longNumber)) return longNumber.ToString();
        if (value.TryGetValue<bool>(out var boolean)) return boolean ? "true" : "false";
        return "";
    }

    private static int NodeInt(JsonObject? item, string name) =>
        int.TryParse(NodeString(item, name), out var number) ? number : 0;

    private static bool NodeBoolean(JsonObject? item, string name)
    {
        if (item?[name] is not JsonValue value) return false;
        if (value.TryGetValue<bool>(out var boolean)) return boolean;
        return NodeString(item, name) is "1" or "true";
    }

    private static JsonNode? Clone(JsonNode? node) => node is null ? null : JsonNode.Parse(node.ToJsonString());
}
