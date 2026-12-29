using System.Diagnostics;
using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MyclioSafeInbound;

internal sealed record ScanResult(JsonElement Local, JsonElement Public);

internal static class Program
{
    internal const string DikidiStartUrl = "https://dikidi.net/ru/owner/journal/";
    internal static readonly JsonSerializerOptions PrettyJson = new() { WriteIndented = true };
    internal static readonly UTF8Encoding Utf8NoBom = new(false);

    public static async Task<int> Main()
    {
        try
        {
            var mode = Environment.GetEnvironmentVariable("MYCLIO_BRIDGE_MODE") ?? "";
            if (mode == "STAGING_V4") return await TwoTabBridge.RunAsync();
            if (mode == "PRODUCTION22_CONSOLE") return await ProductionBridge.RunAsync();
            if (mode == "ROLLING_UNIT_TEST" && Environment.GetEnvironmentVariable("MYCLIO_POC_ALLOW_LOOPBACK") == "1") return RollingSyntheticTests.Run();
            if (Environment.GetEnvironmentVariable("MYCLIO_POC_ALLOW_LOOPBACK") == "1" && mode != "PANEL_V7")
                return await ProductionBridge.RunAsync();
            return await PanelBridge.RunAsync();
        }
        catch (Exception ex)
        {
            StartupDiagnostics.ShowFatal(ex);
            return 1;
        }
    }

    private const int MaxDetailsPerScan = 10;

    internal static Task<List<ScanResult>> CaptureAllowedPages(int port, bool selfTest) =>
        CaptureAllowedPages(port, selfTest, 2, MaxDetailsPerScan);

    internal static async Task<List<ScanResult>> CaptureAllowedPages(int port, bool selfTest, int maxPages, int maxDetailsPerScan)
    {
        if (maxPages < 1 || maxPages > 32 || maxDetailsPerScan < 1 || maxDetailsPerScan > 500)
            throw new ArgumentOutOfRangeException(nameof(maxPages), "Недопустимый предел чтения журнала.");
        var sockets = await GetDikidiSocketsAsync(port, selfTest);
        var results = new List<ScanResult>();
        foreach (var socket in sockets.Take(maxPages))
        {
            await using var cdp = new CdpClient(new Uri(socket));
            await cdp.ConnectAsync();
            results.Add(await CaptureConnectedPageAsync(cdp, maxDetailsPerScan));
        }
        return results;
    }

    /// <summary>
    /// Последовательно выбирает каждую дату в одной видимой вкладке журнала DIKIDI.
    /// Используются только обычные элементы календаря; скрытые API и выдуманные URL не вызываются.
    /// </summary>
    internal static async Task<List<ScanResult>> CaptureDikidiWindowAsync(
        int port, bool selfTest, IReadOnlyList<string> dates, int maxDetailsPerScan,
        Action<int, int, string>? progress = null)
    {
        if (dates.Count == 0 || dates.Count > 32 || dates.Distinct(StringComparer.Ordinal).Count() != dates.Count ||
            maxDetailsPerScan < 1 || maxDetailsPerScan > 500)
            throw new ArgumentOutOfRangeException(nameof(dates), "Недопустимый набор дат или предел чтения журнала.");
        foreach (var date in dates)
            _ = DateTime.ParseExact(date, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None);

        var socket = await GetDikidiSocketsAsync(port, selfTest);
        if (socket.Length == 0)
            throw new InvalidOperationException("Видимая вкладка журнала DIKIDI не найдена. Войдите в DIKIDI и откройте журнал; отдельные вкладки для каждой даты не нужны.");

        var results = new List<ScanResult>();
        await using var cdp = new CdpClient(new Uri(socket[0]));
        await cdp.ConnectAsync();
        await cdp.BringToFrontAsync();
        for (var index = 0; index < dates.Count; index++)
        {
            var date = dates[index];
            progress?.Invoke(index + 1, dates.Count, date);
            await SelectDikidiDateViaUiAsync(cdp, date);
            var scan = await CaptureConnectedPageAsync(cdp, maxDetailsPerScan);
            if (GetString(scan.Local, "journal_date") != date || GetBoolean(scan.Local, "journal_date_year_inferred"))
                throw new InvalidOperationException("После чтения DIKIDI дата журнала перестала совпадать с " + date + ". Результат не принят; создание записей заблокировано.");
            results.Add(scan);
        }
        return results;
    }

    internal static async Task<List<ScanResult>> CaptureDikidiDateAsync(int port, bool selfTest, string date, int maxDetailsPerScan) =>
        await CaptureDikidiWindowAsync(port, selfTest, new[] { date }, maxDetailsPerScan);

    private static async Task<string[]> GetDikidiSocketsAsync(int port, bool selfTest)
    {
        using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(5) };
        var json = await http.GetStringAsync($"http://127.0.0.1:{port}/json/list");
        using var document = JsonDocument.Parse(json);
        return document.RootElement.EnumerateArray()
            .Where(x => x.GetProperty("type").GetString() == "page")
            .Where(x => IsDikidiJournalPage(x.GetProperty("url").GetString() ?? "", selfTest))
            .Select(x => x.GetProperty("webSocketDebuggerUrl").GetString())
            .Where(x => !string.IsNullOrWhiteSpace(x))
            .Select(x => x!)
            .ToArray();
    }

    private static async Task<ScanResult> CaptureConnectedPageAsync(CdpClient cdp, int maxDetailsPerScan)
    {
        var firstGrid = await cdp.EvaluateAsync(ExistingRecordsScript);
        var first = await EnrichWithDetailsAsync(cdp, firstGrid, maxDetailsPerScan);
        await Task.Delay(1600);
        var secondGrid = await cdp.EvaluateAsync(ExistingRecordsScript);
        return new ScanResult(first, BuildPublicPage(firstGrid, secondGrid, first, maxDetailsPerScan));
    }

    private static async Task SelectDikidiDateViaUiAsync(CdpClient cdp, string targetDate)
    {
        _ = DateTime.ParseExact(targetDate, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None);
        if (await DikidiDateConfirmedAsync(cdp, targetDate)) return;

        await cdp.BringToFrontAsync();
        await cdp.PressEscapeAsync();
        await Task.Delay(300);
        if (await DikidiDateConfirmedAsync(cdp, targetDate)) return;

        var direct = await cdp.EvaluateAsync(DikidiChooseDateScript(targetDate));
        EnsureDikidiNavigationSafe(direct);
        if (GetBoolean(direct, "clicked") && await WaitForDikidiDateAsync(cdp, targetDate)) return;

        var opened = await cdp.EvaluateAsync(DikidiOpenCalendarScript);
        EnsureDikidiNavigationSafe(opened);
        if (!GetBoolean(opened, "clicked"))
            throw new InvalidOperationException("DIKIDI не показала доступный видимый календарь для даты " + targetDate + ". Записи не считаются полностью прочитанными.");

        var lastReason = "";
        for (var attempt = 0; attempt < 50; attempt++)
        {
            await Task.Delay(200);
            if (await DikidiDateConfirmedAsync(cdp, targetDate)) return;
            JsonElement selected;
            try { selected = await cdp.EvaluateAsync(DikidiChooseDateScript(targetDate)); }
            catch (Exception ex) when (ex is InvalidOperationException or IOException or WebSocketException)
            {
                await Task.Delay(200);
                continue;
            }
            EnsureDikidiNavigationSafe(selected);
            lastReason = GetString(selected, "reason");
            if (GetBoolean(selected, "clicked") && await WaitForDikidiDateAsync(cdp, targetDate)) return;
        }
        throw new InvalidOperationException("Не удалось автоматически выбрать " + targetDate + " в видимом календаре DIKIDI" +
            (lastReason.Length > 0 ? ": " + lastReason : "") + ". Покрытие не подтверждено; перенос заблокирован.");
    }

    private static void EnsureDikidiNavigationSafe(JsonElement state)
    {
        if (GetBoolean(state, "safety_stop"))
            throw new InvalidOperationException("Чтение DIKIDI остановлено: страница изменилась или появилась проверка безопасности. Обход не выполняется.");
    }

    private static async Task<bool> DikidiDateConfirmedAsync(CdpClient cdp, string targetDate)
    {
        try
        {
            var state = await cdp.EvaluateAsync(ExistingRecordsScript);
            return GetString(state, "journal_date") == targetDate && !GetBoolean(state, "journal_date_year_inferred");
        }
        catch (Exception ex) when (ex is InvalidOperationException or IOException or WebSocketException)
        {
            return false;
        }
    }

    private static async Task<bool> WaitForDikidiDateAsync(CdpClient cdp, string targetDate)
    {
        for (var attempt = 0; attempt < 40; attempt++)
        {
            if (await DikidiDateConfirmedAsync(cdp, targetDate)) return true;
            await Task.Delay(200);
        }
        return false;
    }

    private static async Task<JsonElement> EnrichWithDetailsAsync(CdpClient cdp, JsonElement grid, int maxDetailsPerScan)
    {
        var root = JsonNode.Parse(grid.GetRawText())!.AsObject();
        var records = root["records"]!.AsArray();
        var attempted = 0;
        var read = 0;
        var escaped = 0;
        var failed = 0;

        foreach (var item in records)
        {
            if (item is not JsonObject record) continue;
            record["details_read"] = false;
            record["details_status"] = "not_attempted";
            record["details_ambiguous_fields"] = new JsonArray();
            var sourceId = NodeString(record, "source_id");
            if (sourceId.Length == 0)
            {
                record["details_status"] = "no_source_id";
                ApplyReview(record);
                continue;
            }
            if (attempted >= maxDetailsPerScan)
            {
                record["details_status"] = "pilot_limit";
                ApplyReview(record);
                continue;
            }

            attempted++;
            record["details_status"] = "opening";
            await cdp.BringToFrontAsync();
            var found = false;
            var clickDispatched = false;
            var openAttempts = 0;
            var openReason = "";
            JsonElement detail = default;

            // Один повтор открытия разрешён только после подтверждения, что ни одна карточка не видна.
            // Это чтение существующей записи: никаких сохранений или изменений в DIKIDI не выполняется.
            for (var openAttempt = 0; openAttempt < 2 && !found; openAttempt++)
            {
                var opened = await cdp.EvaluateAsync(OpenRecordScript(sourceId));
                openAttempts++;
                openReason = GetString(opened, "reason");
                if (openReason is "captcha" or "unexpected_page")
                    throw new InvalidOperationException("Чтение остановлено: страница изменилась или появилась проверка безопасности.");
                if (!GetBoolean(opened, "opened")) break;
                clickDispatched = true;

                for (var readPoll = 0; readPoll < 40; readPoll++)
                {
                    await Task.Delay(250);
                    detail = await cdp.EvaluateAsync(ReadDetailScript(sourceId));
                    if (GetBoolean(detail, "safety_stop"))
                        throw new InvalidOperationException("Чтение карточки остановлено по проверке безопасности.");
                    if (!GetBoolean(detail, "found")) continue;
                    found = true;
                    break;
                }
                if (found) break;

                var presence = await cdp.EvaluateAsync(DetailPresenceScript);
                if (GetBoolean(presence, "safety_stop"))
                    throw new InvalidOperationException("Чтение карточки остановлено по проверке безопасности.");
                if (GetBoolean(presence, "visible")) break;
                if (openAttempt == 0) await Task.Delay(400);
            }

            record["details_open_attempts"] = openAttempts;
            if (!clickDispatched)
            {
                failed++;
                record["details_status"] = openReason.Length > 0 ? openReason : "open_failed";
                ApplyReview(record);
                continue;
            }

            if (found)
            {
                MergeDetails(record, detail.GetProperty("record"));
                read++;
                record["details_read"] = true;
                record["details_status"] = "read";
            }
            else
            {
                failed++;
                record["details_status"] = openReason.Length > 0 ? openReason : "details_not_found";
            }

            await cdp.BringToFrontAsync();
            await cdp.PressEscapeAsync();
            var closed = false;
            for (var closePoll = 0; closePoll < 20; closePoll++)
            {
                await Task.Delay(200);
                var presence = await cdp.EvaluateAsync(DetailPresenceScript);
                if (GetBoolean(presence, "safety_stop"))
                    throw new InvalidOperationException("Закрытие карточки остановлено по проверке безопасности.");
                if (!GetBoolean(presence, "visible"))
                {
                    closed = true;
                    break;
                }
            }
            if (!closed)
                throw new InvalidOperationException("Карточка не закрылась после Escape в течение 4 секунд. Дальнейшее чтение остановлено.");
            escaped++;
            record["details_escape_completed"] = true;
            ApplyReview(record);
            await Task.Delay(400);
        }

        root["details_attempted"] = attempted;
        root["details_records_read"] = read;
        root["details_escape_completed"] = escaped;
        root["details_failures"] = failed;
        root["details_skipped"] = records.Count - attempted;
        root["details_limit_per_scan"] = maxDetailsPerScan;
        return JsonDocument.Parse(root.ToJsonString()).RootElement.Clone();
    }

    private static void MergeDetails(JsonObject target, JsonElement detail)
    {
        var conflicts = new List<string>();
        foreach (var field in new[] { "client", "phone", "service", "staff" })
        {
            var incoming = GetString(detail, field);
            if (incoming.Length == 0) continue;
            target["details_" + field + "_local_only"] = incoming;
            var existing = NodeString(target, field);
            if (existing.Length == 0)
            {
                target[field] = incoming;
                target[field + "_source"] = "card_details";
            }
            else if (!string.Equals(existing, incoming, StringComparison.OrdinalIgnoreCase) && (field is "client" or "service" or "staff"))
                conflicts.Add(field);
        }

        foreach (var field in new[] { "start", "end" })
        {
            var incoming = GetString(detail, field);
            if (incoming.Length > 0 && NodeString(target, field).Length == 0)
            {
                target[field] = incoming;
                target[field + "_source"] = "card_details";
            }
        }
        if (GetString(detail, "duration_minutes").Length > 0)
            target["duration_minutes"] = GetString(detail, "duration_minutes");

        var incomingDate = GetString(detail, "date");
        if (incomingDate.Length > 0)
        {
            var existingInferred = target["date_year_inferred"]?.GetValue<bool>() == true;
            var incomingInferred = GetBoolean(detail, "date_year_inferred");
            if (NodeString(target, "date").Length == 0 || existingInferred && !incomingInferred)
            {
                target["date"] = incomingDate;
                target["date_year_inferred"] = incomingInferred;
                target["date_source"] = GetString(detail, "date_source");
            }
        }

        var incomingStatus = GetString(detail, "status");
        if (incomingStatus is "canceled" or "noshow" or "done" || NodeString(target, "status").Length == 0)
        {
            target["status"] = incomingStatus;
            target["status_source"] = GetString(detail, "status_source");
        }
        if (GetString(detail, "record_type") == "time_block") target["record_type"] = "time_block";

        target["raw_details_text_local_only"] = GetString(detail, "raw_details_text_local_only");
        if (detail.TryGetProperty("ambiguous_fields", out var ambiguous))
            target["details_ambiguous_fields"] = JsonNode.Parse(ambiguous.GetRawText());
        target["field_conflicts"] = new JsonArray(conflicts.Distinct().Select(x => JsonValue.Create(x)).ToArray());
    }

    private static void ApplyReview(JsonObject record)
    {
        NormalizeInterval(record);
        var reasons = new List<string>();
        var timeBlock = NodeString(record, "record_type") == "time_block";
        var required = timeBlock
            ? new[] { "source_id", "date", "start", "end", "staff" }
            : new[] { "source_id", "date", "start", "end", "service", "staff", "client" };
        foreach (var field in required)
            if (NodeString(record, field).Length == 0) reasons.Add("missing_" + field);
        if (record["date_year_inferred"]?.GetValue<bool>() == true) reasons.Add("date_year_inferred");
        if (record["details_ambiguous_fields"] is JsonArray ambiguous)
            foreach (var item in ambiguous)
            {
                if (item?.GetValue<string>() is not { } field) continue;
                if (field == "duration")
                {
                    if (NodeString(record, "end").Length == 0 && NodeInt(record, "duration_minutes") <= 0)
                        reasons.Add("ambiguous_duration");
                    continue;
                }
                if (NodeString(record, field).Length == 0) reasons.Add("ambiguous_" + field);
            }
        if (record["field_conflicts"] is JsonArray { Count: > 0 }) reasons.Add("field_conflicts");
        var start = NodeString(record, "start");
        var end = NodeString(record, "end");
        if (start.Length > 0 && end.Length > 0 && (ToMinutes(start) < 0 || ToMinutes(end) < 0 || ToMinutes(end) <= ToMinutes(start))) reasons.Add("invalid_interval");
        var distinct = reasons.Distinct().ToArray();
        record["review_reasons"] = new JsonArray(distinct.Select(x => JsonValue.Create(x)).ToArray());
        record["review_required"] = distinct.Length > 0;
    }

    private static void NormalizeInterval(JsonObject record)
    {
        var start = NodeString(record, "start");
        var end = NodeString(record, "end");
        var duration = NodeInt(record, "duration_minutes");
        if (start.Length == 0) return;
        if (end.Length == 0 && duration > 0 && ToMinutes(start) >= 0)
        {
            var total = ToMinutes(start) + duration;
            if (total < 24 * 60)
            {
                record["end"] = $"{total / 60:D2}:{total % 60:D2}";
                record["end_source"] = "merged_start_plus_duration";
            }
        }
        end = NodeString(record, "end");
        if (duration <= 0 && end.Length > 0 && ToMinutes(start) >= 0 && ToMinutes(end) > ToMinutes(start))
            record["duration_minutes"] = ToMinutes(end) - ToMinutes(start);
    }

    private static int NodeInt(JsonObject item, string name)
    {
        if (item[name] is not JsonValue value) return 0;
        if (value.TryGetValue<int>(out var number)) return number;
        return value.TryGetValue<string>(out var text) && int.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out number) ? number : 0;
    }

    private static int ToMinutes(string value)
    {
        if (!TimeSpan.TryParseExact(value, @"hh\:mm", CultureInfo.InvariantCulture, out var time)) return -1;
        return (int)time.TotalMinutes;
    }

    private static string NodeString(JsonObject item, string name) =>
        item[name] is JsonValue value && value.TryGetValue<string>(out var text) ? text ?? "" : "";

    private static JsonElement BuildPublicPage(JsonElement firstGrid, JsonElement secondGrid, JsonElement first, int maxDetailsPerScan)
    {
        var firstRecords = GetRecords(first);
        var firstGridRecords = GetRecords(firstGrid);
        var secondRecords = GetRecords(secondGrid);
        var firstIds = firstRecords.Select(x => GetString(x, "source_id")).Where(x => x.Length > 0).OrderBy(x => x).ToArray();
        var secondIds = secondRecords.Select(x => GetString(x, "source_id")).Where(x => x.Length > 0).OrderBy(x => x).ToArray();
        var firstSignatures = firstGridRecords.Select(RecordSignature).OrderBy(x => x).ToArray();
        var secondSignatures = secondRecords.Select(RecordSignature).OrderBy(x => x).ToArray();
        var duplicateCount = Math.Max(0, GetInt(firstGrid, "data_record_id_nodes_found") - GetRecords(firstGrid).Count);
        var fields = new[] { "date", "start", "end", "client", "phone", "service", "staff", "status" };

        var publicRecords = new JsonArray();
        foreach (var record in firstRecords)
        {
            var sourceId = GetString(record, "source_id");
            var ambiguous = record.TryGetProperty("details_ambiguous_fields", out var ambiguousValues)
                ? JsonNode.Parse(ambiguousValues.GetRawText()) : new JsonArray();
            var reasons = record.TryGetProperty("review_reasons", out var reviewReasons)
                ? JsonNode.Parse(reviewReasons.GetRawText()) : new JsonArray();
            var conflicts = record.TryGetProperty("field_conflicts", out var fieldConflicts)
                ? JsonNode.Parse(fieldConflicts.GetRawText()) : new JsonArray();
            publicRecords.Add(new JsonObject
            {
                ["record_key"] = ShortHash(sourceId.Length > 0 ? sourceId : RecordSignature(record)),
                ["has_source_id"] = sourceId.Length > 0,
                ["record_type"] = GetString(record, "record_type"),
                ["details_read"] = GetBoolean(record, "details_read"),
                ["details_status"] = GetString(record, "details_status"),
                ["details_escape_completed"] = GetBoolean(record, "details_escape_completed"),
                ["date_year_inferred"] = GetBoolean(record, "date_year_inferred"),
                ["review_required"] = GetBoolean(record, "review_required"),
                ["review_reasons"] = reasons,
                ["ambiguous_fields"] = ambiguous,
                ["field_conflicts"] = conflicts,
                ["fields"] = new JsonObject(fields.Select(name => new KeyValuePair<string, JsonNode?>(name, GetString(record, name).Length > 0)).ToArray())
            });
        }

        var coverage = new JsonObject();
        foreach (var field in fields)
            coverage[field] = firstRecords.Count(x => GetString(x, field).Length > 0);

        var obj = new JsonObject
        {
            ["url_without_query_or_fragment"] = GetString(first, "url_without_query_or_fragment"),
            ["journal_date"] = GetString(first, "journal_date"),
            ["journal_date_year_inferred"] = GetBoolean(first, "journal_date_year_inferred"),
            ["record_count"] = firstRecords.Count,
            ["records_with_source_id"] = firstIds.Length,
            ["duplicate_dom_nodes_removed"] = duplicateCount,
            ["details_attempted"] = GetInt(first, "details_attempted"),
            ["details_records_read"] = GetInt(first, "details_records_read"),
            ["details_escape_completed"] = GetInt(first, "details_escape_completed"),
            ["details_failures"] = GetInt(first, "details_failures"),
            ["details_skipped"] = GetInt(first, "details_skipped"),
            ["details_limit_per_scan"] = maxDetailsPerScan,
            ["records_with_inferred_year"] = firstRecords.Count(x => GetBoolean(x, "date_year_inferred")),
            ["records_requiring_review"] = firstRecords.Count(x => GetBoolean(x, "review_required")),
            ["field_coverage"] = coverage,
            ["repeat_scan"] = new JsonObject
            {
                ["record_count"] = secondRecords.Count,
                ["details_reopened"] = false,
                ["normalized_scope"] = "grid_fields_before_card_details",
                ["same_ids"] = firstIds.SequenceEqual(secondIds),
                ["same_normalized_records"] = firstSignatures.SequenceEqual(secondSignatures)
            },
            ["records"] = publicRecords
        };
        return JsonDocument.Parse(obj.ToJsonString()).RootElement.Clone();
    }

    internal static List<JsonElement> GetRecords(JsonElement page) =>
        page.GetProperty("records").EnumerateArray().Select(x => x.Clone()).ToList();

    internal static string GetString(JsonElement item, string name)
    {
        if (!item.TryGetProperty(name, out var value) || value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        return value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : value.ToString();
    }

    internal static bool GetBoolean(JsonElement item, string name) =>
        item.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.True;

    internal static int GetInt(JsonElement item, string name) =>
        item.TryGetProperty(name, out var value) && value.TryGetInt32(out var result) ? result : 0;

    private static string RecordSignature(JsonElement record)
    {
        var fields = new[] { "source_id", "record_type", "date", "start", "end", "client", "phone", "service", "staff", "status" };
        return string.Join("\u001f", fields.Select(x => GetString(record, x)));
    }

    internal static string ShortHash(string value)
    {
        var bytes = SHA256.HashData(Encoding.UTF8.GetBytes("MYCLIO-POC-2026:" + value));
        return Convert.ToHexString(bytes.AsSpan(0, 12)).ToLowerInvariant();
    }

    private static string BuildCsv(List<ScanResult> scans)
    {
        var builder = new StringBuilder();
        builder.AppendLine("source_id,record_type,date,date_year_inferred,start,end,duration_minutes,client,phone,service,staff,status,details_read,review_required,review_reasons,field_conflicts,raw_text_local_only,raw_details_text_local_only");
        foreach (var scan in scans)
        foreach (var record in GetRecords(scan.Local))
        {
            var fields = new[] { "source_id", "record_type", "date", "date_year_inferred", "start", "end", "duration_minutes", "client", "phone", "service", "staff", "status", "details_read", "review_required", "review_reasons", "field_conflicts", "raw_text_local_only", "raw_details_text_local_only" };
            builder.AppendLine(string.Join(",", fields.Select(x => Csv(GetString(record, x)))));
        }
        return builder.ToString();
    }

    private static string Csv(string value) => "\"" + value.Replace("\"", "\"\"") + "\"";

    internal static string FindChrome()
    {
        var overridePath = Environment.GetEnvironmentVariable("MYCLIO_POC_CHROME_PATH");
        if (!string.IsNullOrWhiteSpace(overridePath) && File.Exists(overridePath)) return overridePath;
        var candidates = new List<string>();
        if (OperatingSystem.IsWindows())
        {
            candidates.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Google", "Chrome", "Application", "chrome.exe"));
            candidates.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Google", "Chrome", "Application", "chrome.exe"));
            candidates.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Google", "Chrome", "Application", "chrome.exe"));
        }
        else candidates.AddRange(new[] { "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser" });
        return candidates.FirstOrDefault(File.Exists) ?? throw new FileNotFoundException("Google Chrome не найден.");
    }

    internal static int GetFreePort()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        var port = ((IPEndPoint)listener.LocalEndpoint).Port;
        listener.Stop();
        return port;
    }

    internal static Process StartChrome(string chromePath, int port, string profile, IEnumerable<string> startUrls, bool selfTest)
    {
        var info = new ProcessStartInfo { FileName = chromePath, UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(chromePath) ?? AppContext.BaseDirectory };
        var unixChrome = selfTest ? Environment.GetEnvironmentVariable("MYCLIO_POC_CHROME_UNIX") : null;
        if (OperatingSystem.IsWindows() && !string.IsNullOrWhiteSpace(unixChrome))
        {
            info.ArgumentList.Add("/unix");
            info.ArgumentList.Add(unixChrome);
        }
        foreach (var argument in new[]
        {
            "--remote-debugging-address=127.0.0.1", $"--remote-debugging-port={port}", $"--user-data-dir={profile}",
            "--no-first-run", "--no-default-browser-check", "--disable-session-crashed-bubble", "--disable-features=ChromeWhatsNewUI", "--new-window"
        }) info.ArgumentList.Add(argument);
        if (selfTest)
        {
            info.ArgumentList.Add("--no-sandbox");
            info.ArgumentList.Add("--disable-dev-shm-usage");
            info.ArgumentList.Add("--disable-gpu");
            if (Environment.GetEnvironmentVariable("MYCLIO_POC_HEADLESS") == "1" &&
                Environment.GetEnvironmentVariable("MYCLIO_POC_CHROME_HEADLESS") != "0")
                info.ArgumentList.Add("--headless=new");
        }
        foreach (var startUrl in startUrls) info.ArgumentList.Add(startUrl);
        return Process.Start(info) ?? throw new InvalidOperationException("Не удалось запустить отдельный Chrome.");
    }

    internal static async Task WaitForCdp(int port, TimeSpan timeout)
    {
        using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(2) };
        var started = DateTime.UtcNow;
        while (DateTime.UtcNow - started < timeout)
        {
            try
            {
                using var response = await http.GetAsync($"http://127.0.0.1:{port}/json/version");
                if (response.IsSuccessStatusCode) return;
            }
            catch { }
            await Task.Delay(400);
        }
        throw new TimeoutException("Chrome не открыл локальный диагностический интерфейс.");
    }

    internal static bool IsDikidiJournalPage(string url, bool selfTest)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri)) return false;
        if (!uri.AbsolutePath.Contains("/journal", StringComparison.OrdinalIgnoreCase)) return false;
        var host = uri.Host.ToLowerInvariant().TrimEnd('.');
        var dikidi = uri.Scheme == Uri.UriSchemeHttps && (host == "dikidi.net" || host.EndsWith(".dikidi.net"));
        var loopback = selfTest && uri.Scheme == Uri.UriSchemeHttp && (host is "127.0.0.1" or "localhost");
        return dikidi || loopback;
    }

    internal static bool IsDikidiHost(string url)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri)) return false;
        var host = uri.Host.ToLowerInvariant().TrimEnd('.');
        return uri.Scheme == Uri.UriSchemeHttps && (host == "dikidi.net" || host.EndsWith(".dikidi.net"));
    }

    internal static bool IsLoopbackUrl(string url) =>
        Uri.TryCreate(url, UriKind.Absolute, out var uri) && uri.Scheme == Uri.UriSchemeHttp && (uri.Host is "127.0.0.1" or "localhost");

    internal static void CloseDedicatedChrome(Process? chrome)
    {
        if (chrome is null) return;
        try
        {
            if (!chrome.HasExited)
            {
                chrome.CloseMainWindow();
                if (!chrome.WaitForExit(5000)) chrome.Kill(true);
            }
        }
        catch { }
        finally { chrome.Dispose(); }
    }

    internal static void TryDeleteProfile(string profile)
    {
        for (var attempt = 0; attempt < 6; attempt++)
        {
            try
            {
                if (Directory.Exists(profile)) Directory.Delete(profile, true);
                return;
            }
            catch { Thread.Sleep(500); }
        }
        Console.WriteLine("Внимание: временный профиль не удалился автоматически; в отчёты он не включён.");
    }


    private const string ExistingRecordsScript = """
(() => {
  const compact = value => String(value ?? '').replace(/\s+/g, ' ').trim();
  const visible = element => {
    const style = getComputedStyle(element);
    const rect = element.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  const safePath = () => location.origin + location.pathname.split('/').map(part => /^\d+$/.test(part) ? ':id' : part).join('/');
  const unique = values => [...new Set(values.map(compact).filter(Boolean))];
  const idSetWithin = element => {
    const ids = new Set();
    if (element.hasAttribute && element.hasAttribute('data-record-id')) ids.add(element.getAttribute('data-record-id'));
    element.querySelectorAll('[data-record-id]').forEach(child => ids.add(child.getAttribute('data-record-id')));
    return ids;
  };
  const chooseContainer = node => {
    let best = node;
    let current = node;
    for (let depth = 0; current && depth < 7; depth++, current = current.parentElement) {
      if (idSetWithin(current).size > 1) break;
      const text = compact(current.innerText);
      const bestText = compact(best.innerText);
      if (text.length > bestText.length && text.length < 3000) best = current;
      const className = String(current.className || '');
      if (text && /record|booking|appointment|order|visit|entry|card|journal.*item|event/i.test(className)) {
        best = current;
        break;
      }
    }
    return best;
  };
  const candidates = (container, regex) => {
    const elements = [container, ...container.querySelectorAll('*')];
    return unique(elements.filter(element => {
      if (element !== container && element.children.length > 2) return false;
      const marker = String(element.className || '') + ' ' + String(element.getAttribute('data-field') || '') + ' ' + String(element.getAttribute('name') || '');
      return regex.test(marker) && visible(element);
    }).map(element => element.innerText).filter(text => compact(text).length > 0 && compact(text).length < 300));
  };
  const validDate = (year, month, day) => {
    const value = new Date(Date.UTC(year, month - 1, day));
    if (value.getUTCFullYear() !== year || value.getUTCMonth() !== month - 1 || value.getUTCDate() !== day) return '';
    return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
  };
  const inferYear = (month, day) => {
    const now = new Date();
    const current = now.getFullYear();
    let best = current;
    let distance = Infinity;
    for (let year = current - 1; year <= current + 1; year++) {
      if (!validDate(year, month, day)) continue;
      const candidateDistance = Math.abs(Date.UTC(year, month - 1, day) - Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()));
      if (candidateDistance < distance) { best = year; distance = candidateDistance; }
    }
    return best;
  };
  const parseDate = (text, allowInference = true) => {
    const value = String(text || '');
    const iso = value.match(/\b(\d{4})-(\d{1,2})-(\d{1,2})\b/);
    if (iso) {
      const date = validDate(Number(iso[1]), Number(iso[2]), Number(iso[3]));
      if (date) return { date, inferred: false };
    }
    const full = value.match(/\b(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})\b/);
    if (full) {
      const date = validDate(Number(full[3]), Number(full[2]), Number(full[1]));
      if (date) return { date, inferred: false };
    }
    const months = { января: 1, февраля: 2, марта: 3, апреля: 4, мая: 5, июня: 6, июля: 7, августа: 8, сентября: 9, октября: 10, ноября: 11, декабря: 12 };
    const russian = value.toLowerCase().match(/(?:^|\D)(\d{1,2})\s+(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)(?:\s+(\d{4}))?/i);
    if (!russian) return { date: '', inferred: false };
    const day = Number(russian[1]);
    const month = months[russian[2]];
    if (russian[3]) {
      const date = validDate(Number(russian[3]), month, day);
      return { date, inferred: false };
    }
    if (!allowInference) return { date: '', inferred: false };
    return { date: validDate(inferYear(month, day), month, day), inferred: true };
  };
  const resolveDate = (node, container, raw, journalDate) => {
    const journalNode = document.querySelector('.journal458-calendar-date');
    const technical = [node, container, journalNode];
    let parent = journalNode?.parentElement;
    for (let depth = 0; parent && depth < 4; depth++, parent = parent.parentElement) technical.push(parent);
    for (const element of technical.filter(Boolean)) {
      for (const attribute of ['data-date', 'datetime', 'data-day', 'title', 'aria-label']) {
        const parsed = parseDate(element.getAttribute(attribute) || '', false);
        if (parsed.date) return { ...parsed, source: 'technical_attribute' };
      }
    }
    for (const [text, source] of [[raw, 'record_text'], [journalDate, 'journal_text']]) {
      const explicit = parseDate(text, false);
      if (explicit.date) return { ...explicit, source };
    }
    for (const [text, source] of [[raw, 'record_text'], [journalDate, 'journal_text']]) {
      const inferred = parseDate(text, true);
      if (inferred.date) return { ...inferred, source };
    }
    return { date: '', inferred: false, source: '' };
  };
  const parsePhone = text => {
    const match = String(text || '').match(/(?:\+7|8)[\s(]*\d{3}[\s)\-]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}/);
    return match ? match[0] : '';
  };
  const addMinutes = (time, minutes) => {
    const parts = time.split(':').map(Number);
    const total = parts[0] * 60 + parts[1] + minutes;
    return `${String(Math.floor(total / 60) % 24).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;
  };
  const parseDuration = text => {
    const value = String(text || '').toLowerCase();
    const hours = value.match(/(\d{1,3})\s*(?:час(?:а|ов)?|ч|h)(?=$|\s|[,.;])/i);
    const minutes = value.match(/(\d{1,3})\s*(?:мин(?:уты|ута|ут)?|м|min)(?=$|\s|[,.;])/i);
    return (hours ? Number(hours[1]) * 60 : 0) + (minutes ? Number(minutes[1]) : 0);
  };
  const extract = (node, container) => {
    const raw = String(container.innerText || '').split('\n').map(line => compact(line)).filter(Boolean)
      .filter(line => !/₽|руб\.?|оплат|стоимость|цена|баланс|личный коммент|заметк/i.test(line)).join('\n');
    const lines = raw.split('\n').filter(Boolean);
    const timeLine = lines[0] || '';
    const journalDate = compact(document.querySelector('.journal458-calendar-date')?.innerText || '');
    const times = unique(timeLine.match(/(?:[01]\d|2[0-3]):[0-5]\d/g) || []);
    const durationMinutes = parseDuration(timeLine);
    const clientCandidates = candidates(container, /client|customer|visitor|клиент/i);
    const serviceCandidates = candidates(container, /service|usluga|услуг/i);
    const staffCandidates = candidates(container, /staff|master|specialist|employee|мастер|сотрудник/i);
    const service = serviceCandidates[0] || '';
    let client = clientCandidates[0] || '';
    let clientSource = client ? 'grid_marked_element' : '';
    if (!client && service) {
      const serviceIndex = lines.findIndex(line => line === service);
      const possibleClient = serviceIndex > 0 ? lines[serviceIndex - 1] : '';
      if (possibleClient.length > 1 && possibleClient.length < 120 && /^[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё\s.'-]*$/.test(possibleClient)) {
        client = possibleClient;
        clientSource = 'grid_line_before_service';
      }
    }
    const statusLines = unique([timeLine, ...lines.filter(line => /^(?:отменена|отменён|не\s*приш|неяв|заверш|выполн)/i.test(line))]);
    const statusText = statusLines.join('\n');
    const status = /отмен/i.test(statusText) ? 'canceled' : (/не\s*приш|неяв/i.test(statusText) ? 'noshow' : (/заверш|выполн/i.test(statusText) ? 'done' : 'planned'));
    const resolvedDate = resolveDate(node, container, raw, journalDate);
    const sourceClass = String(node.className || '').slice(0, 300);
    const recordType = /(?:^|\s)reservation(?:\s|$)/i.test(sourceClass) ? 'time_block' : 'booking';
    let end = times[1] || '';
    let endSource = end ? 'grid_interval' : '';
    if (!end && times[0] && durationMinutes > 0) {
      end = addMinutes(times[0], durationMinutes);
      endSource = 'grid_duration';
    }
    const record = {
      source_id: compact(node.getAttribute('data-record-id')),
      record_type: recordType,
      date: resolvedDate.date,
      date_year_inferred: resolvedDate.inferred,
      date_source: resolvedDate.source,
      start: times[0] || '',
      start_source: times[0] ? 'grid_interval' : '',
      end,
      end_source: endSource,
      duration_minutes: durationMinutes > 0 ? durationMinutes : 0,
      client,
      client_source: clientSource,
      phone: parsePhone(raw),
      service,
      service_source: service ? 'grid_marked_element' : '',
      staff: staffCandidates[0] || '',
      staff_source: staffCandidates[0] ? 'grid_marked_element' : '',
      status,
      status_source: status === 'planned' ? 'grid_no_terminal_status' : 'grid_explicit_text',
      raw_text_local_only: raw,
      journal_date_text_local_only: journalDate,
      source_tag: node.tagName.toLowerCase(),
      source_class: sourceClass,
      container_class: String(container.className || '').slice(0, 300),
      client_candidates_local_only: clientCandidates.slice(0, 5),
      service_candidates_local_only: serviceCandidates.slice(0, 5),
      staff_candidates_local_only: staffCandidates.slice(0, 5)
    };
    const complete = record.source_id && record.date && record.start && record.end && record.staff && (recordType === 'time_block' || record.service && record.client);
    record.review_required = !complete || record.date_year_inferred;
    return record;
  };
  const byId = new Map();
  const nodes = Array.from(document.querySelectorAll('[data-record-id]')).filter(visible)
    .filter(node => compact(node.getAttribute('data-record-id')));
  for (const node of nodes) {
    const record = extract(node, chooseContainer(node));
    const key = record.source_id;
    const previous = byId.get(key);
    const score = item => ['date','start','end','client','service','staff'].filter(field => item[field]).length * 1000 + item.raw_text_local_only.length;
    if (!previous || score(record) > score(previous)) byId.set(key, record);
  }
  const journalNode = document.querySelector('.journal458-calendar-date');
  const journalText = compact(journalNode?.innerText || '');
  const journalResolved = resolveDate(journalNode || document.body, journalNode || document.body, '', journalText);
  return {
    url_without_query_or_fragment: safePath(),
    scanned_at_utc: new Date().toISOString(),
    journal_date: journalResolved.date,
    journal_date_year_inferred: journalResolved.inferred,
    journal_date_source: journalResolved.source,
    journal_date_text_local_only: journalText,
    data_record_id_nodes_found: nodes.length,
    records: [...byId.values()].sort((a, b) => a.source_id.localeCompare(b.source_id))
  };
})()
""";

    private const string DikidiOpenCalendarScript = """
(() => {
  const visible = element => {
    if (!element) return false;
    const style = getComputedStyle(element), rect = element.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  if (!location.pathname.toLowerCase().includes('/journal') || document.querySelector('iframe[src*="captcha" i],[class*="captcha" i],[id*="captcha" i]'))
    return { clicked: false, safety_stop: true };
  const picker = Array.from(document.querySelectorAll('#ui-datepicker-div,.ui-datepicker,[class*="datepicker" i],[class*="date-picker" i],[class*="calendar-popup" i],[class*="calendar-drop" i],[role="dialog"],dialog[open]'))
    .filter(visible).find(element => !element.closest('#record-dialog,#journal-create-form') && element.id !== 'record-dialog' && element.id !== 'journal-create-form');
  if (picker) return { clicked: true, already_open: true, safety_stop: false };
  const button = Array.from(document.querySelectorAll('.journal458-calendar-date,button,[role="button"],a'))
    .filter(visible).find(element => element.matches('.journal458-calendar-date') || /^(?:дата|календарь|выбрать дату)$/i.test(String(element.innerText || element.textContent || '').replace(/\s+/g, ' ').trim()));
  if (!button) return { clicked: false, safety_stop: false, reason: 'Кнопка даты журнала не найдена' };
  if (button.matches('button[type="submit"],input[type="submit"]')) return { clicked: false, safety_stop: false, reason: 'Небезопасная кнопка календаря' };
  button.click();
  return { clicked: true, already_open: false, safety_stop: false };
})()
""";

    private static string DikidiChooseDateScript(string targetDate) => $$"""
(() => {
  const wanted = {{JsonSerializer.Serialize(targetDate)}};
  const wantedParts = wanted.split('-').map(Number), wantedYear = wantedParts[0], wantedMonth = wantedParts[1], wantedDay = wantedParts[2];
  const compact = value => String(value ?? '').replace(/\s+/g, ' ').trim();
  const visible = element => {
    if (!element) return false;
    const style = getComputedStyle(element), rect = element.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  if (!location.pathname.toLowerCase().includes('/journal') || document.querySelector('iframe[src*="captcha" i],[class*="captcha" i],[id*="captcha" i]'))
    return { clicked: false, safety_stop: true };
  const excluded = element => !!element.closest('[data-record-id],#record-dialog,#journal-create-form') || element.matches('#record-dialog,#journal-create-form');
  const safeTarget = element => {
    if (!element || excluded(element)) return null;
    const target = element.closest('button,a,[role="button"],[role="option"],td,li') || element;
    if (!visible(target) || excluded(target) || target.matches('button[type="submit"],input[type="submit"],input[type="image"]')) return null;
    return target;
  };
  const normalizedDate = value => {
    const text = compact(value);
    if (/^\d{4}-\d{2}-\d{2}(?:$|T)/.test(text)) return text.slice(0, 10);
    const dots = text.match(/^(\d{2})\.(\d{2})\.(\d{4})$/);
    return dots ? dots[3] + '-' + dots[2] + '-' + dots[1] : '';
  };
  const nodes = Array.from(document.querySelectorAll('[data-date],[data-day],[datetime],[data-value],[aria-label],[title]')).filter(visible);
  for (const node of nodes) {
    if (excluded(node)) continue;
    const values = ['data-date', 'data-day', 'datetime', 'data-value', 'aria-label', 'title'].map(name => normalizedDate(node.getAttribute(name)));
    if (!values.includes(wanted)) continue;
    const target = safeTarget(node);
    if (!target) continue;
    target.click();
    return { clicked: true, action: 'exact_date', safety_stop: false };
  }

  const roots = Array.from(document.querySelectorAll('#ui-datepicker-div,.ui-datepicker,[class*="datepicker" i],[class*="date-picker" i],[class*="calendar-popup" i],[class*="calendar-drop" i],[role="dialog"],dialog[open]'))
    .filter(visible).filter(element => !excluded(element));
  const controls = roots.flatMap(root => [root, ...root.querySelectorAll('*')]).filter(visible);
  const nativeInput = controls.find(element => element.matches('input[type="date"]'));
  if (nativeInput) {
    nativeInput.value = wanted;
    nativeInput.dispatchEvent(new Event('input', { bubbles: true }));
    nativeInput.dispatchEvent(new Event('change', { bubbles: true }));
    const apply = controls.find(element => element.matches('button,[role="button"]') && /^(?:выбрать|применить|ок|готово)$/i.test(compact(element.innerText || element.textContent)) && !element.disabled);
    if (apply) apply.click();
    return { clicked: true, action: 'native_date_input', safety_stop: false };
  }

  const selects = controls.filter(element => element.tagName === 'SELECT');
  const year = selects.find(select => Array.from(select.options).some(option => compact(option.value) === String(wantedYear) || compact(option.textContent) === String(wantedYear)));
  if (year) {
    const option = Array.from(year.options).find(item => compact(item.value) === String(wantedYear) || compact(item.textContent) === String(wantedYear));
    if (year.value !== option.value) {
      year.value = option.value;
      year.dispatchEvent(new Event('change', { bubbles: true }));
      return { clicked: true, action: 'year', safety_stop: false };
    }
  }
  const months = ['январь','февраль','март','апрель','май','июнь','июль','август','сентябрь','октябрь','ноябрь','декабрь'];
  const month = selects.find(select => {
    if (select === year) return false;
    const options = Array.from(select.options);
    return options.length >= 12 && options.some(option => months.some((name, index) => index === wantedMonth - 1 && compact(option.textContent).toLowerCase().startsWith(name))) ||
      options.length >= 12 && options.every(option => /^\d{1,2}$/.test(compact(option.value)));
  });
  if (month) {
    const options = Array.from(month.options);
    const numeric = options.every(option => /^\d{1,2}$/.test(compact(option.value)));
    const zeroBased = numeric && options.some(option => compact(option.value) === '0');
    const option = options.find(item => compact(item.textContent).toLowerCase().startsWith(months[wantedMonth - 1])) ||
      options.find(item => compact(item.value) === String(zeroBased ? wantedMonth - 1 : wantedMonth)) ||
      options.find(item => compact(item.textContent) === String(wantedMonth));
    if (option && month.value !== option.value) {
      month.value = option.value;
      month.dispatchEvent(new Event('change', { bubbles: true }));
      return { clicked: true, action: 'month', safety_stop: false };
    }
  }

  for (const root of roots) {
    const cell = Array.from(root.querySelectorAll('.ui-datepicker-calendar td')).find(td => {
      if (td.classList.contains('ui-datepicker-other-month') || td.classList.contains('ui-datepicker-unselectable')) return false;
      const link = td.querySelector('a,button,[role="button"]');
      return link && compact(link.textContent) === String(wantedDay);
    });
    const target = safeTarget(cell?.querySelector('a,button,[role="button"]') || cell);
    if (target) {
      target.click();
      return { clicked: true, action: 'calendar_day', safety_stop: false };
    }
  }

  const title = compact(roots.map(root => root.querySelector('.ui-datepicker-title,[class*="month" i],[class*="title" i]')?.textContent || '').join(' ')).toLowerCase();
  const monthIndex = months.findIndex(name => title.includes(name));
  const yearMatch = title.match(/\b(20\d{2}|19\d{2})\b/);
  if (monthIndex >= 0 && yearMatch) {
    const displayed = Number(yearMatch[1]) * 12 + monthIndex + 1, desired = wantedYear * 12 + wantedMonth;
    if (displayed !== desired) {
      const backwards = desired < displayed;
      const nav = controls.find(element => {
        const marker = (String(element.className || '') + ' ' + String(element.getAttribute('aria-label') || '') + ' ' + compact(element.textContent)).toLowerCase();
        return element.matches('a,button,[role="button"]') && (backwards
          ? /prev|previous|назад|предыдущ|‹|←/.test(marker)
          : /next|следующ|впер[ёе]д|›|→/.test(marker));
      });
      if (nav) {
        nav.click();
        return { clicked: true, action: backwards ? 'previous_month' : 'next_month', safety_stop: false };
      }
    }
  }
  return { clicked: false, safety_stop: false, reason: roots.length ? 'Нужная дата не найдена в открытом календаре' : 'Календарь ещё не открылся' };
})()
""";

    private static string OpenRecordScript(string sourceId) =>
        OpenRecordScriptTemplate.Replace("__SOURCE_ID__", JsonSerializer.Serialize(sourceId), StringComparison.Ordinal);

    private static string ReadDetailScript(string sourceId) =>
        ReadDetailScriptTemplate.Replace("__SOURCE_ID__", JsonSerializer.Serialize(sourceId), StringComparison.Ordinal);

    private const string OpenRecordScriptTemplate = """
(() => {
  const wantedId = __SOURCE_ID__;
  const compact = value => String(value ?? '').replace(/\s+/g, ' ').trim();
  const visible = element => {
    const style = getComputedStyle(element);
    const rect = element.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  if (!location.pathname.toLowerCase().includes('/journal')) return { opened: false, reason: 'unexpected_page' };
  if (document.querySelector('iframe[src*="captcha" i], [class*="captcha" i], [id*="captcha" i]')) return { opened: false, reason: 'captcha' };
  const nodes = Array.from(document.querySelectorAll('[data-record-id]'))
    .filter(node => compact(node.getAttribute('data-record-id')) === wantedId && visible(node))
    .filter(node => !node.closest('[role="dialog"], [aria-modal="true"], dialog[open]'));
  if (!nodes.length) return { opened: false, reason: 'record_not_visible' };
  const score = node => {
    const marker = String(node.className || '');
    return (/journal\d*-record|booking|appointment/i.test(marker) ? 4 : 0) + (/record|card/i.test(marker) ? 2 : 0) + (node.children.length > 0 ? 1 : 0);
  };
  nodes.sort((a, b) => score(b) - score(a));
  const node = nodes[0];
  if (node.matches('a[href], button[type="submit"], input[type="submit"], input[type="image"]') || (node.matches('button') && node.closest('form')))
    return { opened: false, reason: 'unsafe_click_target' };
  node.click();
  return { opened: true, reason: '' };
})()
""";

    private const string DetailPresenceScript = """
(() => {
  const visible = element => {
    const style = getComputedStyle(element);
    const rect = element.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  const safety = !location.pathname.toLowerCase().includes('/journal') || !!document.querySelector('iframe[src*="captcha" i], [class*="captcha" i], [id*="captcha" i]');
  if (safety) return { visible: false, safety_stop: true };
  const selector = '[role="dialog"], [aria-modal="true"], dialog[open], .modal, .modal-dialog, .modal-content, .popup, .pop-up, .dialog, .dialog-content, .ui-dialog, .fancybox-wrap, #colorbox, .jbox, .ant-modal, .el-dialog, .drawer, [class*="record"][class*="detail"], [class*="record"][class*="edit"], [id*="record"][id*="edit"]';
  const candidates = Array.from(document.querySelectorAll(selector)).filter(visible).filter(element => {
    const text = String(element.innerText || '').replace(/\s+/g, ' ').trim();
    return text.length > 0 && text.length < 20000 && /клиент|мастер|сотрудник|специалист|услуг|телефон|дата|запись|client|customer|staff|master|service|phone|date|appointment/i.test(text + ' ' + String(element.className || ''));
  });
  return { visible: candidates.length > 0, safety_stop: false };
})()
""";

    private const string ReadDetailScriptTemplate = """
(() => {
  const wantedId = __SOURCE_ID__;
  const compact = value => String(value ?? '').replace(/\s+/g, ' ').trim();
  const unique = values => [...new Set(values.map(compact).filter(Boolean))];
  const visible = element => {
    const style = getComputedStyle(element);
    const rect = element.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  if (!location.pathname.toLowerCase().includes('/journal') || document.querySelector('iframe[src*="captcha" i], [class*="captcha" i], [id*="captcha" i]'))
    return { found: false, safety_stop: true };
  const selector = '[role="dialog"], [aria-modal="true"], dialog[open], .modal, .modal-dialog, .modal-content, .popup, .pop-up, .dialog, .dialog-content, .ui-dialog, .fancybox-wrap, #colorbox, .jbox, .ant-modal, .el-dialog, .drawer, [class*="record"][class*="detail"], [class*="record"][class*="edit"], [id*="record"][id*="edit"]';
  const idSet = element => {
    const ids = new Set();
    if (element.hasAttribute('data-record-id')) ids.add(compact(element.getAttribute('data-record-id')));
    element.querySelectorAll('[data-record-id]').forEach(node => ids.add(compact(node.getAttribute('data-record-id'))));
    return ids;
  };
  const candidates = Array.from(document.querySelectorAll(selector)).filter(visible).filter(element => {
    const text = compact(element.innerText);
    if (!text || text.length >= 20000) return false;
    const ids = idSet(element);
    if (ids.size > 0 && !ids.has(wantedId)) return false;
    return /клиент|мастер|сотрудник|специалист|услуг|телефон|дата|запись|client|customer|staff|master|service|phone|date|appointment/i.test(text + ' ' + String(element.className || ''));
  }).map(element => {
    const text = compact(element.innerText);
    const marker = String(element.className || '') + ' ' + String(element.id || '');
    let score = /modal|dialog|popup|fancybox|colorbox|drawer|jbox/i.test(marker) ? 4 : 1;
    if (idSet(element).has(wantedId)) score += 5;
    score += Math.min(5, (text.match(/клиент|мастер|сотрудник|специалист|услуг|телефон|дата|client|customer|staff|master|service|phone|date/gi) || []).length);
    return { element, score, length: text.length };
  }).sort((a, b) => b.score - a.score || a.length - b.length);
  if (!candidates.length) return { found: false, safety_stop: false };
  const dialog = candidates[0].element;
  const raw = String(dialog.innerText || '').split('\n').map(line => compact(line)).filter(Boolean)
    .filter(line => !/₽|руб\.?|оплат|стоимость|цена|баланс|личный коммент|заметк|пароль|password/i.test(line)).join('\n');
  const valueOf = element => {
    if (element.matches('input[type="hidden"], input[type="password"], [type="password"]')) return '';
    if (element.matches('select')) return compact(Array.from(element.selectedOptions || []).map(option => option.textContent).join(' '));
    if (element.matches('input, textarea')) return compact(element.value);
    return compact(element.innerText || element.textContent);
  };
  const patterns = {
    client: /client|customer|visitor|клиент|посетит/i,
    staff: /staff|master|specialist|employee|мастер|сотрудник|специалист/i,
    service: /service|usluga|услуг/i,
    phone: /phone|telephone|mobile|(^|[^a-z])tel([^a-z]|$)|телефон|мобиль/i,
    time: /(^|[^a-z])time([^a-z]|$)|время/i,
    duration: /duration|длительность/i
  };
  const labelPatterns = {
    client: /^(?:клиент|посетитель|client|customer)\s*[:\-]?\s*(.*)$/i,
    staff: /^(?:мастер|сотрудник|специалист|staff|master|specialist|employee)\s*[:\-]?\s*(.*)$/i,
    service: /^(?:услуга|услуги|service|services)\s*[:\-]?\s*(.*)$/i,
    phone: /^(?:телефон|мобильный|phone|telephone|mobile)\s*[:\-]?\s*(.*)$/i,
    time: /^(?:время|time)\s*[:\-]?\s*(.*)$/i,
    duration: /^(?:длительность|duration)\s*[:\-]?\s*(.*)$/i
  };
  const cleanValue = (field, value) => {
    let result = compact(value);
    if (!result || result.length > 300) return '';
    result = compact(result.replace(labelPatterns[field], '$1'));
    if (!result || labelPatterns[field].test(result) && !compact(result.replace(labelPatterns[field], '$1'))) return '';
    if (/(?:клиент|мастер|сотрудник|услуга|телефон|дата|client|staff|service|phone|date)\s*:/i.test(result) && !labelPatterns[field].test(result)) return '';
    if (/^i$/i.test(result) || /история\s+(?:записей|изменений)/i.test(result) || /^history$/i.test(result)) return '';
    return result;
  };
  const elements = [dialog, ...dialog.querySelectorAll('*')].filter(visible).slice(0, 5000);
  const labelled = field => {
    const values = [];
    for (const element of elements) {
      const direct = compact(Array.from(element.childNodes || []).filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent).join(' '));
      const own = element.tagName === 'LABEL' ? valueOf(element) : direct;
      if (!own || !labelPatterns[field].test(own)) continue;
      if (element.tagName === 'LABEL' && element.htmlFor) {
        const control = Array.from(dialog.querySelectorAll('input, select, textarea')).find(node => node.id === element.htmlFor);
        const controlValue = control ? cleanValue(field, valueOf(control)) : '';
        if (controlValue) values.push(controlValue);
      }
      const inline = cleanValue(field, own);
      if (inline) values.push(inline);
      const next = element.nextElementSibling;
      if (next) {
        const nextValue = cleanValue(field, valueOf(next));
        if (nextValue) values.push(nextValue);
      }
      const whole = cleanValue(field, valueOf(element));
      if (whole) values.push(whole);
      const parent = element.parentElement;
      if (parent && parent !== dialog) {
        const parentText = compact(valueOf(parent));
        if (parentText.length < 300 && parentText.startsWith(own)) {
          const parentValue = cleanValue(field, parentText.slice(own.length));
          if (parentValue) values.push(parentValue);
        }
      }
    }
    return unique(values);
  };
  const marked = field => {
    const values = [];
    for (const element of elements) {
      if (element !== dialog && element.children.length > 3 && !element.matches('input, select, textarea')) continue;
      const linkedLabel = element.id ? Array.from(dialog.querySelectorAll('label')).find(label => label.htmlFor === element.id) : null;
      const marker = [element.className, element.id, element.getAttribute('name'), element.getAttribute('data-field'), element.getAttribute('aria-label'), element.getAttribute('placeholder'), linkedLabel?.innerText].map(compact).join(' ');
      if (!patterns[field].test(marker)) continue;
      const value = cleanValue(field, valueOf(element));
      if (value) values.push(value);
    }
    return unique(values);
  };
  const ambiguous = new Set();
  const choose = field => {
    const labelledValues = labelled(field);
    if (labelledValues.length === 1) return labelledValues[0];
    if (labelledValues.length > 1) { ambiguous.add(field); return ''; }
    const markedValues = marked(field);
    if (markedValues.length === 1) return markedValues[0];
    if (markedValues.length > 1) ambiguous.add(field);
    return markedValues[0] || '';
  };
  const cleanService = value => {
    let result = compact(value);
    const suffix = /\s+\d{1,3}\s*(?:час(?:а|ов)?|ч|мин(?:уты|ута|ут)?|м|h|min)(?:\s+\d{1,2}\s*%)?\s*$/i;
    while (suffix.test(result)) result = compact(result.replace(suffix, ''));
    return compact(result.replace(/\s+\d{1,2}\s*%\s*$/i, ''));
  };
  const client = choose('client');
  const staff = choose('staff');
  const service = cleanService(choose('service'));
  const parsePhones = text => unique(String(text || '').match(/(?:\+7|8)[\s(]*\d{3}[\s)\-]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}/g) || []);
  const phoneValues = unique([choose('phone'), ...parsePhones(raw)].flatMap(parsePhones));
  if (phoneValues.length > 1) ambiguous.add('phone');
  const phone = phoneValues.length === 1 ? phoneValues[0] : '';
  const validDate = (year, month, day) => {
    const value = new Date(Date.UTC(year, month - 1, day));
    if (value.getUTCFullYear() !== year || value.getUTCMonth() !== month - 1 || value.getUTCDate() !== day) return '';
    return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
  };
  const inferYear = (month, day) => {
    const now = new Date();
    const current = now.getFullYear();
    let best = current;
    let distance = Infinity;
    for (let year = current - 1; year <= current + 1; year++) {
      if (!validDate(year, month, day)) continue;
      const candidateDistance = Math.abs(Date.UTC(year, month - 1, day) - Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()));
      if (candidateDistance < distance) { best = year; distance = candidateDistance; }
    }
    return best;
  };
  const parseDate = (text, allowInference = true) => {
    const value = String(text || '');
    const iso = value.match(/\b(\d{4})-(\d{1,2})-(\d{1,2})\b/);
    if (iso) {
      const date = validDate(Number(iso[1]), Number(iso[2]), Number(iso[3]));
      if (date) return { date, inferred: false };
    }
    const full = value.match(/\b(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})\b/);
    if (full) {
      const date = validDate(Number(full[3]), Number(full[2]), Number(full[1]));
      if (date) return { date, inferred: false };
    }
    const months = { января: 1, февраля: 2, марта: 3, апреля: 4, мая: 5, июня: 6, июля: 7, августа: 8, сентября: 9, октября: 10, ноября: 11, декабря: 12 };
    const russian = value.toLowerCase().match(/(?:^|\D)(\d{1,2})\s+(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)(?:\s+(\d{4}))?/i);
    if (!russian) return { date: '', inferred: false };
    const day = Number(russian[1]);
    const month = months[russian[2]];
    if (russian[3]) return { date: validDate(Number(russian[3]), month, day), inferred: false };
    if (!allowInference) return { date: '', inferred: false };
    return { date: validDate(inferYear(month, day), month, day), inferred: true };
  };
  const resolveDate = () => {
    const journal = document.querySelector('.journal458-calendar-date');
    const technical = [dialog, journal, ...dialog.querySelectorAll('[data-date], [datetime], [data-day], [title], [aria-label]')];
    for (const element of technical.filter(Boolean)) {
      for (const attribute of ['data-date', 'datetime', 'data-day', 'title', 'aria-label']) {
        const parsed = parseDate(element.getAttribute(attribute) || '', false);
        if (parsed.date) return { ...parsed, source: 'detail_technical_attribute' };
      }
    }
    for (const [text, source] of [[raw, 'detail_text'], [compact(journal?.innerText), 'journal_text']]) {
      const explicit = parseDate(text, false);
      if (explicit.date) return { ...explicit, source };
    }
    for (const [text, source] of [[raw, 'detail_text'], [compact(journal?.innerText), 'journal_text']]) {
      const inferred = parseDate(text, true);
      if (inferred.date) return { ...inferred, source };
    }
    return { date: '', inferred: false, source: '' };
  };
  const resolvedDate = resolveDate();
  const mainRaw = raw.split(/\n(?=Остаток доступного времени|Добавлена |История изменений)/i)[0];
  const timeValue = choose('time');
  const labelledTimes = unique(String(timeValue).match(/(?:[01]\d|2[0-3]):[0-5]\d/g) || []);
  const mainTimes = unique(mainRaw.match(/(?:[01]\d|2[0-3]):[0-5]\d/g) || []);
  const start = labelledTimes[0] || mainTimes[0] || '';
  const parseDuration = text => {
    const value = String(text || '').toLowerCase();
    const hours = value.match(/(\d{1,3})\s*(?:час(?:а|ов)?|ч|h)(?=$|\s|[,.;])/i);
    const minutes = value.match(/(\d{1,3})\s*(?:мин(?:уты|ута|ут)?|м|min)(?=$|\s|[,.;])/i);
    return (hours ? Number(hours[1]) * 60 : 0) + (minutes ? Number(minutes[1]) : 0);
  };
  const durationValue = choose('duration');
  const durationMinutes = parseDuration(durationValue) || parseDuration(mainRaw);
  const addMinutes = (time, minutes) => {
    const parts = time.split(':').map(Number);
    const total = parts[0] * 60 + parts[1] + minutes;
    return `${String(Math.floor(total / 60) % 24).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;
  };
  let end = labelledTimes[1] || '';
  let endSource = end ? 'card_labelled_interval' : '';
  if (!end && start && durationMinutes > 0) {
    end = addMinutes(start, durationMinutes);
    endSource = 'card_duration';
  }
  const selectedStatus = elements.find(element => {
    const text = compact(valueOf(element));
    if (!/^(?:отменена|отменён|не\s*приш[ёе]л|неявка|приш[ёе]л|завершена|выполнена)$/i.test(text)) return false;
    return element.getAttribute('aria-pressed') === 'true' || element.getAttribute('aria-checked') === 'true' || element.matches('input:checked') || /(?:^|\s)(?:active|selected|checked)(?:\s|$)/i.test(String(element.className || ''));
  });
  const selectedStatusText = selectedStatus ? compact(valueOf(selectedStatus)) : '';
  const status = /отмен/i.test(selectedStatusText) ? 'canceled' : (/не\s*приш|неяв/i.test(selectedStatusText) ? 'noshow' : (/приш[ёе]л|заверш|выполн/i.test(selectedStatusText) ? 'done' : 'planned'));
  const statusSource = selectedStatus ? 'card_selected_terminal_status' : 'card_no_selected_terminal_status';
  const recordType = /Занять время/i.test(mainRaw) && !service ? 'time_block' : 'booking';
  return {
    found: true,
    safety_stop: false,
    record: {
      source_id: wantedId,
      record_type: recordType,
      date: resolvedDate.date,
      date_year_inferred: resolvedDate.inferred,
      date_source: resolvedDate.source,
      start,
      end,
      end_source: endSource,
      duration_minutes: durationMinutes,
      client,
      phone,
      service,
      staff,
      status,
      status_source: statusSource,
      ambiguous_fields: [...ambiguous].sort(),
      raw_details_text_local_only: raw.slice(0, 12000)
    }
  };
})()
""";
}

internal sealed class CdpClient : IAsyncDisposable
{
    private readonly Uri _endpoint;
    private readonly ClientWebSocket _socket = new();
    private int _nextId;

    public CdpClient(Uri endpoint) => _endpoint = endpoint;

    public async Task ConnectAsync()
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        await _socket.ConnectAsync(_endpoint, timeout.Token);
    }

    public async Task<JsonElement> EvaluateAsync(string expression)
    {
        var result = await SendAsync("Runtime.evaluate", new JsonObject
        {
            ["expression"] = expression,
            ["returnByValue"] = true,
            ["awaitPromise"] = false,
            ["userGesture"] = false
        });
        if (result.TryGetProperty("exceptionDetails", out var exception))
            throw new InvalidOperationException("Ошибка JavaScript: " + exception.GetProperty("text").GetString());
        return result.GetProperty("result").GetProperty("value");
    }

    public async Task NavigateAsync(string url)
    {
        await SendAsync("Page.navigate", new JsonObject { ["url"] = url });
    }

    public async Task AddScriptToEvaluateOnNewDocumentAsync(string source)
    {
        await SendAsync("Page.addScriptToEvaluateOnNewDocument", new JsonObject { ["source"] = source });
    }

    public async Task SetViewportAsync(int width, int height)
    {
        await SendAsync("Emulation.setDeviceMetricsOverride", new JsonObject
        {
            ["width"] = width,
            ["height"] = height,
            ["deviceScaleFactor"] = 1,
            ["mobile"] = false
        });
    }

    public async Task<byte[]> CaptureScreenshotAsync()
    {
        var result = await SendAsync("Page.captureScreenshot", new JsonObject
        {
            ["format"] = "png",
            ["captureBeyondViewport"] = false
        });
        return Convert.FromBase64String(result.GetProperty("data").GetString() ?? "");
    }

    public async Task BringToFrontAsync()
    {
        await SendAsync("Page.bringToFront", new JsonObject());
    }

    public async Task PressEscapeAsync()
    {
        await SendAsync("Input.dispatchKeyEvent", new JsonObject
        {
            ["type"] = "keyDown",
            ["key"] = "Escape",
            ["code"] = "Escape",
            ["windowsVirtualKeyCode"] = 27,
            ["nativeVirtualKeyCode"] = 27
        });
        await SendAsync("Input.dispatchKeyEvent", new JsonObject
        {
            ["type"] = "keyUp",
            ["key"] = "Escape",
            ["code"] = "Escape",
            ["windowsVirtualKeyCode"] = 27,
            ["nativeVirtualKeyCode"] = 27
        });
    }

    private async Task<JsonElement> SendAsync(string method, JsonObject parameters)
    {
        var id = Interlocked.Increment(ref _nextId);
        var payload = new JsonObject { ["id"] = id, ["method"] = method, ["params"] = parameters }.ToJsonString();
        var bytes = Encoding.UTF8.GetBytes(payload);
        using var sendTimeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        await _socket.SendAsync(bytes.AsMemory(), WebSocketMessageType.Text, true, sendTimeout.Token);
        using var receiveTimeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        using var stream = new MemoryStream();
        var buffer = new byte[64 * 1024];
        while (true)
        {
            var received = await _socket.ReceiveAsync(buffer.AsMemory(), receiveTimeout.Token);
            if (received.MessageType == WebSocketMessageType.Close) throw new WebSocketException("Chrome закрыл соединение.");
            stream.Write(buffer, 0, received.Count);
            if (!received.EndOfMessage) continue;
            if (stream.Length > 10 * 1024 * 1024) throw new InvalidOperationException("Ответ слишком большой.");
            using var document = JsonDocument.Parse(stream.ToArray());
            var root = document.RootElement;
            if (!root.TryGetProperty("id", out var responseId) || responseId.GetInt32() != id)
            {
                stream.SetLength(0);
                continue;
            }
            if (root.TryGetProperty("error", out var error)) throw new InvalidOperationException("CDP error: " + error.GetProperty("message").GetString());
            return root.GetProperty("result").Clone();
        }
    }

    public async ValueTask DisposeAsync()
    {
        try
        {
            if (_socket.State == WebSocketState.Open) await _socket.CloseAsync(WebSocketCloseStatus.NormalClosure, "done", CancellationToken.None);
        }
        catch { }
        _socket.Dispose();
    }
}
