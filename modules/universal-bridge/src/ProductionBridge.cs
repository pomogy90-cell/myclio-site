using System.Diagnostics;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MyclioSafeInbound;

/// <summary>
/// Контролируемый перенос одной записи за 22.12.2026 в настоящую MYCLIO.
/// DIKIDI остаётся read-only. Self-test использует тот же UI, но локальный staging.
/// </summary>
internal static partial class ProductionBridge
{
    private const string Version = "6.2";
    private const string TargetDate = "2026-12-22";
    private const string TargetDateRu = "22.12.2026";
    private const string ConfirmPhrase = "ПЕРЕНЕСТИ 22";
    private const string ProductionManageUrl = "https://myclio.ru/admin/index.php?p=salon";
    private const string ProductionContentUrl = "https://myclio.ru/api/content.json";

    private static readonly Dictionary<string, ServiceMap> ServiceAliases = new(StringComparer.Ordinal)
    {
        ["Массаж релакс 20"] = new("Массаж и СПА", "Релакс 20", "explicit_alias"),
        ["Массаж релакс 30"] = new("Массаж и СПА", "Релакс 30", "explicit_alias"),
        ["Массаж спины фитнес женский"] = new("Массаж и СПА", "Спины женский", "explicit_alias")
    };

    private static string _dataRoot = "";
    private static string _ledgerPath = "";

    internal static async Task<int> RunAsync()
    {
        Console.OutputEncoding = Encoding.UTF8;
        Console.InputEncoding = Encoding.UTF8;
        var selfTest = Environment.GetEnvironmentVariable("MYCLIO_POC_ALLOW_LOOPBACK") == "1";
        _dataRoot = Environment.GetEnvironmentVariable("MYCLIO_DATA_DIR") ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MYCLIO", "DIKIDI-Bridge-Production-22");
        _ledgerPath = Path.Combine(_dataRoot, "production-import-ledger.json");
        var outputDirectory = Environment.GetEnvironmentVariable("MYCLIO_POC_OUTPUT_DIR") ?? Path.Combine(_dataRoot, "Результаты");
        var profile = selfTest
            ? Path.Combine(Path.GetTempPath(), "MYCLIO-PRODUCTION-22-TEST-" + Guid.NewGuid().ToString("N"))
            : Path.Combine(_dataRoot, "ChromeProfile");
        Directory.CreateDirectory(_dataRoot);
        Directory.CreateDirectory(outputDirectory);
        Directory.CreateDirectory(profile);

        var startedAt = DateTime.UtcNow;
        var stamp = startedAt.ToString("yyyyMMdd-HHmmss");
        var scans = new List<ScanResult>();
        var import = new JsonObject
        {
            ["status"] = "NOT_ATTEMPTED",
            ["write_attempted"] = false,
            ["write_confirmed"] = false,
            ["target_date"] = TargetDate
        };
        var browser = new JsonObject();
        StagingServer? staging = null;
        Process? chrome = null;
        var cdpPort = 0;
        var cdpReady = false;
        string? failure = null;
        string? failureMessage = null;
        var canceled = false;

        PrintHeader(selfTest);
        try
        {
            string manageUrl;
            string contentUrl;
            if (selfTest)
            {
                staging = new StagingServer(_dataRoot, true);
                await staging.StartAsync();
                manageUrl = staging.ManageUrl;
                contentUrl = staging.BaseUrl + "api/content.json";
            }
            else
            {
                manageUrl = ProductionManageUrl;
                contentUrl = ProductionContentUrl;
            }

            var dikidiUrl = selfTest
                ? Environment.GetEnvironmentVariable("MYCLIO_POC_START_URL") ?? throw new InvalidOperationException("Не задан тестовый журнал.")
                : Program.DikidiStartUrl;
            if (selfTest && !Program.IsDikidiJournalPage(dikidiUrl, true))
                throw new InvalidOperationException("Недопустимый адрес тестового журнала.");

            var launch = await PrepareBrowserAsync(_dataRoot, profile, manageUrl, dikidiUrl, selfTest);
            chrome = launch.Process;
            cdpPort = launch.Port;
            await Program.WaitForCdp(launch.Port, TimeSpan.FromSeconds(35));
            cdpReady = true;
            await EnsureTabsAsync(launch.Port, manageUrl, dikidiUrl, selfTest);
            browser = await DescribeBrowserAsync(launch.Port, manageUrl, selfTest);

            Console.WriteLine("ДЕЙСТВИЯ ВЛАДЕЛЬЦА:");
            Console.WriteLine(selfTest
                ? "1. Self-test: локальный MYCLIO и синтетический журнал будут проверены автоматически."
                : "1. На вкладке MYCLIO самостоятельно войдите и откройте «Салон». Это настоящая рабочая админка.");
            Console.WriteLine("2. На вкладке DIKIDI самостоятельно войдите и откройте журнал на 22.12.2026.");
            Console.WriteLine("3. Ничего не создавайте и не изменяйте в DIKIDI.");
            Console.WriteLine("4. Когда обе страницы готовы, вернитесь в это окно и нажмите Enter.");
            Console.WriteLine();
            if (!selfTest) Console.ReadLine();

            await RequireMyclioReadyAsync(launch.Port, manageUrl, selfTest);
            import["myclio_control"] = "VISIBLE_UI_ONLY";
            import["auth_material_read_by_bridge"] = false;
            var initialState = await ReadTargetDayStateViaUiAsync(launch.Port, manageUrl, selfTest);
            scans = await Program.CaptureAllowedPages(launch.Port, selfTest);
            if (scans.Count == 0)
                throw new InvalidOperationException("Вкладка журнала DIKIDI не найдена. Откройте журнал на 22.12.2026 и повторите запуск.");
            PrintScanSummary(scans);

            using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(20) };
            var content = await GetContentAsync(http, contentUrl);
            var uiMeta = await BuildUiMetaAsync(launch.Port, manageUrl, scans, content, selfTest);
            var plans = BuildPlans(scans, content, uiMeta, out var skipped);
            import["records_discovered"] = scans.Sum(x => Program.GetRecords(x.Local).Count);
            import["eligible_count"] = plans.Count;
            import["skipped_records"] = skipped;
            PrintSkippedBookings(scans, skipped);
            if (plans.Count == 0)
                throw new InvalidOperationException("Нет записи на 22.12.2026, которую можно безопасно перенести. Проверьте дату, полноту данных и точный mapping услуги/мастера.");

            var existingBefore = ItemsOnTarget(initialState).Where(x => !NodeBoolean(x, "deleted")).ToList();
            import["target_day_existing_before"] = existingBefore.Count;
            if (existingBefore.Count > 0)
            {
                if (existingBefore.Count == 1 && TryMarkerSource(existingBefore[0]) is { } existingSource)
                {
                    var matching = plans.Where(x => x.SourceId == existingSource).ToList();
                    if (matching.Count == 1)
                    {
                        plans = matching;
                        Console.WriteLine("На 22-е найдена только ранее перенесённая запись. Разрешена проверка повторного запуска без нового сохранения.");
                    }
                    else throw new InvalidOperationException("На 22.12.2026 уже есть запись с другим DIKIDI ID. Новый перенос остановлен.");
                }
                else throw new InvalidOperationException("22.12.2026 в MYCLIO не пустое или содержит несколько записей. Для контролируемого теста нужен пустой день; новый перенос остановлен.");
            }

            import["selectable_count"] = plans.Count;
            PrintPlans(plans);
            var selection = selfTest
                ? int.TryParse(Environment.GetEnvironmentVariable("MYCLIO_TEST_SELECT"), out var configured) ? configured : 1
                : ReadSelection(plans.Count);
            if (selection <= 0)
            {
                canceled = true;
                import["status"] = "CANCELED_BY_USER";
                Console.WriteLine("Отменено пользователем. Сохранение в MYCLIO не выполнялось.");
            }
            else
            {
                var plan = plans[selection - 1];
                import["plan"] = PlanReport(plan);
                import["ui_prefill"] = await PrefillMyclioFormAsync(launch.Port, manageUrl, plan, selfTest);
                PrintPlan(plan, selfTest);
                Console.WriteLine($"Если все поля верны, введите точно: {ConfirmPhrase}");
                Console.WriteLine("Любой другой ввод отменит перенос без сохранения.");
                var confirmation = selfTest
                    ? Environment.GetEnvironmentVariable("MYCLIO_TEST_CONFIRM") ?? ConfirmPhrase
                    : Console.ReadLine();
                if (!string.Equals(confirmation?.Trim(), ConfirmPhrase, StringComparison.Ordinal))
                {
                    canceled = true;
                    import["status"] = "CANCELED_BY_USER";
                    Console.WriteLine("Подтверждение не совпало. Сохранение в MYCLIO не выполнялось.");
                }
                else
                {
                    import["write_confirmed"] = true;
                    import["form_recheck"] = await RecheckPrefillAsync(launch.Port, manageUrl, plan, initialState, selfTest);
                    var initialResponse = await ImportOnceWithRecoveryAsync(launch.Port, manageUrl, plan, initialState, import, allowSave: true, selfTest);
                    import["initial_result"] = initialResponse;
                    if (initialResponse["item"] is not JsonObject createdItem)
                        throw new InvalidOperationException("Интерфейс MYCLIO не позволил подтвердить сохранённую запись.");
                    var internalId = NodeString(createdItem, "id");
                    if (internalId.Length == 0) throw new InvalidOperationException("В карточке MYCLIO не найден внутренний ID.");
                    import["internal_id"] = internalId;
                    import["created_now"] = !NodeBoolean(initialResponse, "duplicate") && !NodeBoolean(initialResponse, "recovered_after_unknown");
                    import["recovered_after_unknown"] = NodeBoolean(initialResponse, "recovered_after_unknown");

                    var readBack = await ReadBackRequiredAsync(launch.Port, manageUrl, plan, internalId, selfTest);
                    import["read_back"] = readBack;
                    WriteLedger(plan, internalId);

                    var duplicateResponse = await ImportOnceWithRecoveryAsync(launch.Port, manageUrl, plan, initialState, import, allowSave: false, selfTest);
                    if (!NodeBoolean(duplicateResponse, "duplicate"))
                        throw new InvalidOperationException("Повторная проверка не распознала существующую запись.");
                    if (NodeString(duplicateResponse["item"]?.AsObject(), "id") != internalId)
                        throw new InvalidOperationException("Повторная проверка вернула другой внутренний ID.");
                    import["duplicate_check"] = new JsonObject
                    {
                        ["duplicate_recognized"] = true,
                        ["same_internal_id"] = true,
                        ["second_save_sent"] = false,
                        ["snapshot_unchanged"] = NodeString(duplicateResponse, "snapshot_hash") == NodeString(readBack, "snapshot_hash")
                    };
                    var afterDuplicate = await ReadBackRequiredAsync(launch.Port, manageUrl, plan, internalId, selfTest);
                    import["after_duplicate"] = new JsonObject
                    {
                        ["matching_source_marker_count"] = NodeInt(afterDuplicate, "matching_source_marker_count"),
                        ["fields_match"] = NodeBoolean(afterDuplicate, "fields_match")
                    };

                    var finalState = await ReadTargetDayStateViaUiAsync(launch.Port, manageUrl, selfTest);
                    var existingAfter = ItemsOnTarget(finalState).Where(x => !NodeBoolean(x, "deleted")).ToList();
                    import["target_day_existing_after"] = existingAfter.Count;
                    var beforeIds = existingBefore.Select(x => NodeString(x, "id")).OrderBy(x => x).ToArray();
                    var afterIds = existingAfter.Select(x => NodeString(x, "id")).OrderBy(x => x).ToArray();
                    var expectedIds = beforeIds.Concat(new[] { internalId }).Distinct().OrderBy(x => x).ToArray();
                    if (!afterIds.SequenceEqual(expectedIds))
                        throw new InvalidOperationException("Состав записей на 22.12.2026 изменился не так, как ожидалось. Требуется ручная проверка; дополнительных сохранений мост не выполнял.");

                    import["ui_read_back"] = await VerifyMyclioUiAsync(launch.Port, manageUrl, plan, internalId, selfTest, outputDirectory, stamp);
                    browser = await DescribeBrowserAsync(launch.Port, manageUrl, selfTest);
                    if (!NodeBoolean(browser, "same_browser_instance") || !NodeBoolean(browser, "myclio_tab_open") || !NodeBoolean(browser, "dikidi_tab_open"))
                        throw new InvalidOperationException("После переноса не найдены обе вкладки одного Chrome.");
                    import["status"] = "PASS";
                }
            }
        }
        catch (Exception ex)
        {
            failure = ex.GetType().Name;
            failureMessage = ex.Message;
            import["status"] = "FAIL";
            Console.WriteLine("ОСТАНОВЛЕНО: " + ex.Message);
        }

        if (staging is not null) import["staging_stats"] = staging.GetStatsSnapshot();
        else import["production_note"] = "Штатные серверные уведомления и контуры MYCLIO не отключались; мост не вызывает их отдельно.";
        var localReport = BuildLocalReport(scans, import, browser, failure, failureMessage, selfTest, startedAt);
        var publicReport = BuildPublicReport(scans, import, browser, failure, selfTest, startedAt);
        var localPath = Path.Combine(outputDirectory, $"dikidi-existing-records-{stamp}.json");
        var publicPath = Path.Combine(outputDirectory, $"dikidi-scan-summary-{stamp}.json");
        var txtPath = Path.Combine(outputDirectory, $"dikidi-scan-summary-{stamp}.txt");
        await File.WriteAllTextAsync(localPath, localReport.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        await File.WriteAllTextAsync(publicPath, publicReport.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        await File.WriteAllTextAsync(txtPath, BuildSummary(import, failure, selfTest), Program.Utf8NoBom);

        Console.WriteLine();
        Console.WriteLine(failure is null
            ? canceled ? "СЦЕНАРИЙ ОТМЕНЁН БЕЗ СОХРАНЕНИЯ." : "КОНТРОЛИРУЕМЫЙ ПЕРЕНОС ЗАВЕРШЁН."
            : "ТЕСТ ОСТАНОВЛЕН С ОШИБКОЙ.");
        Console.WriteLine("DIKIDI: только чтение. " + (selfTest ? "MYCLIO: локальный self-test." : "MYCLIO: настоящая рабочая админка."));
        Console.WriteLine("MYCLIO: только видимый штатный интерфейс; токены, cookies и хранилища сессии мост не извлекает.");
        Console.WriteLine("Ручная пересылка JSON между вкладками не требуется.");
        Console.WriteLine("Полный локальный отчёт: " + localPath);
        Console.WriteLine("Обезличенная сводка: " + publicPath);

        if (!selfTest && cdpReady)
        {
            Console.WriteLine();
            Console.WriteLine("Обе вкладки остаются открыты для визуальной проверки.");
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

    private static void PrintHeader(bool selfTest)
    {
        Console.WriteLine("==============================================================");
        Console.WriteLine("MYCLIO ← DIKIDI — КОНТРОЛИРУЕМЫЙ ПЕРЕНОС 22.12.2026");
        Console.WriteLine("==============================================================");
        Console.WriteLine(selfTest
            ? "Self-test: локальный MYCLIO staging + синтетический журнал DIKIDI."
            : "Один Chrome: НАСТОЯЩАЯ MYCLIO + существующий журнал DIKIDI.");
        Console.WriteLine("Только выбранная вами запись, только после отдельного подтверждения.");
        Console.WriteLine("DIKIDI: без создания, сохранения, переноса и отмены записей.");
        Console.WriteLine();
    }

    private static int ReadSelection(int count)
    {
        while (true)
        {
            Console.Write($"Введите номер записи 1–{count} для одного переноса; 0 — выход без записи: ");
            var raw = Console.ReadLine();
            if (int.TryParse(raw, out var number) && number >= 0 && number <= count) return number;
            Console.WriteLine("Введите число из показанного диапазона.");
        }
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
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest));
        if (myclio is null) await CreatePageAsync(port, manageUrl);
        else if (!SameManageDocument(myclio.Url, manageUrl, selfTest))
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
        myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest));
        if (myclio is not null) await ActivatePageAsync(port, myclio.Id);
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

    private static bool IsMyclioPage(string url, bool selfTest)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri)) return false;
        if (selfTest && Program.IsLoopbackUrl(url))
            return uri.AbsolutePath.Equals("/app/manage.html", StringComparison.OrdinalIgnoreCase);
        if (uri.Scheme != Uri.UriSchemeHttps) return false;
        var host = uri.Host.ToLowerInvariant().TrimEnd('.');
        if (host is not ("myclio.ru" or "www.myclio.ru")) return false;
        return uri.AbsolutePath.Equals("/admin/", StringComparison.OrdinalIgnoreCase) ||
               uri.AbsolutePath.Equals("/admin/index.php", StringComparison.OrdinalIgnoreCase);
    }

    private static bool SameManageDocument(string left, string right, bool selfTest)
    {
        if (!Uri.TryCreate(left, UriKind.Absolute, out var a) || !Uri.TryCreate(right, UriKind.Absolute, out var b)) return false;
        if (a.Scheme != b.Scheme || a.Host != b.Host || a.Port != b.Port || a.AbsolutePath != b.AbsolutePath) return false;
        if (selfTest) return true;
        static string SalonQuery(string query)
        {
            foreach (var part in query.TrimStart('?').Split('&', StringSplitOptions.RemoveEmptyEntries))
            {
                var pair = part.Split('=', 2);
                if (pair.Length == 2 && pair[0] == "p") return pair[1];
            }
            return "";
        }
        return SalonQuery(a.Query) == "salon" && SalonQuery(b.Query) == "salon";
    }

    private static async Task RequireMyclioReadyAsync(int port, string manageUrl, bool selfTest)
    {
        var diagnostic = "вкладка не найдена";
        for (var attempt = 0; attempt < 100; attempt++)
        {
            var pages = await GetBrowserPagesAsync(port);
            var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest));
            if (myclio is not null)
            {
                await using var cdp = new CdpClient(new Uri(myclio.Socket));
                await cdp.ConnectAsync();
                var state = await cdp.EvaluateAsync("(() => ({ready:document.readyState!=='loading'&&!!document.body&&!!document.querySelector('#mngNew'),text:document.body?.innerText||''}))()");
                diagnostic = Program.GetString(state, "text");
                if (diagnostic.Length > 500) diagnostic = diagnostic[..500];
                if (Program.GetBoolean(state, "ready"))
                {
                    await InstallErrorCollectorAsync(cdp);
                    return;
                }
            }
            await Task.Delay(250);
        }
        throw new TimeoutException((selfTest ? "Локальный" : "Боевой") + " интерфейс MYCLIO не загрузился. " + diagnostic);
    }

    private static async Task InstallErrorCollectorAsync(CdpClient cdp)
    {
        const string source = """
        (() => {
          if (!Array.isArray(window.__myclioBridgeErrors)) window.__myclioBridgeErrors=[];
          if (window.__myclioBridgeErrorHook) return true;
          window.__myclioBridgeErrorHook=true;
          window.addEventListener('error',function(e){
            var target=e.target&&e.target.tagName?e.target.tagName+':'+(e.target.src||e.target.href||''):'';
            window.__myclioBridgeErrors.push({type:target?'resource':'script',message:String(e.message||target||'unknown').slice(0,500)});
          },true);
          window.addEventListener('unhandledrejection',function(e){
            window.__myclioBridgeErrors.push({type:'promise',message:String(e.reason&&e.reason.message||e.reason||'unknown').slice(0,500)});
          });
          return true;
        })()
        """;
        await cdp.AddScriptToEvaluateOnNewDocumentAsync(source);
        await cdp.EvaluateAsync(source);
    }

    private static async Task<JsonObject> DescribeBrowserAsync(int port, string manageUrl, bool selfTest)
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest));
        var dikidi = pages.FirstOrDefault(x => Program.IsDikidiJournalPage(x.Url, selfTest));
        return new JsonObject
        {
            ["same_browser_instance"] = myclio is not null && dikidi is not null,
            ["myclio_tab_open"] = myclio is not null,
            ["dikidi_tab_open"] = dikidi is not null,
            ["page_count"] = pages.Count,
            ["tabs"] = new JsonArray(pages.Select(x => (JsonNode)new JsonObject
            {
                ["kind"] = x == myclio ? selfTest ? "myclio_staging_self_test" : "myclio_production" : x == dikidi ? "dikidi_journal" : "other",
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
        var consecutiveFailures = 0;
        while (true)
        {
            if (await IsCdpAliveAsync(port)) consecutiveFailures = 0;
            else
            {
                consecutiveFailures++;
                if (consecutiveFailures >= 10) return;
            }
            await Task.Delay(1000);
        }
    }

    private static async Task<JsonElement> GetContentAsync(HttpClient http, string contentUrl)
    {
        using var document = JsonDocument.Parse(await http.GetStringAsync(contentUrl));
        return document.RootElement.Clone();
    }

    private static Task<JsonObject> ReadTargetDayStateViaUiAsync(int port, string manageUrl, bool selfTest) =>
        ReadDayStateViaUiAsync(port, manageUrl, selfTest, TargetDate);

    private static async Task<JsonObject> ReadDayStateViaUiAsync(int port, string manageUrl, bool selfTest, string targetDate)
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла перед чтением журнала.");
        await using var cdp = new CdpClient(new Uri(myclio.Socket));
        await cdp.ConnectAsync();
        await SelectDayViaUiAsync(cdp, targetDate);

        var day = await cdp.EvaluateAsync($$"""
        (() => {
          const selected=document.querySelector('.mng-dc.on');
          const all=Array.from(document.querySelectorAll('.mng-ev[data-bid]')).map(x=>String(x.dataset.bid||'')).filter(Boolean);
          return {selected_date:selected?String(selected.dataset.d||''):'',ids:Array.from(new Set(all)),duplicate_dom_nodes:all.length!==new Set(all).size};
        })()
        """);
        if (Program.GetString(day, "selected_date") != targetDate)
            throw new InvalidOperationException("В MYCLIO не удалось подтвердить выбранную дату " + targetDate + ".");
        if (Program.GetBoolean(day, "duplicate_dom_nodes"))
            throw new InvalidOperationException("В журнале MYCLIO обнаружены повторные DOM-узлы записей. Чтение остановлено для проверки.");

        var itemList = new List<JsonObject>();
        foreach (var idNode in day.GetProperty("ids").EnumerateArray())
        {
            var id = idNode.GetString() ?? "";
            if (id.Length == 0) continue;
            var opened = await cdp.EvaluateAsync(OpenMyclioCardScript(id));
            if (!Program.GetBoolean(opened, "clicked"))
                throw new InvalidOperationException("Не удалось открыть карточку MYCLIO для обратного чтения.");

            JsonElement card = default;
            var found = false;
            for (var attempt = 0; attempt < 50; attempt++)
            {
                card = await cdp.EvaluateAsync(ReadVisibleMyclioCardScript(id));
                if (Program.GetBoolean(card, "card_found") && Program.GetString(card, "card_id") == id)
                {
                    found = true;
                    break;
                }
                await Task.Delay(100);
            }
            if (!found) throw new InvalidOperationException("Карточка MYCLIO " + id + " не открылась для чтения.");
            var item = JsonNode.Parse(card.GetProperty("item").GetRawText())?.AsObject()
                       ?? throw new InvalidOperationException("Не удалось прочитать поля карточки MYCLIO.");
            if (NodeString(item, "date") != targetDate)
                throw new InvalidOperationException("Карточка из журнала " + targetDate + " содержит другую дату. Чтение остановлено.");
            itemList.Add(item);
            await CloseMyclioCardAsync(cdp);
        }

        itemList = itemList.OrderBy(x => NodeString(x, "id"), StringComparer.Ordinal).ToList();
        var canonical = string.Join("\n", itemList.Select(x => x.ToJsonString()));
        return new JsonObject
        {
            ["ok"] = true,
            ["source"] = "VISIBLE_MYCLIO_UI",
            ["items"] = new JsonArray(itemList.Select(x => (JsonNode?)x).ToArray()),
            ["snapshot_hash"] = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(canonical)))
        };
    }

    private static Task SelectTargetDayViaUiAsync(CdpClient cdp) => SelectDayViaUiAsync(cdp, TargetDate);

    private static async Task SelectDayViaUiAsync(CdpClient cdp, string targetDate)
    {
        var target = DateTime.ParseExact(targetDate, "yyyy-MM-dd", null);
        await cdp.EvaluateAsync($$"""
        (() => {
          document.querySelectorAll('#mngAsk,#mngSheet,#mngPick').forEach(x=>x.remove());
          const close=document.getElementById('mcX');if(close)close.click();else document.querySelector('#mngOvl')?.remove();
          const journal=document.querySelector('.mng-bni[data-v="cal"]');if(journal)journal.click();
          const day=document.querySelector('[data-m="day"]');if(day)day.click();
          const byDir=document.querySelector('[data-g="dir"]');if(byDir)byDir.click();
          const all=document.querySelector('.mng-schip[data-dr=""]');if(all)all.click();
          const cell=Array.from(document.querySelectorAll('.mng-dc')).find(x=>x.dataset.d==={{JsonSerializer.Serialize(targetDate)}});
          if(cell){cell.click();return {picker:false};}
          const pick=document.getElementById('calPick');if(pick){pick.click();return {picker:true};}
          return {picker:false};
        })()
        """);

        var picker = await cdp.EvaluateAsync("(() => ({open:!!document.getElementById('mngPick'),selected:String(document.querySelector('.mng-dc.on')?.dataset.d||'')}))()");
        if (Program.GetBoolean(picker, "open") && Program.GetString(picker, "selected") != targetDate)
        {
            var selected = await cdp.EvaluateAsync("""
            (() => {
              const year=document.getElementById('pkY');if(!year)return {ok:false,error:'Нет выбора года'};
              year.value={{target.Year.ToString()}};year.dispatchEvent(new Event('change',{bubbles:true}));
              const month=document.getElementById('pkM');if(!month)return {ok:false,error:'Нет выбора месяца'};
              month.value={{(target.Month - 1).ToString()}};month.dispatchEvent(new Event('change',{bubbles:true}));
              const cell=Array.from(document.querySelectorAll('#mngPick .mng-md')).find(x=>x.dataset.d==={{JsonSerializer.Serialize(targetDate)}}&&!x.classList.contains('dim'));
              if(!cell)return {ok:false,error:'Дата не найдена в календаре'};
              cell.click();return {ok:true};
            })()
            """);
            if (!Program.GetBoolean(selected, "ok"))
                throw new InvalidOperationException("Не удалось выбрать " + targetDate + " в MYCLIO: " + Program.GetString(selected, "error"));
        }

        for (var attempt = 0; attempt < 40; attempt++)
        {
            var state = await cdp.EvaluateAsync("""
            (() => ({
              date:String(document.querySelector('.mng-dc.on')?.dataset.d||''),
              day_mode:!!document.querySelector('[data-m="day"].on'),
              all_filters:!!document.querySelector('.mng-schip[data-dr=""].on'),
              new_button:!!document.getElementById('mngNew')
            }))()
            """);
            if (Program.GetString(state, "date") == targetDate && Program.GetBoolean(state, "day_mode") &&
                Program.GetBoolean(state, "all_filters") && Program.GetBoolean(state, "new_button")) return;
            await Task.Delay(100);
        }
        throw new InvalidOperationException("MYCLIO не показала день " + targetDate + " без фильтров. Чтение остановлено.");
    }

    private static string OpenMyclioCardScript(string internalId) => $$"""
    (() => {
      const wanted={{JsonSerializer.Serialize(internalId)}};
      const old=document.getElementById('mcX');if(old)old.click();
      const node=Array.from(document.querySelectorAll('.mng-ev[data-bid]')).find(x=>String(x.dataset.bid||'')===wanted);
      if(!node)return {clicked:false};
      node.click();
      return {clicked:true};
    })()
    """;

    private static string ReadVisibleMyclioCardScript(string internalId) => $$"""
    (() => {
      const wanted={{JsonSerializer.Serialize(internalId)}};
      const card=document.querySelector('#mngCardModal');
      if(!card||String(card.dataset.bid||'')!==wanted)return {card_found:false,card_id:card?String(card.dataset.bid||''):''};
      const value=id=>{const el=document.getElementById(id);return el?String(el.value||''):'';};
      const nullable=id=>{const v=value(id);return v===''?null:Number(v);};
      const services=Array.from(document.querySelectorAll('#mcSvcList select')).map(x=>String(x.value||'')).filter(Boolean);
      const header=String(card.querySelector('.dt')?.innerText||'');
      const match=header.match(/(\d{2}:\d{2})–(\d{2}:\d{2})/);
      const statusClass=String(card.querySelector('.mng-st')?.className||'');
      const status=(statusClass.match(/(?:^|\s)stt-([a-z]+)/)||[])[1]||'';
      const noReward=!!document.getElementById('mcNoRew')?.checked;
      return {
        card_found:true,card_id:wanted,
        item:{
          id:wanted,date:value('mcDate'),start:value('mcStart'),end:match?match[2]:'',
          client:value('mcClient'),phone:value('mcPhone'),dir:value('mcDir'),
          service:services[0]||'',services:services,spec:value('mcSpec'),comment:value('mcComm'),
          done:document.getElementById('mcDone')?.checked?1:0,
          amount:nullable('mcAmount'),pay:document.querySelector('input[name="mcPay"]:checked')?.value||null,
          reward:noReward?0:nullable('mcReward'),state:status==='canceled'||status==='noshow'?status:'',deleted:false
        }
      };
    })()
    """;

    private static async Task CloseMyclioCardAsync(CdpClient cdp)
    {
        await cdp.EvaluateAsync("(() => {const x=document.getElementById('mcX');if(x)x.click();else document.querySelector('#mngOvl')?.remove();return true;})()");
        for (var attempt = 0; attempt < 30; attempt++)
        {
            var state = await cdp.EvaluateAsync("(() => ({open:!!document.querySelector('#mngCardModal')}))()");
            if (!Program.GetBoolean(state, "open")) return;
            await Task.Delay(100);
        }
        throw new InvalidOperationException("Карточка MYCLIO не закрылась после чтения.");
    }

    private static async Task<JsonObject> BuildUiMetaAsync(int port, string manageUrl, List<ScanResult> scans,
        JsonElement content, bool selfTest, Func<JsonElement, bool>? recordFilter = null)
    {
        recordFilter ??= record => Program.GetString(record, "date") == TargetDate;
        var maps = new Dictionary<string, ServiceMap>(StringComparer.Ordinal);
        foreach (var scan in scans)
        foreach (var record in Program.GetRecords(scan.Local))
        {
            if (!recordFilter(record) || Program.GetString(record, "record_type") != "booking") continue;
            var map = MapService(Program.GetString(record, "service"), content);
            if (map is not null) maps[map.Dir + "\0" + map.Service] = map;
        }
        var profiles = new Dictionary<string, JsonObject>(StringComparer.Ordinal);
        if (maps.Count > 0)
        {
            var pages = await GetBrowserPagesAsync(port);
            var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                         ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла перед чтением формы.");
            await using var cdp = new CdpClient(new Uri(myclio.Socket));
            await cdp.ConnectAsync();
            await cdp.EvaluateAsync("""
            (() => {
              document.querySelectorAll('#mngAsk,#mngSheet,#mngPick').forEach(x=>x.remove());
              const close=document.getElementById('mcX');if(close)close.click();else document.querySelector('#mngOvl')?.remove();
              const button=document.getElementById('mngNew');if(!button)throw Error('Нет кнопки новой записи');button.click();return true;
            })()
            """);
            var ready = false;
            for (var attempt = 0; attempt < 40; attempt++)
            {
                var state = await cdp.EvaluateAsync("(() => ({ready:String(document.querySelector('#mngCardModal')?.dataset.bid||'')===''&&!!document.querySelector('#mngCardModal')}))()");
                if (Program.GetBoolean(state, "ready")) { ready = true; break; }
                await Task.Delay(100);
            }
            if (!ready) throw new InvalidOperationException("Не удалось открыть новую форму MYCLIO для чтения назначений специалистов.");

            foreach (var map in maps.Values)
            {
                var probe = await cdp.EvaluateAsync(ProbeServiceAssignmentScript(map));
                if (!Program.GetBoolean(probe, "ok")) continue;
                foreach (var option in probe.GetProperty("specialists").EnumerateArray())
                {
                    var name = option.GetString() ?? "";
                    if (name.Length == 0) continue;
                    if (!profiles.TryGetValue(name, out var profile))
                    {
                        profile = new JsonObject
                        {
                            ["name"] = name, ["active"] = true, ["configured"] = true, ["services"] = new JsonArray()
                        };
                        profiles[name] = profile;
                    }
                    var services = profile["services"]!.AsArray();
                    if (!services.OfType<JsonObject>().Any(x => NodeString(x, "dir") == map.Dir && NodeString(x, "name") == map.Service))
                        services.Add(new JsonObject { ["dir"] = map.Dir, ["name"] = map.Service });
                }
            }
            await CloseMyclioCardAsync(cdp);
        }
        return new JsonObject
        {
            ["master_profiles"] = new JsonArray(profiles.Values.OrderBy(x => NodeString(x, "name"), StringComparer.Ordinal)
                .Select(x => (JsonNode?)x).ToArray())
        };
    }

    private static string ProbeServiceAssignmentScript(ServiceMap map) => $$"""
    (() => {
      const dir=document.getElementById('mcDir');if(!dir)return {ok:false,specialists:[]};
      if(!Array.from(dir.options).some(o=>o.value==={{JsonSerializer.Serialize(map.Dir)}}))return {ok:false,specialists:[]};
      dir.value={{JsonSerializer.Serialize(map.Dir)}};dir.dispatchEvent(new Event('change',{bubbles:true}));
      const service=document.querySelector('#mcSvcList select');if(!service)return {ok:false,specialists:[]};
      if(!Array.from(service.options).some(o=>o.value==={{JsonSerializer.Serialize(map.Service)}}))return {ok:false,specialists:[]};
      service.value={{JsonSerializer.Serialize(map.Service)}};service.dispatchEvent(new Event('change',{bubbles:true}));
      const spec=document.getElementById('mcSpec');
      return {ok:!!spec,specialists:spec?Array.from(spec.options).map(o=>String(o.value||'')).filter(Boolean):[]};
    })()
    """;

    private static List<ImportPlan> BuildPlans(List<ScanResult> scans, JsonElement content, JsonObject meta, out JsonArray skipped)
    {
        var plans = new List<ImportPlan>();
        var skippedRows = new List<JsonObject>();
        foreach (var scan in scans)
        foreach (var record in Program.GetRecords(scan.Local))
        {
            var sourceId = Program.GetString(record, "source_id");
            var reasons = new List<string>();
            if (Program.GetString(record, "date") != TargetDate) reasons.Add("date_not_2026_12_22");
            if (Program.GetString(record, "record_type") != "booking") reasons.Add("not_client_booking");
            if (Program.GetString(record, "status") != "planned") reasons.Add("status_not_planned");
            if (Program.GetBoolean(record, "review_required")) reasons.Add("source_review_required");
            if (sourceId.Length == 0 || !sourceId.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-')) reasons.Add("invalid_source_id");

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
                    ["date"] = Program.GetString(record, "date"),
                    ["reasons"] = new JsonArray(reasons.Distinct().Select(x => (JsonNode?)JsonValue.Create(x)).ToArray())
                });
                continue;
            }

            var payload = new JsonObject
            {
                ["action"] = "save",
                ["id"] = "",
                ["source_id"] = sourceId,
                ["import_key"] = "dikidi:2026-12-22:" + sourceId,
                ["date"] = TargetDate,
                ["start"] = Program.GetString(record, "start"),
                ["end"] = Program.GetString(record, "end"),
                ["client"] = Program.GetString(record, "client"),
                ["phone"] = Program.GetString(record, "phone"),
                ["dir"] = serviceMap!.Dir,
                ["service"] = serviceMap.Service,
                ["services"] = new JsonArray(serviceMap.Service),
                ["spec"] = staff,
                ["comment"] = $"DIKIDI ID: {sourceId} · контролируемый перенос 22.12.2026",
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
        return plans.OrderBy(x => NodeString(x.Payload, "start"), StringComparer.Ordinal)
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

    private static void PrintScanSummary(List<ScanResult> scans)
    {
        var records = scans.SelectMany(x => Program.GetRecords(x.Local)).ToList();
        var target = records.Where(x => Program.GetString(x, "date") == TargetDate).ToList();
        var bookings = target.Where(x => Program.GetString(x, "record_type") == "booking")
            .OrderBy(x => Program.GetString(x, "start"), StringComparer.Ordinal).ToList();
        var blocks = target.Count(x => Program.GetString(x, "record_type") == "time_block");
        var read = target.Count(x => Program.GetBoolean(x, "details_read"));
        Console.WriteLine($"DIKIDI: распознано позиций за 22.12.2026: {target.Count}; клиентских записей: {bookings.Count}; блокировок времени: {blocks}. Карточек прочитано: {read}/{target.Count}.");
        Console.WriteLine("ВСЕ РАСПОЗНАННЫЕ КЛИЕНТСКИЕ ЗАПИСИ:");
        foreach (var record in bookings)
        {
            var start = Program.GetString(record, "start");
            var end = Program.GetString(record, "end");
            var interval = start + (end.Length > 0 ? "–" + end : " · окончание не прочитано");
            var staff = Program.GetString(record, "staff");
            var detail = Program.GetBoolean(record, "details_read")
                ? "карточка прочитана; специалист: " + (staff.Length > 0 ? staff : "не прочитан")
                : "КАРТОЧКА НЕ ПРОЧИТАНА";
            Console.WriteLine($"- {interval} · {Program.GetString(record, "client")} · {Program.GetString(record, "service")} · {detail}");
        }
        Console.WriteLine();
    }

    private static void PrintSkippedBookings(List<ScanResult> scans, JsonArray skipped)
    {
        var records = scans.SelectMany(x => Program.GetRecords(x.Local))
            .Where(x => Program.GetString(x, "source_id").Length > 0)
            .GroupBy(x => Program.GetString(x, "source_id"), StringComparer.Ordinal)
            .ToDictionary(x => x.Key, x => x.First(), StringComparer.Ordinal);
        var rows = new List<string>();
        foreach (var skip in skipped.OfType<JsonObject>())
        {
            var sourceId = NodeString(skip, "source_id");
            if (!records.TryGetValue(sourceId, out var record)) continue;
            if (Program.GetString(record, "record_type") != "booking" || Program.GetString(record, "date") != TargetDate) continue;
            var descriptions = new List<string>();
            if (skip["reasons"] is JsonArray reasons)
                foreach (var reason in reasons)
                {
                    var code = reason?.GetValue<string>() ?? "";
                    if (code == "source_review_required")
                    {
                        if (Program.GetString(record, "details_status") == "details_not_found")
                            descriptions.Add("карточка DIKIDI не открылась или не была распознана");
                        if (record.TryGetProperty("review_reasons", out var review) && review.ValueKind == JsonValueKind.Array)
                            descriptions.AddRange(review.EnumerateArray().Select(x => SkipReason(x.GetString() ?? "")));
                    }
                    else descriptions.Add(SkipReason(code));
                }
            var text = string.Join("; ", descriptions.Where(x => x.Length > 0).Distinct());
            if (text.Length == 0) text = "требуется ручная проверка";
            rows.Add($"- {Program.GetString(record, "start")} · {Program.GetString(record, "client")} · {Program.GetString(record, "service")}: {text}");
        }
        if (rows.Count == 0) return;
        Console.WriteLine("КЛИЕНТСКИЕ ЗАПИСИ, НЕ ДОПУЩЕННЫЕ К ПЕРЕНОСУ:");
        foreach (var row in rows) Console.WriteLine(row);
        Console.WriteLine("Они не исчезли при чтении; перенос заблокирован до устранения указанной причины.");
        Console.WriteLine();
    }

    private static string SkipReason(string code) => code switch
    {
        "source_review_required" => "нужна проверка полей",
        "not_client_booking" => "блокировка времени, не клиентская запись",
        "missing_staff" => "не прочитан специалист",
        "missing_end" => "не прочитано окончание",
        "missing_client" => "не прочитан клиент",
        "missing_service" => "не прочитана услуга",
        "missing_date" => "не прочитана дата",
        "missing_start" => "не прочитано начало",
        "date_year_inferred" => "год не подтверждён карточкой",
        "invalid_interval" => "некорректный интервал",
        "field_conflicts" => "поля сетки и карточки расходятся",
        "service_mapping_missing" => "нет точного соответствия услуги MYCLIO",
        "staff_mapping_or_assignment_missing" => "услуга не назначена специалисту в MYCLIO",
        "status_not_planned" => "статус не является запланированным",
        "date_not_2026_12_22" => "другая дата",
        "outside_rolling_window" => "за пределами скользящих семи дней",
        "invalid_source_id" => "некорректный DIKIDI ID",
        _ => code
    };

    private static void PrintPlans(IReadOnlyList<ImportPlan> plans)
    {
        Console.WriteLine("ПОДХОДЯЩИЕ ЗАПИСИ ТОЛЬКО ЗА 22.12.2026:");
        for (var i = 0; i < plans.Count; i++)
        {
            var plan = plans[i];
            Console.WriteLine($"{i + 1}. {NodeString(plan.Payload, "start")}–{NodeString(plan.Payload, "end")} · {NodeString(plan.Payload, "client")} · {NodeString(plan.Payload, "service")} · {NodeString(plan.Payload, "spec")} · DIKIDI ID {plan.SourceId}");
        }
        Console.WriteLine();
    }

    private static void PrintPlan(ImportPlan plan, bool selfTest)
    {
        Console.WriteLine("ВЫБРАНА ОДНА ЗАПИСЬ:");
        Console.WriteLine($"DIKIDI ID: {plan.SourceId}");
        Console.WriteLine($"{TargetDateRu} {NodeString(plan.Payload, "start")}–{NodeString(plan.Payload, "end")}");
        Console.WriteLine($"Клиент: {NodeString(plan.Payload, "client")}");
        Console.WriteLine($"Услуга DIKIDI: {Program.GetString(plan.Source, "service")}");
        Console.WriteLine($"Услуга MYCLIO: {NodeString(plan.Payload, "service")} ({plan.MappingKind})");
        Console.WriteLine($"Специалист: {NodeString(plan.Payload, "spec")}");
        Console.WriteLine("Телефон: " + (NodeString(plan.Payload, "phone") is { Length: > 0 } phone ? phone : "не отображён, оставляем пустым"));
        Console.WriteLine("Деньги, оплата и вознаграждение: не переносятся.");
        Console.WriteLine(selfTest
            ? "Форма локального MYCLIO заполнена и проверена без сохранения."
            : "Форма НАСТОЯЩЕЙ MYCLIO заполнена, но ещё НЕ сохранена. Можно визуально проверить её во вкладке.");
        Console.WriteLine();
    }

    private static async Task<JsonObject> ImportOnceWithRecoveryAsync(int port, string manageUrl, ImportPlan plan,
        JsonObject initialState, JsonObject import, bool allowSave, bool selfTest)
    {
        var state = allowSave
            ? Clone(initialState)!.AsObject()
            : await ReadTargetDayStateViaUiAsync(port, manageUrl, selfTest);
        var found = FindByMarker(state, plan.SourceId, out var count);
        if (count > 1) throw new InvalidOperationException("В MYCLIO найдено несколько записей с этим DIKIDI ID. Автоматическое продолжение запрещено.");
        var ledgerId = LedgerInternalId(plan.SourceId);
        if (ledgerId.Length > 0 && (found is null || NodeString(found, "id") != ledgerId))
            throw new InvalidOperationException("Локальный журнал уже связывает DIKIDI ID с " + ledgerId + ", но эта запись не подтверждена в MYCLIO. Повторное создание запрещено.");
        if (found is not null)
        {
            if (!MatchesExpected(found, plan))
                throw new InvalidOperationException("В MYCLIO уже есть этот DIKIDI ID, но поля изменились. Мост не перезаписывает запись.");
            return new JsonObject
            {
                ["ok"] = true,
                ["duplicate"] = true,
                ["snapshot_hash"] = NodeString(state, "snapshot_hash"),
                ["item"] = Clone(found)
            };
        }
        if (!allowSave)
            throw new InvalidOperationException("При контрольной повторной проверке запись не найдена. Второе сохранение не выполнялось.");
        if (ItemsOnTarget(state).Any(x => !NodeBoolean(x, "deleted")))
            throw new InvalidOperationException("Перед сохранением на 22.12.2026 появилась другая запись. Перенос остановлен.");

        import["write_attempted"] = true;
        JsonObject click;
        try
        {
            click = await ClickSaveOnceAsync(port, manageUrl, selfTest);
        }
        catch (Exception ex)
        {
            click = new JsonObject
            {
                ["save_click_dispatched"] = false,
                ["dispatch_result_unknown"] = true,
                ["error_type"] = ex.GetType().Name
            };
        }

        JsonObject? recovered = null;
        var recoveredCount = 0;
        JsonObject? after = null;
        for (var attempt = 0; attempt < 50; attempt++)
        {
            after = await ReadTargetDayStateViaUiAsync(port, manageUrl, selfTest);
            recovered = FindByMarker(after, plan.SourceId, out recoveredCount);
            if (recoveredCount > 1)
                throw new InvalidOperationException("После сохранения найдено несколько записей с этим DIKIDI ID. Повторное сохранение не выполнялось.");
            if (recovered is not null) break;
            await Task.Delay(300);
        }
        if (recovered is null || after is null)
            throw new InvalidOperationException("MYCLIO не подтвердила запись через интерфейс. Повторное нажатие «Сохранить» НЕ выполнялось; проверьте форму и журнал вручную.");
        if (!MatchesExpected(recovered, plan))
            throw new InvalidOperationException("После сохранения найден DIKIDI ID, но поля записи отличаются. Повторное сохранение не выполнялось.");

        var unknown = NodeBoolean(click, "dispatch_result_unknown") || !NodeBoolean(click, "card_closed");
        return new JsonObject
        {
            ["ok"] = true,
            ["duplicate"] = false,
            ["recovered_after_unknown"] = unknown,
            ["retry_sent"] = false,
            ["save_button_click_calls"] = 1,
            ["save_button_clicks"] = NodeBoolean(click, "save_click_dispatched") ? 1 : 0,
            ["ui_save"] = click,
            ["snapshot_hash"] = NodeString(after, "snapshot_hash"),
            ["item"] = Clone(recovered)
        };
    }

    private static async Task<JsonObject> ClickSaveOnceAsync(int port, string manageUrl, bool selfTest, string expectedInternalId = "")
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла перед сохранением.");
        await using var cdp = new CdpClient(new Uri(myclio.Socket));
        await cdp.ConnectAsync();
        var clicked = await cdp.EvaluateAsync($$"""
        (() => {
          const expected={{JsonSerializer.Serialize(expectedInternalId)}};
          const card=document.querySelector('#mngCardModal');
          const save=document.getElementById('mcSave');
          if(!card||String(card.dataset.bid||'')!==expected)return {save_click_dispatched:false,error:'Подготовленная форма записи не найдена или относится к другому ID'};
          if(!save||save.disabled)return {save_click_dispatched:false,error:'Кнопка сохранения недоступна'};
          save.click();
          return {save_click_dispatched:true};
        })()
        """);
        if (!Program.GetBoolean(clicked, "save_click_dispatched"))
            throw new InvalidOperationException("Штатная кнопка «Сохранить» не нажата: " + Program.GetString(clicked, "error"));

        var cardClosed = false;
        var feedback = "";
        for (var attempt = 0; attempt < 60; attempt++)
        {
            await Task.Delay(250);
            var state = await cdp.EvaluateAsync("""
            (() => {
              const card=document.querySelector('#mngCardModal');
              const save=document.getElementById('mcSave');
              return {
                card_present:!!card,
                card_id:card?String(card.dataset.bid||''):'',
                save_disabled:save?!!save.disabled:false,
                feedback:Array.from(document.querySelectorAll('#mngToasts .mng-toast')).map(x=>String(x.innerText||'')).join(' · ').slice(-1000)
              };
            })()
            """);
            feedback = Program.GetString(state, "feedback");
            if (!Program.GetBoolean(state, "card_present"))
            {
                cardClosed = true;
                break;
            }
            if (state.TryGetProperty("save_disabled", out _) && !Program.GetBoolean(state, "save_disabled")) break;
        }
        return new JsonObject
        {
            ["save_click_dispatched"] = true,
            ["card_closed"] = cardClosed,
            ["dispatch_result_unknown"] = !cardClosed,
            ["ui_feedback_local_only"] = feedback
        };
    }

    private static async Task<JsonObject> ReadBackRequiredAsync(int port, string manageUrl, ImportPlan plan, string internalId, bool selfTest)
    {
        var state = await ReadTargetDayStateViaUiAsync(port, manageUrl, selfTest);
        var item = FindByMarker(state, plan.SourceId, out var count);
        if (count != 1 || item is null)
            throw new InvalidOperationException("Обратное чтение нашло не одну, а " + count + " записей с этим DIKIDI ID.");
        if (NodeString(item, "id") != internalId)
            throw new InvalidOperationException("Обратное чтение вернуло другой внутренний ID.");
        if (!MatchesExpected(item, plan))
            throw new InvalidOperationException("Обратное чтение MYCLIO не совпало с выбранной записью DIKIDI.");
        return new JsonObject
        {
            ["matching_source_marker_count"] = count,
            ["fields_match"] = true,
            ["internal_id"] = internalId,
            ["snapshot_hash"] = NodeString(state, "snapshot_hash"),
            ["item"] = Clone(item)
        };
    }

    private static JsonObject? FindByMarker(JsonObject state, string sourceId, out int count)
    {
        JsonObject? found = null;
        count = 0;
        var marker = Marker(sourceId);
        foreach (var item in state["items"]?.AsArray().OfType<JsonObject>() ?? Enumerable.Empty<JsonObject>())
        {
            if (NodeBoolean(item, "deleted") || !NodeString(item, "comment").StartsWith(marker, StringComparison.Ordinal)) continue;
            count++;
            found = item;
        }
        return found is null ? null : Clone(found)!.AsObject();
    }

    private static bool MatchesExpected(JsonObject actual, ImportPlan plan)
    {
        foreach (var field in new[] { "date", "start", "end", "client", "phone", "dir", "service", "spec", "comment", "state" })
            if (NodeString(actual, field) != NodeString(plan.Payload, field)) return false;
        var services = actual["services"]?.AsArray().Select(NodeText).ToArray() ?? Array.Empty<string>();
        if (services.Length != 1 || services[0] != NodeString(plan.Payload, "service") || NodeInt(actual, "done") != 0) return false;
        if (!NodeBoolean(plan.Payload, "preserve_financial")) return actual["amount"] is null && actual["pay"] is null && actual["reward"] is null;
        return JsonNode.DeepEquals(actual["amount"], plan.Payload["amount"]) && JsonNode.DeepEquals(actual["pay"], plan.Payload["pay"]) &&
               JsonNode.DeepEquals(actual["reward"], plan.Payload["reward"]);
    }

    private static List<JsonObject> ItemsOnTarget(JsonObject state) => ItemsOnDate(state, TargetDate);

    private static List<JsonObject> ItemsOnDate(JsonObject state, string targetDate) =>
        state["items"]?.AsArray().OfType<JsonObject>().Where(x => NodeString(x, "date") == targetDate).ToList() ?? new List<JsonObject>();

    private static string Marker(string sourceId) => $"DIKIDI ID: {sourceId} ·";

    private static string? TryMarkerSource(JsonObject item)
    {
        var comment = NodeString(item, "comment");
        if (!comment.StartsWith("DIKIDI ID: ", StringComparison.Ordinal)) return null;
        var end = comment.IndexOf('·');
        if (end <= 11) return null;
        return comment[11..end].Trim();
    }

    private static string LedgerInternalId(string sourceId)
    {
        if (!File.Exists(_ledgerPath)) return "";
        var ledger = JsonNode.Parse(File.ReadAllText(_ledgerPath))?.AsObject() ?? throw new InvalidOperationException("Локальный журнал переноса повреждён.");
        return NodeString(ledger["items"]?[sourceId]?.AsObject(), "internal_id");
    }

    private static void WriteLedger(ImportPlan plan, string internalId)
    {
        JsonObject ledger;
        if (File.Exists(_ledgerPath))
            ledger = JsonNode.Parse(File.ReadAllText(_ledgerPath))?.AsObject() ?? throw new InvalidOperationException("Локальный журнал переноса повреждён.");
        else ledger = new JsonObject { ["version"] = 1, ["items"] = new JsonObject() };
        var items = ledger["items"] as JsonObject ?? new JsonObject();
        ledger["items"] = items;
        var fingerprint = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(plan.Payload.ToJsonString())));
        if (items[plan.SourceId] is JsonObject old)
        {
            if (NodeString(old, "internal_id") != internalId || NodeString(old, "fingerprint") != fingerprint)
                throw new InvalidOperationException("Локальный журнал переноса противоречит сохранённой записи.");
        }
        items[plan.SourceId] = new JsonObject
        {
            ["internal_id"] = internalId,
            ["target_date"] = NodeString(plan.Payload, "date"),
            ["fingerprint"] = fingerprint,
            ["updated_at_utc"] = DateTime.UtcNow.ToString("O")
        };
        var temp = _ledgerPath + ".tmp";
        File.WriteAllText(temp, ledger.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        File.Move(temp, _ledgerPath, true);
    }

    private static void WriteLedgerAfterUpdate(ImportPlan plan, string internalId)
    {
        if (NodeString(plan.Payload, "id") != internalId || !NodeBoolean(plan.Payload, "preserve_financial"))
            throw new InvalidOperationException("Журнал исправления получил неверный внутренний ID или режим записи.");
        JsonObject ledger;
        if (File.Exists(_ledgerPath))
            ledger = JsonNode.Parse(File.ReadAllText(_ledgerPath))?.AsObject() ?? throw new InvalidOperationException("Локальный журнал переноса повреждён.");
        else ledger = new JsonObject { ["version"] = 1, ["items"] = new JsonObject() };
        var items = ledger["items"] as JsonObject ?? new JsonObject();
        ledger["items"] = items;
        if (items[plan.SourceId] is JsonObject old && NodeString(old, "internal_id") is { Length: > 0 } oldId && oldId != internalId)
            throw new InvalidOperationException("Локальный журнал связывает DIKIDI ID с другой записью MYCLIO.");
        var fingerprint = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(plan.Payload.ToJsonString())));
        items[plan.SourceId] = new JsonObject
        {
            ["internal_id"] = internalId,
            ["target_date"] = NodeString(plan.Payload, "date"),
            ["fingerprint"] = fingerprint,
            ["confirmed_update"] = true,
            ["updated_at_utc"] = DateTime.UtcNow.ToString("O")
        };
        var temp = _ledgerPath + ".tmp";
        File.WriteAllText(temp, ledger.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        File.Move(temp, _ledgerPath, true);
    }

    private static async Task<JsonObject> RecheckPrefillAsync(int port, string manageUrl, ImportPlan plan, JsonObject initialState, bool selfTest, string? targetDate = null)
    {
        targetDate ??= TargetDate;
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла после подтверждения.");
        await using var cdp = new CdpClient(new Uri(myclio.Socket));
        await cdp.ConnectAsync();
        if (selfTest && Environment.GetEnvironmentVariable("MYCLIO_TEST_MUTATE_AFTER_CONFIRM") == "1")
            await cdp.EvaluateAsync("(() => {const el=document.getElementById('mcClient');el.value+=' · ИЗМЕНЕНО';el.dispatchEvent(new Event('input',{bubbles:true}));return true;})()");
        var expectedCardId = NodeString(plan.Payload, "id");
        var form = await cdp.EvaluateAsync($$"""
        (() => {
          const expected={{JsonSerializer.Serialize(expectedCardId)}};
          const card=document.querySelector('#mngCardModal');
          const dayIds=Array.from(document.querySelectorAll('.mng-ev[data-bid]')).map(x=>String(x.dataset.bid||'')).filter(Boolean).sort();
          const selectedDate=String(document.querySelector('.mng-dc.on')?.dataset.d||'');
          if(!card||String(card.dataset.bid||'')!==expected)return {card_present:false,day_ids:dayIds,selected_date:selectedDate};
          const value=id=>{const el=document.getElementById(id);return el?String(el.value||''):'';};
          const service=document.querySelector('#mcSvcList select');
          return {
            card_present:true,date:value('mcDate'),start:value('mcStart'),duration:Number(value('mcDur')||0),
            client:value('mcClient'),phone:value('mcPhone'),dir:value('mcDir'),spec:value('mcSpec'),
            service:service?String(service.value||''):'',comment:value('mcComm'),
            done:!!document.getElementById('mcDone')?.checked,amount:value('mcAmount'),reward:value('mcReward'),
            pay:document.querySelector('input[name="mcPay"]:checked')?.value||'',
            no_reward:!!document.getElementById('mcNoRew')?.checked,
            day_ids:dayIds,selected_date:selectedDate,
            errors:Array.isArray(window.__myclioBridgeErrors)?window.__myclioBridgeErrors:[]
          };
        })()
        """);
        if (!Program.GetBoolean(form, "card_present"))
            throw new InvalidOperationException("После подтверждения подготовленная форма MYCLIO закрылась или изменилась. Мост не нажимал «Сохранить»; требуется ручная проверка журнала.");
        if (Program.GetString(form, "selected_date") != targetDate)
            throw new InvalidOperationException("После подтверждения в MYCLIO выбран другой день. Сохранение остановлено.");
        var expectedIds = ItemsOnDate(initialState, targetDate).Where(x => !NodeBoolean(x, "deleted"))
            .Select(x => NodeString(x, "id")).Where(x => x.Length > 0).OrderBy(x => x, StringComparer.Ordinal).ToArray();
        var actualIds = form.GetProperty("day_ids").EnumerateArray().Select(x => x.GetString() ?? "").OrderBy(x => x, StringComparer.Ordinal).ToArray();
        if (!expectedIds.SequenceEqual(actualIds))
            throw new InvalidOperationException("Перед сохранением состав записей на " + targetDate + " изменился. Сохранение остановлено.");
        if (!FormFieldsMatch(form, plan))
            throw new InvalidOperationException("После подтверждения обнаружено ручное изменение формы. Сохранение остановлено, чтобы не перенести непроверенные данные.");
        if (form.GetProperty("errors").GetArrayLength() > 0)
            throw new InvalidOperationException("После подтверждения обнаружены ошибки интерфейса MYCLIO.");
        return new JsonObject
        {
            ["card_present"] = true, ["fields_match"] = true, ["manual_changes_detected"] = false,
            ["target_day_unchanged"] = true, ["visible_day_record_count"] = actualIds.Length
        };
    }

    private static async Task<JsonObject> PrefillMyclioFormAsync(int port, string manageUrl, ImportPlan plan, bool selfTest, bool neutralDirection = false)
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла перед заполнением формы.");
        await using var cdp = new CdpClient(new Uri(myclio.Socket));
        await cdp.ConnectAsync();
        await cdp.EvaluateAsync("(() => {const old=document.querySelector('#mngOvl');if(old){const x=document.getElementById('mcX');if(x)x.click();else old.remove();}const b=document.getElementById('mngNew');if(!b)throw Error('Кнопка новой записи не найдена');b.click();return true;})()");

        JsonElement result = default;
        var ready = false;
        for (var attempt = 0; attempt < 40; attempt++)
        {
            result = await cdp.EvaluateAsync(PrefillFieldsScript(plan, neutralDirection));
            if (Program.GetBoolean(result, "card_ready"))
            {
                ready = true;
                break;
            }
            await Task.Delay(250);
        }
        if (!ready) throw new InvalidOperationException("Новая карточка MYCLIO не открылась для предварительного заполнения.");
        if (!Program.GetBoolean(result, "ok"))
            throw new InvalidOperationException("Не удалось точно заполнить форму MYCLIO: " + Program.GetString(result, "error"));
        if (!FormBaseFieldsMatch(result, plan))
            throw new InvalidOperationException("Основные поля формы MYCLIO не совпали с выбранной записью. Сохранение запрещено.");
        if (!neutralDirection)
        {
            var completed = await CompleteMyclioFormAsync(port, manageUrl, plan, selfTest);
            result = JsonDocument.Parse(completed.ToJsonString()).RootElement.Clone();
        }
        var fieldsMatch = neutralDirection || FormFieldsMatch(result, plan);
        if (!fieldsMatch)
            throw new InvalidOperationException("Предварительно заполненная форма MYCLIO не совпала с выбранной записью. Сохранение запрещено.");
        var errors = result.GetProperty("errors").GetArrayLength();
        if (errors > 0) throw new InvalidOperationException("В интерфейсе MYCLIO обнаружены ошибки при заполнении формы.");
        await ActivatePageAsync(port, myclio.Id);
        return new JsonObject
        {
            ["actual_ui_form"] = true,
            ["production_form"] = !selfTest,
            ["saved_before_confirmation"] = false,
            ["fields_match"] = true,
            ["direction_selection_required"] = neutralDirection,
            ["neutral_direction"] = neutralDirection,
            ["financial_fields_empty"] = true,
            ["error_count"] = errors
        };
    }

    private static string PrefillFieldsScript(ImportPlan plan, bool neutralDirection = false) => $$"""
    (() => {
      const p = {{plan.Payload.ToJsonString()}};
      const neutral = {{(neutralDirection ? "true" : "false")}};
      const card = document.querySelector('#mngCardModal');
      if (!card || String(card.dataset.bid || '') !== String(p.id || '')) return {card_ready:false};
      const error = message => ({card_ready:true,ok:false,error:String(message),errors:window.__myclioBridgeErrors||[]});
      const input = (id,value) => {
        const el=document.getElementById(id); if(!el)throw Error('Нет поля '+id);
        el.value=String(value??'');el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));
      };
      const select = (id,value) => {
        const el=document.getElementById(id);if(!el)throw Error('Нет поля '+id);
        if(!Array.from(el.options).some(o=>o.value===String(value)))throw Error('В поле '+id+' нет точного значения '+value);
        el.value=String(value);el.dispatchEvent(new Event('change',{bubbles:true}));
      };
      try {
        input('mcDate',p.date);
        if(neutral){
          const dir=document.getElementById('mcDir');if(!dir)throw Error('Нет выбора направления');
          if(!Array.from(dir.options).some(o=>o.value===''))dir.insertAdjacentHTML('afterbegin','<option value="">— выберите направление —</option>');
          dir.value='';dir.dispatchEvent(new Event('change',{bubbles:true}));
        } else select('mcDir',p.dir);
        select('mcDur',String((()=>{const a=p.start.split(':').map(Number),b=p.end.split(':').map(Number);return b[0]*60+b[1]-a[0]*60-a[1];})()));
        select('mcStart',p.start);
        input('mcClient',p.client);input('mcPhone',p.phone);input('mcComm',p.comment);
        const done=document.getElementById('mcDone');if(done){done.checked=false;done.dispatchEvent(new Event('change',{bubbles:true}));}
        if(!p.preserve_financial){
          input('mcAmount','');
          document.querySelectorAll('input[name="mcPay"]').forEach(el=>{el.checked=false;el.dispatchEvent(new Event('change',{bubbles:true}));});
          const noRew=document.getElementById('mcNoRew');if(noRew){noRew.checked=false;noRew.dispatchEvent(new Event('change',{bubbles:true}));}
          input('mcReward','');
        }
        const value=id=>{const el=document.getElementById(id);return el?String(el.value||''):'';};
        const service=document.querySelector('#mcSvcList select');
        return {
          card_ready:true,ok:true,
          date:value('mcDate'),start:value('mcStart'),duration:Number(value('mcDur')||0),
          client:value('mcClient'),phone:value('mcPhone'),dir:value('mcDir'),spec:value('mcSpec'),
          service:service?String(service.value||''):'',comment:value('mcComm'),
          done:!!document.getElementById('mcDone')?.checked,
          amount:value('mcAmount'),reward:value('mcReward'),
          pay:document.querySelector('input[name="mcPay"]:checked')?.value||'',
          no_reward:!!document.getElementById('mcNoRew')?.checked,
          errors:Array.isArray(window.__myclioBridgeErrors)?window.__myclioBridgeErrors:[]
        };
      } catch(e) { return error(e.message||e); }
    })()
    """;

    private static string CompletePrefillFieldsScript(ImportPlan plan) => $$"""
    (() => {
      const p={{plan.Payload.ToJsonString()}};
      const card=document.querySelector('#mngCardModal');
      if(!card||String(card.dataset.bid||'')!==String(p.id||''))return {card_ready:false};
      const error=message=>({card_ready:true,ok:false,error:String(message),errors:window.__myclioBridgeErrors||[]});
      try{
        const dir=document.getElementById('mcDir');
        const selected=String(dir?.value||'');
        if(!selected)return error('Выберите направление в форме MYCLIO, затем нажмите «Заполнить услугу» в панели.');
        if(p.dir&&selected!==p.dir)return error('В MYCLIO выбрано направление «'+selected+'», а для этой записи требуется «'+p.dir+'». Исправьте выбор и повторите.');
        const svc=document.querySelector('#mcSvcList select');if(!svc)throw Error('Нет выбора услуги');
        if(p.custom_service){
          if(typeof window.masterAllows==='function'&&!window.__myclioBridgeCustomMasterAllows){
            const original=window.masterAllows,custom=String(p.service);
            window.__myclioBridgeCustomMasterAllows=original;
            window.masterAllows=function(profile,dirCat,names){
              if(profile&&profile.active&&Array.isArray(names)&&names.length&&names.every(name=>name===custom))return true;
              return original.apply(this,arguments);
            };
          }
          if(!Array.from(svc.options).some(o=>o.value===''))throw Error('В MYCLIO нет штатного сценария «другое (вписать)»');
          svc.value='';svc.dispatchEvent(new Event('change',{bubbles:true}));
          return {card_ready:true,ok:false,custom_input_required:true,dir:selected,errors:Array.isArray(window.__myclioBridgeErrors)?window.__myclioBridgeErrors:[]};
        }
        if(!Array.from(svc.options).some(o=>o.value===p.service))throw Error('В настоящей MYCLIO нет точной услуги '+p.service);
        svc.value=p.service;svc.dispatchEvent(new Event('change',{bubbles:true}));
        return {card_ready:true,ok:true,custom_input_required:false,dir:selected,errors:Array.isArray(window.__myclioBridgeErrors)?window.__myclioBridgeErrors:[]};
      }catch(e){return error(e.message||e);}
    })()
    """;

    private static string FinalizePrefillFieldsScript(ImportPlan plan) => $$"""
    (() => {
      const p={{plan.Payload.ToJsonString()}};
      const card=document.querySelector('#mngCardModal');
      if(!card||String(card.dataset.bid||'')!==String(p.id||''))return {card_ready:false};
      const error=message=>({card_ready:true,ok:false,error:String(message),errors:window.__myclioBridgeErrors||[]});
      const select=(id,value)=>{
        const el=document.getElementById(id);if(!el)throw Error('Нет поля '+id);
        if(!Array.from(el.options).some(o=>o.value===String(value)))throw Error('В поле '+id+' нет точного значения '+value+'. Для пользовательской услуги нужен активный специалист в MYCLIO.');
        el.value=String(value);el.dispatchEvent(new Event('change',{bubbles:true}));
      };
      try{
        if(document.getElementById('mngAsk'))return error('Окно ввода пользовательской услуги ещё открыто');
        const selectedDir=String(document.getElementById('mcDir')?.value||'');
        if(!selectedDir)throw Error('Направление не выбрано');
        if(p.dir&&selectedDir!==p.dir)throw Error('Направление изменилось после проверки');
        const svc=document.querySelector('#mcSvcList select');
        if(!svc||String(svc.value||'')!==p.service)throw Error('Услуга в форме не совпадает с «'+p.service+'»');
        select('mcSpec',p.spec);
        const value=id=>{const el=document.getElementById(id);return el?String(el.value||''):'';};
        return {
          card_ready:true,ok:true,date:value('mcDate'),start:value('mcStart'),duration:Number(value('mcDur')||0),
          client:value('mcClient'),phone:value('mcPhone'),dir:selectedDir,spec:value('mcSpec'),
          service:String(svc.value||''),comment:value('mcComm'),done:!!document.getElementById('mcDone')?.checked,
          amount:value('mcAmount'),reward:value('mcReward'),pay:document.querySelector('input[name="mcPay"]:checked')?.value||'',
          no_reward:!!document.getElementById('mcNoRew')?.checked,
          errors:Array.isArray(window.__myclioBridgeErrors)?window.__myclioBridgeErrors:[]
        };
      }catch(e){return error(e.message||e);}
    })()
    """;

    private static async Task<JsonObject> CompleteMyclioFormAsync(int port, string manageUrl, ImportPlan plan, bool selfTest)
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла перед заполнением услуги.");
        await using var cdp = new CdpClient(new Uri(myclio.Socket));
        await cdp.ConnectAsync();
        var result = await cdp.EvaluateAsync(CompletePrefillFieldsScript(plan));
        if (!Program.GetBoolean(result, "card_ready")) throw new InvalidOperationException("Подготовленная карточка MYCLIO закрылась. Сохранение не выполнялось.");
        if (Program.GetBoolean(result, "custom_input_required"))
        {
            var ready = false;
            for (var attempt = 0; attempt < 30; attempt++)
            {
                var dialog = await cdp.EvaluateAsync("(() => ({ready:!!document.getElementById('mngAskInp')}))()");
                if (Program.GetBoolean(dialog, "ready")) { ready = true; break; }
                await Task.Delay(100);
            }
            if (!ready) throw new InvalidOperationException("Штатное окно ввода пользовательской услуги MYCLIO не открылось.");
            var custom = await cdp.EvaluateAsync($$"""
            (() => {
              const input=document.getElementById('mngAskInp'),yes=document.getElementById('mngAskYes');
              if(!input||!yes)return {ok:false};
              input.value={{JsonSerializer.Serialize(NodeString(plan.Payload, "service"))}};
              input.dispatchEvent(new Event('input',{bubbles:true}));yes.click();return {ok:true};
            })()
            """);
            if (!Program.GetBoolean(custom, "ok")) throw new InvalidOperationException("Не удалось подтвердить пользовательскую услугу в штатном окне MYCLIO.");
            await Task.Delay(150);
        }
        else if (!Program.GetBoolean(result, "ok"))
            throw new InvalidOperationException("Не удалось выбрать направление и услугу: " + Program.GetString(result, "error"));

        result = await cdp.EvaluateAsync(FinalizePrefillFieldsScript(plan));
        if (!Program.GetBoolean(result, "card_ready")) throw new InvalidOperationException("Карточка MYCLIO закрылась до завершения заполнения.");
        if (!Program.GetBoolean(result, "ok")) throw new InvalidOperationException("Не удалось завершить форму MYCLIO: " + Program.GetString(result, "error"));
        if (NodeString(plan.Payload, "dir").Length == 0) plan.Payload["dir"] = Program.GetString(result, "dir");
        if (!FormFieldsMatch(result, plan)) throw new InvalidOperationException("После выбора направления поля MYCLIO не совпали с выбранной записью.");
        if (result.GetProperty("errors").GetArrayLength() > 0) throw new InvalidOperationException("В интерфейсе MYCLIO обнаружены ошибки при заполнении формы.");
        await ActivatePageAsync(port, myclio.Id);
        var report = JsonNode.Parse(result.GetRawText())!.AsObject();
        report["actual_ui_form"] = true;
        report["production_form"] = !selfTest;
        report["saved_before_confirmation"] = false;
        report["fields_match"] = true;
        report["custom_service_visible_flow"] = NodeBoolean(plan.Payload, "custom_service");
        report["financial_fields_preserved"] = NodeBoolean(plan.Payload, "preserve_financial");
        return report;
    }

    private static async Task<JsonObject> PrefillExistingMyclioFormAsync(int port, string manageUrl, ImportPlan plan, bool selfTest)
    {
        var internalId = NodeString(plan.Payload, "id");
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла перед открытием существующей записи.");
        await using (var cdp = new CdpClient(new Uri(myclio.Socket)))
        {
            await cdp.ConnectAsync();
            var opened = await cdp.EvaluateAsync(OpenMyclioCardScript(internalId));
            if (!Program.GetBoolean(opened, "clicked")) throw new InvalidOperationException("Выбранная запись MYCLIO не найдена в исходном дне.");
            JsonElement result = default;
            var ready = false;
            for (var attempt = 0; attempt < 40; attempt++)
            {
                var edit = await cdp.EvaluateAsync($$"""
                (() => {const wanted={{JsonSerializer.Serialize(internalId)}};const card=document.querySelector('#mngCardModal');if(!card)return {ready:false};const b=document.getElementById('mcEditBtn');if(b)b.click();return {ready:String(card.dataset.bid||'')===wanted&&!!document.getElementById('mcDir')};})()
                """);
                if (Program.GetBoolean(edit, "ready"))
                {
                    result = await cdp.EvaluateAsync(PrefillFieldsScript(plan));
                    if (Program.GetBoolean(result, "card_ready")) { ready = true; break; }
                }
                await Task.Delay(150);
            }
            if (!ready) throw new InvalidOperationException("Существующая карточка MYCLIO не открылась для исправления.");
            if (!Program.GetBoolean(result, "ok")) throw new InvalidOperationException("Не удалось заполнить существующую запись: " + Program.GetString(result, "error"));
            if (!FormBaseFieldsMatch(result, plan)) throw new InvalidOperationException("Основные поля существующей записи не совпали с подтверждаемым исправлением.");
        }
        var completed = await CompleteMyclioFormAsync(port, manageUrl, plan, selfTest);
        completed["existing_form"] = true;
        completed["same_internal_id"] = NodeString(plan.Payload, "id") == internalId;
        return completed;
    }

    private static bool FormBaseFieldsMatch(JsonElement form, ImportPlan plan)
    {
        foreach (var field in new[] { "date", "start", "client", "phone", "comment" })
            if (Program.GetString(form, field) != NodeString(plan.Payload, field)) return false;
        var start = ToMinutes(NodeString(plan.Payload, "start"));
        var end = ToMinutes(NodeString(plan.Payload, "end"));
        return Program.GetInt(form, "duration") == end - start && FinancialFieldsMatch(form, plan);
    }

    private static bool FinancialFieldsMatch(JsonElement form, ImportPlan plan)
    {
        if (Program.GetBoolean(form, "done") || NodeInt(plan.Payload, "done") != 0) return false;
        if (!NodeBoolean(plan.Payload, "preserve_financial"))
            return Program.GetString(form, "amount").Length == 0 && Program.GetString(form, "reward").Length == 0 &&
                   Program.GetString(form, "pay").Length == 0 && !Program.GetBoolean(form, "no_reward");
        return Program.GetString(form, "amount") == NodeString(plan.Payload, "amount") &&
               Program.GetString(form, "reward") == NodeString(plan.Payload, "reward") &&
               Program.GetString(form, "pay") == NodeString(plan.Payload, "pay") &&
               Program.GetBoolean(form, "no_reward") == (NodeString(plan.Payload, "reward") == "0");
    }

    private static bool FormFieldsMatch(JsonElement form, ImportPlan plan)
    {
        foreach (var field in new[] { "dir", "spec", "service" })
            if (Program.GetString(form, field) != NodeString(plan.Payload, field)) return false;
        return FormBaseFieldsMatch(form, plan);
    }

    private static async Task<JsonObject> VerifyMyclioUiAsync(int port, string manageUrl, ImportPlan plan, string internalId,
        bool selfTest, string outputDirectory, string stamp)
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла перед обратной проверкой.");
        await using var cdp = new CdpClient(new Uri(myclio.Socket));
        await cdp.ConnectAsync();
        if (selfTest) await cdp.SetViewportAsync(1440, 1000);
        var separator = manageUrl.Contains('?', StringComparison.Ordinal) ? "&open=" : "?open=";
        await cdp.NavigateAsync(manageUrl + separator + Uri.EscapeDataString(internalId));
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
        if (!found) throw new InvalidOperationException("Сохранённая карточка не открылась в интерфейсе MYCLIO.");
        if (!UiFieldsMatch(ui, plan, selfTest)) throw new InvalidOperationException("Поля карточки MYCLIO после сохранения не совпали с выбранной записью DIKIDI.");
        var errors = ui.GetProperty("errors");
        if (errors.GetArrayLength() > 0)
            throw new InvalidOperationException("В интерфейсе MYCLIO обнаружены ошибки: " + string.Join("; ", errors.EnumerateArray().Select(x => x.ToString())));

        string? screenshotName = null;
        if (selfTest)
        {
            var bytes = await cdp.CaptureScreenshotAsync();
            screenshotName = $"myclio-production-ui-readback-{stamp}.png";
            await File.WriteAllBytesAsync(Path.Combine(outputDirectory, screenshotName), bytes);
        }
        await ActivatePageAsync(port, myclio.Id);
        return new JsonObject
        {
            ["card_found"] = true,
            ["fields_match"] = true,
            ["actual_production_ui"] = !selfTest,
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
        date: value('mcDate'), start: value('mcStart'), duration: Number(value('mcDur') || 0),
        client: value('mcClient'), phone: value('mcPhone'), dir: value('mcDir'), spec: value('mcSpec'),
        service: service ? String(service.value || '') : '', comment: value('mcComm'),
        header: card ? String(card.querySelector('.dt')?.innerText || '') : '',
        source_banner: card ? String(card.querySelector('.dk-src')?.innerText || '') : '',
        errors: Array.isArray(window.__myclioBridgeErrors) ? window.__myclioBridgeErrors : []
      };
    })()
    """;

    private static bool UiFieldsMatch(JsonElement ui, ImportPlan plan, bool selfTest)
    {
        foreach (var field in new[] { "date", "start", "client", "phone", "dir", "spec", "service", "comment" })
            if (Program.GetString(ui, field) != NodeString(plan.Payload, field)) return false;
        var start = ToMinutes(NodeString(plan.Payload, "start"));
        var end = ToMinutes(NodeString(plan.Payload, "end"));
        return Program.GetInt(ui, "duration") == end - start &&
               Program.GetString(ui, "header").Contains(NodeString(plan.Payload, "start") + "–" + NodeString(plan.Payload, "end"), StringComparison.Ordinal);
    }

    private static int ToMinutes(string value) =>
        TimeSpan.TryParseExact(value, @"hh\:mm", null, out var time) ? (int)time.TotalMinutes : -1;

    private static JsonObject BuildLocalReport(List<ScanResult> scans, JsonObject import, JsonObject browser,
        string? failure, string? failureMessage, bool selfTest, DateTime startedAt)
    {
        var attempted = NodeBoolean(import, "write_attempted");
        return new JsonObject
        {
            ["experiment"] = "MYCLIO-DIKIDI-Controlled-Production-22",
            ["version"] = Version,
            ["created_at_utc"] = startedAt.ToString("O"),
            ["completed_at_utc"] = DateTime.UtcNow.ToString("O"),
            ["mode"] = selfTest ? "PRODUCTION_WORKFLOW_SELF_TEST" : "PRODUCTION_SINGLE_CONFIRMED_IMPORT_2026_12_22",
            ["target_date"] = TargetDate,
            ["writes_to_dikidi"] = false,
            ["writes_to_myclio_production"] = !selfTest && attempted,
            ["writes_to_myclio_staging"] = selfTest && attempted,
            ["privacy"] = "LOCAL_FULL_REPORT_NO_PASSWORDS_COOKIES_SESSION_STORAGE_OR_TOKENS",
            ["self_test"] = selfTest,
            ["result"] = failure is null ? NodeString(import, "status") == "PASS" ? "PASS" : "CANCELED" : "FAIL",
            ["error_type"] = failure,
            ["error_message"] = failureMessage,
            ["browser"] = Clone(browser),
            ["production_import"] = Clone(import),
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
        var prefill = import["ui_prefill"] as JsonObject;
        var recheck = import["form_recheck"] as JsonObject;
        var ui = import["ui_read_back"] as JsonObject;
        var attempted = NodeBoolean(import, "write_attempted");
        var publicImport = new JsonObject
        {
            ["status"] = NodeString(import, "status"),
            ["target_date"] = TargetDate,
            ["myclio_control"] = "VISIBLE_UI_ONLY",
            ["auth_material_read_by_bridge"] = false,
            ["record_key"] = plan is null ? "" : Program.ShortHash(NodeString(plan, "source_id")),
            ["internal_id"] = NodeString(import, "internal_id"),
            ["mapping_kind"] = plan is null ? "" : NodeString(plan, "mapping_kind"),
            ["write_confirmed"] = NodeBoolean(import, "write_confirmed"),
            ["write_attempted"] = attempted,
            ["created_now"] = NodeBoolean(import, "created_now"),
            ["recovered_after_unknown"] = NodeBoolean(import, "recovered_after_unknown"),
            ["target_day_existing_before"] = NodeInt(import, "target_day_existing_before"),
            ["target_day_existing_after"] = NodeInt(import, "target_day_existing_after"),
            ["ui_prefill_fields_match"] = prefill is not null && NodeBoolean(prefill, "fields_match"),
            ["saved_before_confirmation"] = prefill is not null && NodeBoolean(prefill, "saved_before_confirmation"),
            ["form_recheck_fields_match"] = recheck is not null && NodeBoolean(recheck, "fields_match"),
            ["read_back_fields_match"] = readBack is not null && NodeBoolean(readBack, "fields_match"),
            ["duplicate_recognized"] = duplicate is not null && NodeBoolean(duplicate, "duplicate_recognized"),
            ["same_internal_id"] = duplicate is not null && NodeBoolean(duplicate, "same_internal_id"),
            ["second_save_sent"] = duplicate is not null && NodeBoolean(duplicate, "second_save_sent"),
            ["matching_source_marker_count"] = after is null ? 0 : NodeInt(after, "matching_source_marker_count"),
            ["ui_card_found"] = ui is not null && NodeBoolean(ui, "card_found"),
            ["ui_fields_match"] = ui is not null && NodeBoolean(ui, "fields_match"),
            ["ui_error_count"] = ui is null ? 0 : NodeInt(ui, "console_and_resource_errors"),
            ["staging_stats"] = Clone(import["staging_stats"])
        };
        return new JsonObject
        {
            ["experiment"] = "MYCLIO-DIKIDI-Controlled-Production-22",
            ["version"] = Version,
            ["created_at_utc"] = startedAt.ToString("O"),
            ["completed_at_utc"] = DateTime.UtcNow.ToString("O"),
            ["mode"] = selfTest ? "PRODUCTION_WORKFLOW_SELF_TEST" : "PRODUCTION_SINGLE_CONFIRMED_IMPORT_2026_12_22",
            ["target_date"] = TargetDate,
            ["writes_to_dikidi"] = false,
            ["writes_to_myclio_production"] = !selfTest && attempted,
            ["writes_to_myclio_staging"] = selfTest && attempted,
            ["privacy"] = "SANITIZED_SUMMARY_NO_CLIENT_VALUES_OR_CREDENTIALS",
            ["self_test"] = selfTest,
            ["result"] = failure is null ? NodeString(import, "status") == "PASS" ? "PASS" : "CANCELED" : "FAIL",
            ["error_type"] = failure,
            ["browser"] = Clone(browser),
            ["production_import"] = publicImport,
            ["pages"] = new JsonArray(scans.Select(x => (JsonNode?)JsonNode.Parse(x.Public.GetRawText())).ToArray())
        };
    }

    private static string BuildSummary(JsonObject import, string? failure, bool selfTest)
    {
        var status = failure is null ? NodeString(import, "status") == "PASS" ? "PASS" : "CANCELED" : "FAIL";
        var lines = new List<string>
        {
            "MYCLIO ← DIKIDI — контролируемый перенос 22.12.2026, версия " + Version,
            "Результат: " + status,
            "DIKIDI: только чтение существующих записей.",
            selfTest ? "MYCLIO: локальный self-test боевого сценария." : "MYCLIO: настоящая рабочая админка.",
            "Сохранение: только выбранная запись и только после отдельного подтверждения.",
            "MYCLIO: управление только через видимую штатную форму, без извлечения токена.",
            "Повторное нажатие «Сохранить» для контрольной проверки: не выполнялось.",
            "Деньги, оплата и вознаграждение: не переносились.",
            selfTest
                ? "Внешние побочные эффекты self-test: 0."
                : "Штатные серверные уведомления и контуры MYCLIO не отключались; мост не вызывает их отдельно."
        };
        if (import["plan"] is JsonObject plan)
        {
            lines.Add("Ключ записи: " + Program.ShortHash(NodeString(plan, "source_id")));
            lines.Add("Внутренний ID: " + NodeString(import, "internal_id"));
            lines.Add("Сохранение подтверждено пользователем: " + NodeBoolean(import, "write_confirmed"));
            lines.Add("Нажатие штатной кнопки «Сохранить» выполнялось: " + NodeBoolean(import, "write_attempted"));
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

    private static string NodeText(JsonNode? node)
    {
        if (node is not JsonValue value) return "";
        if (value.TryGetValue<string>(out var text)) return text ?? "";
        return value.ToJsonString();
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
