using System.Text.Json;
using System.Text.Json.Nodes;

namespace MyclioSafeInbound;

internal static class RollingSyntheticTests
{
    private const string Service = "Тестовая услуга";

    internal static int Run()
    {
        var window = RollingSync.CreateWindow(DateTimeOffset.Parse("2026-12-24T07:15:00+00:00"));
        Assert(window.StartLocal.ToString("yyyy-MM-dd HH:mm:ss") == "2026-12-24 10:15:00", "Moscow start");
        Assert(window.EndLocal.ToString("yyyy-MM-dd HH:mm:ss") == "2026-12-31 10:15:00", "Moscow end");
        Assert(window.Dates.Count == 8 && window.Dates[0] == "2026-12-24" && window.Dates[^1] == "2026-12-31", "calendar dates");
        var custom = RollingSync.CreateCustomWindow("2026-12-24T10:15", "2026-12-31T10:15");
        Assert(custom.StartUtc == window.StartUtc && custom.EndUtc == window.EndUtc, "custom window equals rolling boundaries");
        Assert(custom.Report()["start_local_input"]?.GetValue<string>() == "2026-12-24T10:15" &&
               custom.Report()["end_local_input"]?.GetValue<string>() == "2026-12-31T10:15", "server datetime-local suggestions");
        var reversedRejected = false;
        try { RollingSync.CreateCustomWindow("2026-12-25T10:15", "2026-12-24T10:15"); }
        catch (InvalidOperationException) { reversedRejected = true; }
        Assert(reversedRejected, "reversed custom window rejected");
        var tooLongRejected = false;
        try { RollingSync.CreateCustomWindow("2026-12-24T10:15", "2027-01-25T10:15"); }
        catch (InvalidOperationException) { tooLongRejected = true; }
        Assert(tooLongRejected, "custom window over 31 days rejected");

        var boundaryRecords = new[]
        {
            Record("before-start", "2026-12-24", "10:14"),
            Record("at-start", "2026-12-24", "10:15"),
            Record("next-day", "2026-12-25", "12:00"),
            Record("before-end", "2026-12-31", "10:14"),
            Record("at-end", "2026-12-31", "10:15"),
            Record("after-end", "2026-12-31", "10:16")
        };
        var boundary = RollingSync.Classify(window, Pages(window, boundaryRecords), boundaryRecords.Select(Plan).ToList(), new JsonArray(), TargetState(window));
        Assert(boundary.New.Count == 3, "three in-window records");
        Assert(boundary.Outside.Count == 3, "three outside records");
        Assert(boundary.New.All(x => ProductionBridge.PanelNodeBoolean(x, "eligible")), "complete coverage enables new");
        Assert(boundary.New.Any(x => ProductionBridge.PanelNodeString(x, "source_id") == "at-start"), "start inclusive");
        Assert(!boundary.New.Any(x => ProductionBridge.PanelNodeString(x, "source_id") == "at-end"), "end exclusive");
        Assert(boundary.Coverage["complete"]?.GetValue<bool>() == true, "boundary coverage complete");

        var sources = new List<JsonElement>
        {
            Record("new-1", "2026-12-25", "11:00", "Новый клиент", "+79990000001"),
            Record("linked-1", "2026-12-25", "12:00", "Связанный клиент", "+79990000002"),
            Record("tech-1", "2026-12-26", "13:00", "Технический дубль", "+79990000003"),
            Record("possible-1", "2026-12-27", "14:00", "Возможное совпадение", "+79990000004"),
            Record("conflict-1", "2026-12-28", "15:00", "Конфликт полей", "+79990000005"),
            Record("time-a", "2026-12-29", "09:00", "Первый одновременный", "+79990000006"),
            Record("time-b", "2026-12-29", "09:00", "Второй одновременный", "+79990000007")
        };
        var blocked = Record("blocked-1", "2026-12-30", "16:00", "Нечитаемая карточка", "+79990000008");
        var blockedObject = JsonNode.Parse(blocked.GetRawText())!.AsObject();
        blockedObject["details_read"] = false;
        blockedObject["details_status"] = "details_not_found";
        blockedObject["review_required"] = true;
        blocked = JsonDocument.Parse(blockedObject.ToJsonString()).RootElement.Clone();
        sources.Add(blocked);
        var variantA = Record("variant-1", "2026-12-30", "17:00", "Вариант источника", "+79990000009");
        var variantBObject = JsonNode.Parse(variantA.GetRawText())!.AsObject();
        variantBObject["phone"] = "+79990000099";
        var variantB = JsonDocument.Parse(variantBObject.ToJsonString()).RootElement.Clone();
        sources.Add(variantA); sources.Add(variantB);

        var targets = new[]
        {
            Target("b1", sources[1], "linked-1"),
            Target("b2", sources[2], "tech-1"), Target("b3", sources[2], "tech-1"),
            Target("b4", sources[3], null),
            Target("b5", sources[4], "conflict-1", phoneOverride: "+79991111111"),
            Target("b6", Record("other-target", "2026-12-29", "09:00", "Другой клиент", "+79997777777"), null)
        };
        var plans = sources.Where(x => Program.GetString(x, "source_id") != "blocked-1").Select(Plan).ToList();
        var skipped = new JsonArray(new JsonObject { ["source_id"] = "blocked-1", ["reasons"] = new JsonArray("source_review_required") });
        var classified = RollingSync.Classify(window, Pages(window, sources), plans, skipped, TargetState(window, targets));
        Assert(classified.New.Count == 3, "new registry separated");
        Assert(classified.Linked.Count == 1, "linked registry separated");
        Assert(classified.Review.Count == 5, "technical, possible, conflict, blocked and source conflict");
        Assert(Kind(classified, "tech-1") == "technical_duplicate", "technical duplicate");
        Assert(Kind(classified, "possible-1") == "possible_match", "possible match");
        Assert(Kind(classified, "conflict-1") == "conflict", "field conflict");
        Assert(Kind(classified, "variant-1") == "source_conflict", "source variants conflict");
        Assert(Entry(classified, "time-a")["myclio_matches"]!.AsArray().Count == 0, "same time alone is not duplicate");
        Assert(Entry(classified, "time-b")["myclio_matches"]!.AsArray().Count == 0, "second same-time record stays new");
        Assert(Entry(classified, "conflict-1")["myclio_matches"]![0]!["differences"]!.AsArray().Any(x => x!["field"]?.GetValue<string>() == "phone"), "phone difference shown");

        var decisions = new Dictionary<string, JsonObject>(StringComparer.Ordinal)
        {
            ["possible-1"] = Decision("keep_myclio", "b4"),
            ["tech-1"] = Decision("keep_myclio", "b3"),
            ["conflict-1"] = Decision("keep_dikidi", ""),
            ["new-1"] = Decision("postpone", "")
        };
        var resolved = RollingSync.Classify(window, Pages(window, sources), plans, skipped, TargetState(window, targets), decisions);
        Assert(resolved.Linked.Count == 3, "manual keep MYCLIO links two records");
        Assert(resolved.New.Count == 2, "postponed record is not new");
        Assert(Kind(resolved, "conflict-1") == "conflict", "keep DIKIDI does not replace target");
        Assert(resolved.New.All(x => ProductionBridge.PanelNodeString(x, "source_id") != "possible-1" && ProductionBridge.PanelNodeString(x, "source_id") != "tech-1"), "resolved duplicates never enter new");

        var fixedTargets = targets.Select(x => JsonNode.Parse(x.ToJsonString())!.AsObject()).ToArray();
        fixedTargets[4]["phone"] = Program.GetString(sources[4], "phone");
        var confirmedDecision = Decision("keep_dikidi", "b5");
        confirmedDecision["writes_to_myclio"] = true;
        confirmedDecision["confirmed_single_update"] = true;
        var confirmedDecisions = new Dictionary<string, JsonObject>(StringComparer.Ordinal) { ["conflict-1"] = confirmedDecision };
        var confirmed = RollingSync.Classify(window, Pages(window, sources), plans, skipped, TargetState(window, fixedTargets), confirmedDecisions);
        Assert(Kind(confirmed, "conflict-1") == "manual_linked", "confirmed update with zero differences becomes linked");
        Assert(Entry(confirmed, "conflict-1")["linked_internal_id"]?.GetValue<string>() == "b5", "confirmed update keeps selected MYCLIO ID");

        var staleDecisions = new Dictionary<string, JsonObject>(StringComparer.Ordinal) { ["tech-1"] = Decision("keep_myclio", "missing") };
        var stale = RollingSync.Classify(window, Pages(window, sources), plans, skipped, TargetState(window, targets), staleDecisions);
        Assert(Kind(stale, "tech-1") == "resolution_stale", "stale resolution fails closed");

        var partialScans = Pages(window, boundaryRecords).Where(x => Program.GetString(x.Local, "journal_date") != "2026-12-26").ToList();
        var partial = RollingSync.Classify(window, partialScans, boundaryRecords.Select(Plan).ToList(), new JsonArray(), TargetState(window));
        Assert(partial.Coverage["complete"]?.GetValue<bool>() == false, "incomplete source coverage detected");
        Assert(partial.New.All(x => !ProductionBridge.PanelNodeBoolean(x, "eligible")), "incomplete coverage blocks all saves");
        Assert(partial.Coverage["missing_source_dates"]!.AsArray().Any(x => x?.GetValue<string>() == "2026-12-26"), "missing date listed");

        Console.WriteLine(new JsonObject
        {
            ["result"] = "PASS",
            ["suite"] = "ROLLING_7D_CLASSIFIER_SYNTHETIC",
            ["window_start"] = window.StartLocal.ToString("O"),
            ["window_end_exclusive"] = window.EndLocal.ToString("O"),
            ["boundary_new"] = boundary.New.Count,
            ["boundary_outside"] = boundary.Outside.Count,
            ["new_registry"] = classified.New.Count,
            ["review_registry"] = classified.Review.Count,
            ["linked_registry"] = classified.Linked.Count,
            ["decisions_checked"] = 4,
            ["partial_coverage_save_blocked"] = true,
            ["automatic_delete_or_replace"] = false
        }.ToJsonString(Program.PrettyJson));
        Console.WriteLine("ROLLING_V73_SYNTHETIC_ALL_ASSERTIONS_PASS");
        return 0;
    }

    private static JsonElement Record(string id, string date, string start, string? client = null, string? phone = null)
    {
        var endMinutes = int.Parse(start[..2]) * 60 + int.Parse(start[3..]) + 60;
        var end = $"{endMinutes / 60:D2}:{endMinutes % 60:D2}";
        return JsonDocument.Parse(new JsonObject
        {
            ["source_id"] = id, ["record_type"] = "booking", ["date"] = date, ["start"] = start, ["end"] = end,
            ["duration_minutes"] = 60, ["client"] = client ?? "Клиент " + id, ["phone"] = phone ?? "+79990000000",
            ["service"] = Service, ["staff"] = "Дарья", ["status"] = "planned", ["details_read"] = true,
            ["details_status"] = "read", ["review_required"] = false
        }.ToJsonString()).RootElement.Clone();
    }

    private static ImportPlan Plan(JsonElement source)
    {
        var sourceId = Program.GetString(source, "source_id");
        return new ImportPlan(source, new JsonObject
        {
            ["source_id"] = sourceId, ["import_key"] = "dikidi:rolling-7d:" + Program.GetString(source, "date") + ":" + sourceId,
            ["date"] = Program.GetString(source, "date"), ["start"] = Program.GetString(source, "start"), ["end"] = Program.GetString(source, "end"),
            ["client"] = Program.GetString(source, "client"), ["phone"] = Program.GetString(source, "phone"), ["dir"] = "Тест",
            ["service"] = Service, ["services"] = new JsonArray(Service), ["spec"] = Program.GetString(source, "staff"),
            ["comment"] = $"DIKIDI ID: {sourceId} · контролируемый перенос · скользящие 7 дней", ["done"] = 0,
            ["amount"] = null, ["pay"] = null, ["reward"] = null, ["state"] = ""
        }, "exact_catalog");
    }

    private static JsonObject Target(string id, JsonElement source, string? marker, string? phoneOverride = null)
    {
        return new JsonObject
        {
            ["id"] = id, ["date"] = Program.GetString(source, "date"), ["start"] = Program.GetString(source, "start"), ["end"] = Program.GetString(source, "end"),
            ["client"] = Program.GetString(source, "client"), ["phone"] = phoneOverride ?? Program.GetString(source, "phone"),
            ["dir"] = "Тест", ["service"] = Service, ["services"] = new JsonArray(Service), ["spec"] = Program.GetString(source, "staff"),
            ["comment"] = marker is null ? "Обычная запись" : $"DIKIDI ID: {marker} · контролируемый перенос · скользящие 7 дней",
            ["done"] = 0, ["amount"] = null, ["pay"] = null, ["reward"] = null, ["state"] = "", ["deleted"] = false
        };
    }

    private static JsonObject TargetState(RollingWindow window, IEnumerable<JsonObject>? targets = null) => new()
    {
        ["items"] = new JsonArray((targets ?? Array.Empty<JsonObject>()).Select(x => (JsonNode?)JsonNode.Parse(x.ToJsonString())).ToArray()),
        ["coverage"] = new JsonObject
        {
            ["complete"] = true,
            ["days"] = new JsonArray(window.Dates.Select(x => (JsonNode?)new JsonObject { ["date"] = x, ["complete"] = true, ["item_count"] = 0 }).ToArray())
        }
    };

    private static List<ScanResult> Pages(RollingWindow window, IEnumerable<JsonElement> records)
    {
        var all = records.ToList();
        return window.Dates.Select(date =>
        {
            var pageRecords = all.Where(x => Program.GetString(x, "date") == date).ToArray();
            var local = new JsonObject
            {
                ["journal_date"] = date, ["journal_date_year_inferred"] = false, ["details_failures"] = 0, ["details_skipped"] = 0,
                ["records"] = new JsonArray(pageRecords.Select(x => (JsonNode?)JsonNode.Parse(x.GetRawText())).ToArray())
            };
            var publicPage = new JsonObject { ["repeat_scan"] = new JsonObject { ["same_ids"] = true, ["same_normalized_records"] = true } };
            return new ScanResult(JsonDocument.Parse(local.ToJsonString()).RootElement.Clone(), JsonDocument.Parse(publicPage.ToJsonString()).RootElement.Clone());
        }).ToList();
    }

    private static JsonObject Decision(string action, string internalId) => new() { ["action"] = action, ["internal_id"] = internalId };
    private static JsonObject Entry(RollingClassification result, string sourceId) => result.InWindowRecords().First(x => ProductionBridge.PanelNodeString(x, "source_id") == sourceId);
    private static string Kind(RollingClassification result, string sourceId) => ProductionBridge.PanelNodeString(Entry(result, sourceId), "kind");
    private static void Assert(bool condition, string name)
    {
        if (!condition) throw new InvalidOperationException("Synthetic assertion failed: " + name);
    }
}
