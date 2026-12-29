using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MyclioSafeInbound;

internal sealed record RollingWindow(
    DateTimeOffset StartUtc,
    DateTimeOffset EndUtc,
    DateTimeOffset StartLocal,
    DateTimeOffset EndLocal,
    string TimeZoneId,
    IReadOnlyList<string> Dates)
{
    internal JsonObject Report() => new()
    {
        ["start_utc"] = StartUtc.ToString("O"),
        ["end_utc_exclusive"] = EndUtc.ToString("O"),
        ["start_local"] = StartLocal.ToString("O"),
        ["end_local_exclusive"] = EndLocal.ToString("O"),
        ["start_local_display"] = StartLocal.ToString("dd.MM.yyyy HH:mm:ss", CultureInfo.InvariantCulture),
        ["end_local_display"] = EndLocal.ToString("dd.MM.yyyy HH:mm:ss", CultureInfo.InvariantCulture),
        ["start_local_input"] = StartLocal.ToString("yyyy-MM-dd'T'HH:mm", CultureInfo.InvariantCulture),
        ["end_local_input"] = EndLocal.ToString("yyyy-MM-dd'T'HH:mm", CultureInfo.InvariantCulture),
        ["timezone"] = "Europe/Moscow",
        ["timezone_id"] = TimeZoneId,
        ["interval"] = "[start; end)",
        ["duration_hours"] = Math.Round((EndUtc - StartUtc).TotalHours, 3),
        ["calendar_dates"] = new JsonArray(Dates.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray())
    };
}

internal sealed class RollingClassification
{
    internal List<JsonObject> New { get; } = new();
    internal List<JsonObject> MyclioNew { get; } = new();
    internal List<JsonObject> Review { get; } = new();
    internal List<JsonObject> MyclioReview { get; } = new();
    internal List<JsonObject> Linked { get; } = new();
    internal List<JsonObject> Outside { get; } = new();
    internal List<ImportPlan> Plans { get; init; } = new();
    internal JsonArray Skipped { get; init; } = new();
    internal JsonObject Coverage { get; init; } = new();
    internal JsonObject TargetState { get; init; } = new();

    internal IEnumerable<JsonObject> InWindowRecords() => New.Concat(Review).Concat(Linked);
    internal IEnumerable<JsonObject> AllInWindowRecords() => InWindowRecords().Concat(MyclioNew).Concat(MyclioReview);
}

internal static class RollingSync
{
    private static readonly string[] CoreFields = { "date", "start", "end", "client", "phone", "service", "staff", "status" };
    private static readonly string[] SignatureFields = { "source_id", "record_type", "date", "start", "end", "client", "phone", "service", "staff", "status", "details_read", "details_status" };

    internal static RollingWindow CreateWindow(bool selfTest)
    {
        var nowText = selfTest ? Environment.GetEnvironmentVariable("MYCLIO_TEST_NOW_UTC") : null;
        var start = DateTimeOffset.UtcNow;
        if (!string.IsNullOrWhiteSpace(nowText) &&
            !DateTimeOffset.TryParse(nowText, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out start))
            throw new InvalidOperationException("Некорректный MYCLIO_TEST_NOW_UTC.");
        return CreateWindow(start.ToUniversalTime());
    }

    internal static RollingWindow CreateWindow(DateTimeOffset startUtc) =>
        CreateWindow(startUtc.ToUniversalTime(), startUtc.ToUniversalTime().AddDays(7));

    internal static RollingWindow CreateCustomWindow(string startText, string endText)
    {
        var formats = new[] { "yyyy-MM-dd'T'HH:mm", "yyyy-MM-dd'T'HH:mm:ss" };
        if (!DateTime.TryParseExact(startText?.Trim() ?? "", formats, CultureInfo.InvariantCulture, DateTimeStyles.None, out var start) ||
            !DateTime.TryParseExact(endText?.Trim() ?? "", formats, CultureInfo.InvariantCulture, DateTimeStyles.None, out var end))
            throw new InvalidOperationException("Укажите начало и конец периода в полях панели.");
        start = DateTime.SpecifyKind(start, DateTimeKind.Unspecified);
        end = DateTime.SpecifyKind(end, DateTimeKind.Unspecified);
        if (end <= start) throw new InvalidOperationException("Конец периода должен быть позже начала.");
        if (end - start > TimeSpan.FromDays(31))
            throw new InvalidOperationException("Период пробной панели не может превышать 31 день (не более 32 календарных дат).");
        var zone = MoscowZone();
        var startLocal = new DateTimeOffset(start, zone.GetUtcOffset(start));
        var endLocal = new DateTimeOffset(end, zone.GetUtcOffset(end));
        return CreateWindow(startLocal.ToUniversalTime(), endLocal.ToUniversalTime());
    }

    private static RollingWindow CreateWindow(DateTimeOffset startUtc, DateTimeOffset endUtc)
    {
        var zone = MoscowZone();
        startUtc = startUtc.ToUniversalTime();
        endUtc = endUtc.ToUniversalTime();
        if (endUtc <= startUtc) throw new InvalidOperationException("Конец периода должен быть позже начала.");
        var startLocal = TimeZoneInfo.ConvertTime(startUtc, zone);
        var endLocal = TimeZoneInfo.ConvertTime(endUtc, zone);
        var dates = new List<string>();
        for (var day = startLocal.Date; day <= endLocal.Date; day = day.AddDays(1))
        {
            if (day == endLocal.Date && endLocal.TimeOfDay == TimeSpan.Zero) break;
            dates.Add(day.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture));
        }
        if (dates.Count == 0 || dates.Count > 32)
            throw new InvalidOperationException("Период должен включать от 1 до 32 календарных дат.");
        return new RollingWindow(startUtc, endUtc, startLocal, endLocal, zone.Id, dates);
    }

    private static TimeZoneInfo MoscowZone()
    {
        try { return TimeZoneInfo.FindSystemTimeZoneById("Europe/Moscow"); }
        catch (TimeZoneNotFoundException) { return TimeZoneInfo.FindSystemTimeZoneById("Russian Standard Time"); }
        catch (InvalidTimeZoneException) { return TimeZoneInfo.FindSystemTimeZoneById("Russian Standard Time"); }
    }

    internal static bool TryStartUtc(JsonElement record, out DateTimeOffset startUtc)
    {
        startUtc = default;
        var date = Program.GetString(record, "date");
        var start = Program.GetString(record, "start");
        if (!DateTime.TryParseExact(date, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var day) ||
            !TimeSpan.TryParseExact(start, @"hh\:mm", CultureInfo.InvariantCulture, out var time)) return false;
        var local = DateTime.SpecifyKind(day.Date.Add(time), DateTimeKind.Unspecified);
        var zone = MoscowZone();
        startUtc = new DateTimeOffset(local, zone.GetUtcOffset(local)).ToUniversalTime();
        return true;
    }

    internal static bool Contains(RollingWindow window, JsonElement record) =>
        TryStartUtc(record, out var start) && start >= window.StartUtc && start < window.EndUtc;

    internal static JsonObject BuildCoverage(RollingWindow window, IReadOnlyList<ScanResult> scans, JsonObject targetState)
    {
        var targetDays = targetState["coverage"]?["days"]?.AsArray().OfType<JsonObject>()
            .ToDictionary(x => NodeString(x, "date"), StringComparer.Ordinal) ?? new Dictionary<string, JsonObject>(StringComparer.Ordinal);
        var scanGroups = scans.GroupBy(x => Program.GetString(x.Local, "journal_date"), StringComparer.Ordinal)
            .ToDictionary(x => x.Key, x => x.ToList(), StringComparer.Ordinal);
        var days = new JsonArray();
        var complete = true;
        foreach (var date in window.Dates)
        {
            scanGroups.TryGetValue(date, out var pages);
            pages ??= new List<ScanResult>();
            targetDays.TryGetValue(date, out var target);
            var sourceComplete = pages.Count > 0;
            var pageIds = new List<string>();
            foreach (var page in pages)
            {
                if (Program.GetBoolean(page.Local, "journal_date_year_inferred")) sourceComplete = false;
                if (Program.GetInt(page.Local, "details_failures") > 0 || Program.GetInt(page.Local, "details_skipped") > 0) sourceComplete = false;
                if (page.Public.TryGetProperty("repeat_scan", out var repeat))
                {
                    if (repeat.TryGetProperty("same_ids", out var sameIds) && sameIds.ValueKind != JsonValueKind.True) sourceComplete = false;
                    if (repeat.TryGetProperty("same_normalized_records", out var sameRecords) && sameRecords.ValueKind != JsonValueKind.True) sourceComplete = false;
                }
                var ids = Program.GetRecords(page.Local).Select(x => Program.GetString(x, "source_id")).Where(x => x.Length > 0)
                    .OrderBy(x => x, StringComparer.Ordinal).ToArray();
                var signature = string.Join("\n", ids);
                if (pageIds.Count > 0 && pageIds[^1] != signature) sourceComplete = false;
                pageIds.Add(signature);
            }
            var targetComplete = target is not null && NodeBoolean(target, "complete");
            if (!sourceComplete || !targetComplete) complete = false;
            days.Add(new JsonObject
            {
                ["date"] = date,
                ["source_pages"] = pages.Count,
                ["source_records"] = pages.Sum(x => Program.GetRecords(x.Local).Count),
                ["source_complete"] = sourceComplete,
                ["target_complete"] = targetComplete,
                ["target_records"] = target is null ? 0 : NodeInt(target, "item_count"),
                ["complete"] = sourceComplete && targetComplete,
                ["target_error"] = target is null ? "День MYCLIO не прочитан" : NodeString(target, "error")
            });
        }
        return new JsonObject
        {
            ["complete"] = complete,
            ["source_complete"] = days.Count > 0 && days.All(x => NodeBoolean(x!.AsObject(), "source_complete")),
            ["target_complete"] = days.Count > 0 && days.All(x => NodeBoolean(x!.AsObject(), "target_complete")),
            ["required_dates"] = new JsonArray(window.Dates.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray()),
            ["missing_source_dates"] = new JsonArray(days.OfType<JsonObject>().Where(x => !NodeBoolean(x, "source_complete")).Select(x => (JsonNode?)JsonValue.Create(NodeString(x, "date"))).ToArray()),
            ["missing_target_dates"] = new JsonArray(days.OfType<JsonObject>().Where(x => !NodeBoolean(x, "target_complete")).Select(x => (JsonNode?)JsonValue.Create(NodeString(x, "date"))).ToArray()),
            ["days"] = days
        };
    }

    internal static RollingClassification Classify(
        RollingWindow window,
        IReadOnlyList<ScanResult> scans,
        IReadOnlyList<ImportPlan> plans,
        JsonArray skipped,
        JsonObject targetState,
        IReadOnlyDictionary<string, JsonObject>? decisions = null,
        IReadOnlyDictionary<string, JsonObject>? recordLinks = null)
    {
        decisions ??= new Dictionary<string, JsonObject>(StringComparer.Ordinal);
        recordLinks ??= new Dictionary<string, JsonObject>(StringComparer.Ordinal);
        var coverage = BuildCoverage(window, scans, targetState);
        var result = new RollingClassification { Plans = plans.ToList(), Skipped = Clone(skipped)!.AsArray(), Coverage = coverage, TargetState = Clone(targetState)!.AsObject() };
        var planBySource = plans.GroupBy(x => x.SourceId, StringComparer.Ordinal).ToDictionary(x => x.Key, x => x.First(), StringComparer.Ordinal);
        var skipBySource = skipped.OfType<JsonObject>().GroupBy(x => NodeString(x, "source_id"), StringComparer.Ordinal)
            .ToDictionary(x => x.Key, x => x.First(), StringComparer.Ordinal);
        var targetItems = targetState["items"]?.AsArray().OfType<JsonObject>().Where(x => !NodeBoolean(x, "deleted")).Select(x => Clone(x)!.AsObject()).ToList()
                          ?? new List<JsonObject>();
        var groups = scans.SelectMany(x => Program.GetRecords(x.Local)).Select((Record, Index) => new { Record, Index })
            .GroupBy(x => Program.GetString(x.Record, "source_id") is { Length: > 0 } id ? id : "missing:" + x.Index, StringComparer.Ordinal);
        var sourceIdsInWindow = groups.SelectMany(x => x).Where(x => Contains(window, x.Record))
            .Select(x => Program.GetString(x.Record, "source_id")).Where(x => x.Length > 0)
            .ToHashSet(StringComparer.Ordinal);
        var matchedTargetIds = new HashSet<string>(StringComparer.Ordinal);

        foreach (var group in groups)
        {
            var observations = group.Select(x => x.Record).ToList();
            var validTimes = observations.Where(x => TryStartUtc(x, out _)).ToList();
            var inside = observations.Where(x => Contains(window, x)).ToList();
            if (inside.Count == 0)
            {
                if (validTimes.Count == observations.Count && validTimes.Count > 0)
                {
                    foreach (var outsideSource in observations) result.Outside.Add(BaseEntry(outsideSource, "outside_window"));
                }
                else
                {
                    var outsideEntry = BaseEntry(observations[0], "blocked");
                    outsideEntry["reasons"] = Texts("Дата или время DIKIDI не распознаны; запись требует ручной проверки");
                    result.Review.Add(outsideEntry);
                }
                continue;
            }

            var source = inside[0];
            var sourceId = Program.GetString(source, "source_id");
            var signatures = inside.Select(Signature).Distinct(StringComparer.Ordinal).ToArray();
            if (signatures.Length > 1 || inside.Count != observations.Count)
            {
                var conflict = BaseEntry(source, "source_conflict");
                conflict["source_variants"] = new JsonArray(inside.Select(x => (JsonNode?)SourceRecord(x)).ToArray());
                conflict["reasons"] = Texts("Один DIKIDI ID прочитан с разными полями или частично вне окна; автоматический перенос запрещён");
                result.Review.Add(conflict);
                continue;
            }

            planBySource.TryGetValue(sourceId, out var plan);
            skipBySource.TryGetValue(sourceId, out var skip);
            var exact = targetItems.Where(x => string.Equals(ProductionBridge.PanelTryMarkerSource(x), sourceId, StringComparison.Ordinal) ||
                recordLinks.TryGetValue(NodeString(x, "id"), out var link) && NodeString(link, "dikidi_id") == sourceId)
                .GroupBy(x => NodeString(x, "id"), StringComparer.Ordinal).Select(x => x.First()).ToList();
            foreach (var target in exact) matchedTargetIds.Add(NodeString(target, "id"));
            var comparisons = exact.Select(x => Comparison(x, plan, source)).ToList();
            decisions.TryGetValue(sourceId, out var decision);
            var entry = BaseEntry(source, "new");
            entry["myclio_matches"] = new JsonArray(comparisons.Select(x => (JsonNode?)x).ToArray());
            entry["source_observation_count"] = observations.Count;
            if (decision is not null) entry["decision"] = Clone(decision);

            if (exact.Count > 0)
            {
                entry["kind"] = exact.Count > 1 ? "technical_duplicate" : comparisons[0]["differences"]!.AsArray().Count > 0 ? "conflict" : "linked";
                entry["reasons"] = exact.Count > 1
                    ? Texts("В MYCLIO несколько записей с одним DIKIDI ID; выберите основную вручную")
                    : comparisons[0]["differences"]!.AsArray().Count > 0
                        ? Texts("DIKIDI ID уже связан, но значения полей различаются")
                        : Texts("Связь DIKIDI ID ↔ MYCLIO ID подтверждена");
                ApplyDecision(entry, decision, comparisons, plan);
            }
            else
            {
                var candidates = targetItems.Where(x => StrongCandidate(source, x, plan)).ToList();
                foreach (var target in candidates) matchedTargetIds.Add(NodeString(target, "id"));
                comparisons = candidates.Select(x => Comparison(x, plan, source)).ToList();
                entry["myclio_matches"] = new JsonArray(comparisons.Select(x => (JsonNode?)x).ToArray());
                if (skip is not null || plan is null)
                {
                    entry["kind"] = "blocked";
                    entry["reasons"] = SkipTexts(source, skip);
                }
                else if (candidates.Count > 0)
                {
                    entry["kind"] = comparisons.Any(x => x["differences"]!.AsArray().Count > 0) ? "conflict" : "possible_match";
                    entry["reasons"] = Texts(candidates.Count > 1
                        ? "Найдено несколько возможных совпадений без технической связи"
                        : "Найдена похожая запись MYCLIO без DIKIDI ID; подтвердите решение вручную");
                    ApplyDecision(entry, decision, comparisons, plan);
                }
                else if (decision is not null && NodeString(decision, "action") == "postpone")
                {
                    entry["kind"] = "postponed";
                    entry["reasons"] = Texts("Решение отложено пользователем; запись не переносится");
                }
                else
                {
                    entry["kind"] = "new";
                    entry["reasons"] = new JsonArray();
                    if (decision is not null && NodeString(decision, "action") == "keep_dikidi")
                        entry["resolution_note"] = "Прежнее совпадение исчезло из MYCLIO; DIKIDI снова доступна как новая запись после повторного чтения.";
                }
            }

            var kind = NodeString(entry, "kind");
            var planReady = plan is not null && PlanReady(plan);
            var eligible = kind == "new" && planReady && NodeBoolean(coverage, "complete");
            entry["eligible"] = eligible;
            entry["new_candidate"] = kind == "new" && planReady;
            entry["coverage_blocked"] = kind == "new" && planReady && !NodeBoolean(coverage, "complete");
            entry["staff_phone_required"] = plan is not null && NodeBoolean(plan.Payload, "requires_staff_phone");
            entry["staff_phone_missing"] = plan is not null && NodeBoolean(plan.Payload, "requires_staff_phone") && NodeString(plan.Payload, "phone").Length == 0;
            if (kind == "new") result.New.Add(entry);
            else if (kind == "linked" || kind == "manual_linked") result.Linked.Add(entry);
            else result.Review.Add(entry);
        }

        foreach (var target in targetItems)
        {
            var internalId = NodeString(target, "id");
            if (internalId.Length == 0 || !ContainsTarget(window, target) || matchedTargetIds.Contains(internalId)) continue;
            var entry = MyclioBaseEntry(target);
            var markerSource = ProductionBridge.PanelTryMarkerSource(target);
            var hasPersistentLink = recordLinks.TryGetValue(internalId, out var persistentLink);
            var manualDecision = decisions.Values.FirstOrDefault(x =>
                NodeString(x, "internal_id") == internalId && NodeString(x, "action") is "keep_myclio" or "keep_dikidi");
            var state = NodeString(target, "state");
            var eligibleFields = new[] { "date", "start", "end", "client", "service", "spec" }
                .All(field => NodeString(target, field).Length > 0);

            if (hasPersistentLink)
            {
                var linkedSourceId = NodeString(persistentLink, "dikidi_id");
                entry["kind"] = "linked_source_unconfirmed";
                entry["linked_dikidi_id"] = linkedSourceId;
                entry["reasons"] = Texts(sourceIdsInWindow.Contains(linkedSourceId)
                    ? "Подтверждённая связь уже обработана в реестре DIKIDI"
                    : "Для записи сохранена подтверждённая связь, но DIKIDI ID не найден при текущем чтении; обратное создание запрещено");
            }
            else if (markerSource is not null)
            {
                entry["kind"] = "linked_source_unconfirmed";
                entry["linked_dikidi_id"] = markerSource;
                entry["reasons"] = Texts(sourceIdsInWindow.Contains(markerSource)
                    ? "Запись уже участвует в сопоставлении с DIKIDI"
                    : "В комментарии есть DIKIDI ID, но источник не подтверждён текущим чтением; обратное создание запрещено");
            }
            else if (manualDecision is not null)
            {
                entry["kind"] = "linked_source_unconfirmed";
                entry["reasons"] = Texts("Для записи сохранено ручное решение о связи; обратное создание без подтверждённого источника запрещено");
            }
            else if (state.Length > 0 && state != "planned")
            {
                entry["kind"] = "blocked";
                entry["reasons"] = Texts("Переносятся только запланированные записи MYCLIO; отмена, неявка и завершение не создаются заново");
            }
            else if (!eligibleFields)
            {
                entry["kind"] = "blocked";
                entry["reasons"] = Texts("В MYCLIO не заполнены дата, интервал, клиент, услуга или специалист");
            }
            else
            {
                entry["kind"] = "new";
                entry["eligible"] = NodeBoolean(coverage, "complete");
                entry["new_candidate"] = true;
                entry["coverage_blocked"] = !NodeBoolean(coverage, "complete");
                entry["reasons"] = new JsonArray();
            }

            if (NodeString(entry, "kind") == "new") result.MyclioNew.Add(entry);
            else result.MyclioReview.Add(entry);
        }

        foreach (var list in new[] { result.New, result.MyclioNew, result.Review, result.MyclioReview, result.Linked, result.Outside })
        {
            var ordered = list.OrderBy(x => NodeString(x, "date"), StringComparer.Ordinal)
                .ThenBy(x => NodeString(x, "start"), StringComparer.Ordinal)
                .ThenBy(x => NodeString(x, "source_id"), StringComparer.Ordinal).ToList();
            list.Clear(); list.AddRange(ordered);
        }
        return result;
    }

    private static bool PlanReady(ImportPlan plan) =>
        (!NodeBoolean(plan.Payload, "requires_staff_phone") || NodeString(plan.Payload, "phone").Length > 0) &&
        NodeString(plan.Payload, "client").Length > 0 && NodeString(plan.Payload, "spec").Length > 0 &&
        NodeString(plan.Payload, "service").Length > 0;

    private static void ApplyDecision(JsonObject entry, JsonObject? decision, List<JsonObject> matches, ImportPlan? plan)
    {
        if (decision is null) return;
        var action = NodeString(decision, "action");
        if (action == "keep_myclio")
        {
            var internalId = NodeString(decision, "internal_id");
            if (matches.Any(x => NodeString(x, "id") == internalId))
            {
                entry["kind"] = "manual_linked";
                entry["linked_internal_id"] = internalId;
                entry["resolution_note"] = "Пользователь выбрал запись MYCLIO основной. Удаление и замена других записей мостом не выполнялись.";
            }
            else
            {
                entry["kind"] = "resolution_stale";
                entry["reasons"] = Texts("Выбранная ранее запись MYCLIO не найдена; решение нужно повторить");
            }
        }
        else if (action == "keep_dikidi")
        {
            var internalId = NodeString(decision, "internal_id");
            var selected = matches.FirstOrDefault(x => NodeString(x, "internal_id") == internalId);
            var confirmed = NodeBoolean(decision, "writes_to_myclio") && selected is not null && selected["differences"]!.AsArray().Count == 0;
            entry["kind"] = confirmed ? "manual_linked" : "conflict";
            if (confirmed) entry["linked_internal_id"] = internalId;
            entry["resolution_note"] = confirmed
                ? "Выбранная запись MYCLIO исправлена по DIKIDI после отдельного подтверждения. Внутренний ID сохранён; другие записи не удалялись."
                : "DIKIDI выбрана источником для исправления. Требуется подготовить выбранную MYCLIO и отдельно подтвердить один Save.";
        }
        else if (action == "postpone") entry["kind"] = "postponed";
    }

    private static JsonObject Comparison(JsonObject target, ImportPlan? plan, JsonElement source)
    {
        var row = TargetRecord(target);
        var differences = new JsonArray();
        AddDifference(differences, "date", "Дата", Program.GetString(source, "date"), NodeString(target, "date"));
        AddDifference(differences, "start", "Начало", Program.GetString(source, "start"), NodeString(target, "start"));
        AddDifference(differences, "end", "Окончание", Program.GetString(source, "end"), NodeString(target, "end"));
        var expectedClient = plan is null ? Program.GetString(source, "client") : NodeString(plan.Payload, "client");
        var expectedPhone = plan is null ? Program.GetString(source, "phone") : NodeString(plan.Payload, "phone");
        var expectedStaff = plan is null ? Program.GetString(source, "staff") : NodeString(plan.Payload, "spec");
        AddDifference(differences, "client", "Клиент", NormalizeText(expectedClient), NormalizeText(NodeString(target, "client")));
        AddDifference(differences, "phone", "Телефон", NormalizePhone(expectedPhone), NormalizePhone(NodeString(target, "phone")));
        var expectedService = plan is null ? Program.GetString(source, "service") : NodeString(plan.Payload, "service");
        AddDifference(differences, "service", "Услуга", NormalizeText(expectedService), NormalizeText(NodeString(target, "service")));
        AddDifference(differences, "staff", "Специалист", NormalizeText(expectedStaff), NormalizeText(NodeString(target, "spec")));
        var targetStatus = NodeString(target, "state") is { Length: > 0 } status ? status : "planned";
        AddDifference(differences, "status", "Статус", Program.GetString(source, "status"), targetStatus);
        row["differences"] = differences;
        return row;
    }

    private static void AddDifference(JsonArray differences, string field, string label, string expected, string actual)
    {
        if (string.Equals(expected, actual, StringComparison.Ordinal)) return;
        differences.Add(new JsonObject { ["field"] = field, ["label"] = label, ["dikidi"] = expected, ["myclio"] = actual });
    }

    private static bool StrongCandidate(JsonElement source, JsonObject target, ImportPlan? plan)
    {
        if (Program.GetString(source, "date") != NodeString(target, "date") || Program.GetString(source, "start") != NodeString(target, "start")) return false;
        var expectedPhone = plan is null ? Program.GetString(source, "phone") : NodeString(plan.Payload, "phone");
        var expectedClient = plan is null ? Program.GetString(source, "client") : NodeString(plan.Payload, "client");
        var sourcePhone = NormalizePhone(expectedPhone);
        var targetPhone = NormalizePhone(NodeString(target, "phone"));
        if (sourcePhone.Length > 0 && sourcePhone == targetPhone) return true;
        var sourceClient = NormalizeText(expectedClient);
        var targetClient = NormalizeText(NodeString(target, "client"));
        if (sourceClient.Length == 0 || sourceClient != targetClient) return false;
        if (Program.GetString(source, "end") == NodeString(target, "end")) return true;
        return sourcePhone.Length == 0 && targetPhone.Length == 0;
    }

    private static JsonObject BaseEntry(JsonElement source, string kind)
    {
        var row = SourceRecord(source);
        row["entry_id"] = Program.GetString(source, "source_id") is { Length: > 0 } id ? id : "missing-" + Program.ShortHash(Signature(source));
        row["kind"] = kind;
        row["direction"] = "dikidi_to_myclio";
        row["source_system"] = "DIKIDI";
        row["source"] = SourceRecord(source);
        row["eligible"] = false;
        row["selected"] = false;
        row["existing_internal_id"] = "";
        row["myclio_matches"] = new JsonArray();
        row["reasons"] = new JsonArray();
        return row;
    }

    internal static JsonObject SourceRecord(JsonElement source) => new()
    {
        ["source_id"] = Program.GetString(source, "source_id"),
        ["record_type"] = Program.GetString(source, "record_type"),
        ["date"] = Program.GetString(source, "date"),
        ["start"] = Program.GetString(source, "start"),
        ["end"] = Program.GetString(source, "end"),
        ["duration_minutes"] = Program.GetString(source, "duration_minutes"),
        ["client"] = Program.GetString(source, "client"),
        ["phone"] = Program.GetString(source, "phone"),
        ["service"] = Program.GetString(source, "service"),
        ["staff"] = Program.GetString(source, "staff"),
        ["status"] = Program.GetString(source, "status"),
        ["details_read"] = Program.GetBoolean(source, "details_read"),
        ["details_status"] = Program.GetString(source, "details_status")
    };

    private static JsonObject MyclioBaseEntry(JsonObject target)
    {
        var source = TargetRecord(target);
        var internalId = NodeString(target, "id");
        return new JsonObject
        {
            ["entry_id"] = "myclio:" + internalId,
            ["source_id"] = internalId,
            ["myclio_id"] = internalId,
            ["internal_id"] = internalId,
            ["record_type"] = "booking",
            ["date"] = NodeString(target, "date"),
            ["start"] = NodeString(target, "start"),
            ["end"] = NodeString(target, "end"),
            ["client"] = NodeString(target, "client"),
            ["phone"] = NodeString(target, "phone"),
            ["dir"] = NodeString(target, "dir"),
            ["service"] = NodeString(target, "service"),
            ["staff"] = NodeString(target, "spec"),
            ["spec"] = NodeString(target, "spec"),
            ["status"] = NodeString(target, "state") is { Length: > 0 } state ? state : "planned",
            ["details_read"] = true,
            ["details_status"] = "read",
            ["kind"] = "new",
            ["direction"] = "myclio_to_dikidi",
            ["source_system"] = "MYCLIO",
            ["source"] = source,
            ["eligible"] = false,
            ["selected"] = false,
            ["existing_internal_id"] = "",
            ["myclio_matches"] = new JsonArray(),
            ["reasons"] = new JsonArray()
        };
    }

    private static bool ContainsTarget(RollingWindow window, JsonObject target)
    {
        var date = NodeString(target, "date");
        var start = NodeString(target, "start");
        if (!DateTime.TryParseExact(date, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var day) ||
            !TimeSpan.TryParseExact(start, @"hh\:mm", CultureInfo.InvariantCulture, out var time)) return false;
        var local = DateTime.SpecifyKind(day.Date.Add(time), DateTimeKind.Unspecified);
        var zone = MoscowZone();
        var startUtc = new DateTimeOffset(local, zone.GetUtcOffset(local)).ToUniversalTime();
        return startUtc >= window.StartUtc && startUtc < window.EndUtc;
    }

    internal static JsonObject TargetRecord(JsonObject target) => new()
    {
        ["id"] = NodeString(target, "id"),
        ["internal_id"] = NodeString(target, "id"),
        ["date"] = NodeString(target, "date"),
        ["start"] = NodeString(target, "start"),
        ["end"] = NodeString(target, "end"),
        ["client"] = NodeString(target, "client"),
        ["phone"] = NodeString(target, "phone"),
        ["dir"] = NodeString(target, "dir"),
        ["service"] = NodeString(target, "service"),
        ["staff"] = NodeString(target, "spec"),
        ["spec"] = NodeString(target, "spec"),
        ["status"] = NodeString(target, "state") is { Length: > 0 } state ? state : "planned",
        ["comment"] = NodeString(target, "comment"),
        ["amount"] = null,
        ["pay"] = null,
        ["reward"] = null
    };

    private static JsonArray SkipTexts(JsonElement source, JsonObject? skip)
    {
        if (skip is null) return Texts("Запись не прошла проверку обязательных полей или сопоставления");
        var texts = new List<string>();
        foreach (var node in skip["reasons"]?.AsArray() ?? new JsonArray())
        {
            var code = node?.GetValue<string>() ?? "";
            if (code == "source_review_required")
            {
                if (Program.GetString(source, "details_status") == "details_not_found") texts.Add("Карточка DIKIDI не открылась или не была распознана");
                if (source.TryGetProperty("review_reasons", out var review) && review.ValueKind == JsonValueKind.Array)
                    texts.AddRange(review.EnumerateArray().Select(x => ProductionBridge.PanelSkipReason(x.GetString() ?? "")));
            }
            else texts.Add(ProductionBridge.PanelSkipReason(code));
        }
        if (texts.Count == 0) texts.Add("Требуется ручная проверка");
        return Texts(texts.Where(x => x.Length > 0).Distinct().ToArray());
    }

    private static string Signature(JsonElement source) => string.Join("\u001f", SignatureFields.Select(x => Program.GetString(source, x)));
    private static string NormalizeText(string value) => string.Join(' ', value.Trim().Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries)).ToUpperInvariant();
    private static string NormalizePhone(string value)
    {
        var digits = new string(value.Where(char.IsDigit).ToArray());
        if (digits.Length == 11 && digits.StartsWith('8')) digits = "7" + digits[1..];
        return digits;
    }
    private static JsonArray Texts(params string[] values) => new(values.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());
    internal static string NodeString(JsonObject? item, string name) => ProductionBridge.PanelNodeString(item, name);
    private static bool NodeBoolean(JsonObject? item, string name) => ProductionBridge.PanelNodeBoolean(item, name);
    private static int NodeInt(JsonObject? item, string name) => ProductionBridge.PanelNodeInt(item, name);
    private static JsonNode? Clone(JsonNode? node) => ProductionBridge.PanelClone(node);

    internal static string Fingerprint(JsonElement source)
    {
        var value = string.Join("\u001f", CoreFields.Select(x => Program.GetString(source, x)));
        return Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value))).ToLowerInvariant();
    }
}
