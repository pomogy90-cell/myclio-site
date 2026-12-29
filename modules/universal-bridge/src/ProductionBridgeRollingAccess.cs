using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MyclioSafeInbound;

/// <summary>Window-aware контур панели 7.3. Консольный контролируемый POC 6.2 не изменяет своих правил.</summary>
internal static partial class ProductionBridge
{
    internal static async Task<JsonObject> PanelReadRollingWindowStateViaUiAsync(
        int port, string manageUrl, bool selfTest, RollingWindow window)
    {
        var items = new List<JsonObject>();
        var days = new JsonArray();
        foreach (var date in window.Dates)
        {
            try
            {
                var state = await ReadDayStateViaUiAsync(port, manageUrl, selfTest, date);
                var dayItems = state["items"]?.AsArray().OfType<JsonObject>().Select(x => Clone(x)!.AsObject()).ToList() ?? new List<JsonObject>();
                items.AddRange(dayItems);
                days.Add(new JsonObject
                {
                    ["date"] = date,
                    ["complete"] = true,
                    ["item_count"] = dayItems.Count,
                    ["snapshot_hash"] = NodeString(state, "snapshot_hash"),
                    ["error"] = ""
                });
            }
            catch (Exception ex)
            {
                days.Add(new JsonObject { ["date"] = date, ["complete"] = false, ["item_count"] = 0, ["error"] = ex.Message });
            }
        }
        var ordered = items.OrderBy(x => NodeString(x, "date"), StringComparer.Ordinal)
            .ThenBy(x => NodeString(x, "id"), StringComparer.Ordinal).ToList();
        var canonical = string.Join("\n", ordered.Select(x => x.ToJsonString()));
        return new JsonObject
        {
            ["ok"] = true,
            ["source"] = "VISIBLE_MYCLIO_UI_ROLLING_WINDOW",
            ["items"] = new JsonArray(ordered.Select(x => (JsonNode?)x).ToArray()),
            ["coverage"] = new JsonObject
            {
                ["complete"] = days.Count > 0 && days.All(x => NodeBoolean(x!.AsObject(), "complete")),
                ["days"] = days
            },
            ["snapshot_hash"] = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(canonical)))
        };
    }

    internal static Task<JsonObject> PanelBuildRollingUiMetaAsync(int port, string manageUrl, List<ScanResult> scans,
        JsonElement content, bool selfTest, RollingWindow window) =>
        BuildUiMetaAsync(port, manageUrl, scans, content, selfTest, record => RollingSync.Contains(window, record));

    internal static List<ImportPlan> PanelBuildRollingPlans(List<ScanResult> scans, JsonElement content, JsonObject meta,
        RollingWindow window, out JsonArray skipped, IReadOnlyDictionary<string, string>? staffPhones = null)
    {
        var plans = new List<ImportPlan>();
        var skippedRows = new List<JsonObject>();
        foreach (var scan in scans)
        foreach (var record in Program.GetRecords(scan.Local))
        {
            var sourceId = Program.GetString(record, "source_id");
            var recordType = Program.GetString(record, "record_type");
            var isBlock = recordType == "time_block";
            var reasons = new List<string>();
            var hasTime = RollingSync.TryStartUtc(record, out _);
            if (hasTime && !RollingSync.Contains(window, record)) reasons.Add("outside_rolling_window");
            if (!hasTime) reasons.Add("source_review_required");
            if (recordType != "booking" && !isBlock) reasons.Add("not_client_booking");
            if (Program.GetString(record, "status") != "planned") reasons.Add("status_not_planned");
            if (Program.GetBoolean(record, "review_required")) reasons.Add("source_review_required");
            if (sourceId.Length == 0 || !sourceId.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-')) reasons.Add("invalid_source_id");

            var staff = Program.GetString(record, "staff");
            ServiceMap? serviceMap = null;
            if (!isBlock && reasons.Count == 0)
            {
                serviceMap = MapService(Program.GetString(record, "service"), content);
                if (serviceMap is null) reasons.Add("service_mapping_missing");
                else if (!AssignmentAllowed(meta, staff, serviceMap.Dir, serviceMap.Service)) reasons.Add("staff_mapping_or_assignment_missing");
            }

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

            var date = Program.GetString(record, "date");
            var staffPhone = isBlock && staffPhones is not null && staffPhones.TryGetValue(staff, out var mappedPhone) ? mappedPhone : "";
            var service = isBlock ? "Уточнить услугу" : serviceMap!.Service;
            var payload = new JsonObject
            {
                ["action"] = "save",
                ["id"] = "",
                ["source_id"] = sourceId,
                ["import_key"] = "dikidi:rolling:" + date + ":" + sourceId,
                ["date"] = date,
                ["start"] = Program.GetString(record, "start"),
                ["end"] = Program.GetString(record, "end"),
                ["client"] = isBlock ? staff : Program.GetString(record, "client"),
                ["phone"] = isBlock ? staffPhone : Program.GetString(record, "phone"),
                ["dir"] = isBlock ? "" : serviceMap!.Dir,
                ["service"] = service,
                ["services"] = new JsonArray(service),
                ["spec"] = staff,
                ["comment"] = $"DIKIDI ID: {sourceId} · контролируемый перенос · выбранный период",
                ["done"] = 0,
                ["amount"] = null,
                ["pay"] = null,
                ["reward"] = null,
                ["state"] = "",
                ["src"] = "dikidi",
                ["custom_service"] = isBlock,
                ["requires_direction_choice"] = isBlock,
                ["requires_staff_phone"] = isBlock
            };
            plans.Add(new ImportPlan(record, payload, isBlock ? "master_self_booking" : serviceMap!.Kind));
        }
        skipped = new JsonArray(skippedRows.Select(x => (JsonNode?)x).ToArray());
        return plans.OrderBy(x => NodeString(x.Payload, "date"), StringComparer.Ordinal)
            .ThenBy(x => NodeString(x.Payload, "start"), StringComparer.Ordinal)
            .ThenBy(x => x.SourceId, StringComparer.Ordinal).ToList();
    }

    internal static async Task<JsonObject> PanelPrefillRollingMyclioFormAsync(int port, string manageUrl, ImportPlan plan, bool selfTest)
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла перед заполнением формы.");
        await using (var cdp = new CdpClient(new Uri(myclio.Socket)))
        {
            await cdp.ConnectAsync();
            await SelectDayViaUiAsync(cdp, NodeString(plan.Payload, "date"));
        }
        return await PrefillMyclioFormAsync(port, manageUrl, plan, selfTest, neutralDirection: true);
    }

    internal static async Task<JsonObject> PanelPrefillRollingMyclioBatchFormAsync(int port, string manageUrl, ImportPlan plan, bool selfTest)
    {
        if (NodeString(plan.Payload, "dir").Length == 0 || !NodeBoolean(plan.Payload, "direction_confirmed_in_panel"))
            throw new InvalidOperationException("Для пакетного переноса сначала явно выберите направление записи в панели.");
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла перед пакетным переносом.");
        await using (var cdp = new CdpClient(new Uri(myclio.Socket)))
        {
            await cdp.ConnectAsync();
            await SelectDayViaUiAsync(cdp, NodeString(plan.Payload, "date"));
        }
        var result = await PrefillMyclioFormAsync(port, manageUrl, plan, selfTest, neutralDirection: false);
        result["direction_confirmed_by_user_in_panel"] = true;
        return result;
    }

    internal static Task<JsonObject> PanelCompleteRollingPrefillAsync(int port, string manageUrl, ImportPlan plan, bool selfTest) =>
        CompleteMyclioFormAsync(port, manageUrl, plan, selfTest);

    internal static async Task<JsonObject> PanelPrefillRollingUpdateMyclioFormAsync(int port, string manageUrl, ImportPlan plan, bool selfTest)
    {
        var pages = await GetBrowserPagesAsync(port);
        var myclio = pages.FirstOrDefault(x => IsMyclioPage(x.Url, selfTest) && SameManageDocument(x.Url, manageUrl, selfTest))
                     ?? throw new InvalidOperationException("Вкладка MYCLIO исчезла перед подготовкой исправления.");
        await using var cdp = new CdpClient(new Uri(myclio.Socket));
        await cdp.ConnectAsync();
        await SelectDayViaUiAsync(cdp, NodeString(plan.Payload, "original_date"));
        return await PrefillExistingMyclioFormAsync(port, manageUrl, plan, selfTest);
    }

    internal static Task<JsonObject> PanelRecheckRollingPrefillAsync(int port, string manageUrl, ImportPlan plan,
        JsonObject initialDayState, bool selfTest) =>
        RecheckPrefillAsync(port, manageUrl, plan, initialDayState, selfTest, NodeString(plan.Payload, "date"));

    internal static Task<JsonObject> PanelRecheckRollingUpdatePrefillAsync(int port, string manageUrl, ImportPlan plan,
        JsonObject originalDayState, bool selfTest) =>
        RecheckPrefillAsync(port, manageUrl, plan, originalDayState, selfTest, NodeString(plan.Payload, "original_date"));

    internal static Task<JsonObject> PanelReadRollingDayStateViaUiAsync(int port, string manageUrl, bool selfTest, string date) =>
        ReadDayStateViaUiAsync(port, manageUrl, selfTest, date);

    internal static JsonObject PanelSliceTargetState(JsonObject state, string date)
    {
        var items = ItemsOnDate(state, date).Select(x => Clone(x)!.AsObject()).ToList();
        var canonical = string.Join("\n", items.OrderBy(x => NodeString(x, "id"), StringComparer.Ordinal).Select(x => x.ToJsonString()));
        return new JsonObject
        {
            ["ok"] = true,
            ["source"] = "VISIBLE_MYCLIO_UI_ROLLING_DAY_SLICE",
            ["items"] = new JsonArray(items.Select(x => (JsonNode?)x).ToArray()),
            ["snapshot_hash"] = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(canonical)))
        };
    }

    internal static List<JsonObject> PanelItemsOnDate(JsonObject state, string date) => ItemsOnDate(state, date);

    internal static async Task<JsonObject> PanelImportRollingOnceWithRecoveryAsync(int port, string manageUrl, ImportPlan plan,
        JsonObject initialDayState, JsonObject import, bool allowSave, bool selfTest)
    {
        var date = NodeString(plan.Payload, "date");
        var state = allowSave ? Clone(initialDayState)!.AsObject() : await ReadDayStateViaUiAsync(port, manageUrl, selfTest, date);
        var found = FindByMarker(state, plan.SourceId, out var count);
        if (count > 1) throw new InvalidOperationException("В MYCLIO найдено несколько записей с этим DIKIDI ID. Автоматическое продолжение запрещено.");
        var ledgerId = LedgerInternalId(plan.SourceId);
        if (ledgerId.Length > 0 && (found is null || NodeString(found, "id") != ledgerId))
            throw new InvalidOperationException("Локальный журнал уже связывает DIKIDI ID с " + ledgerId + ", но эта запись не подтверждена в MYCLIO. Повторное создание запрещено.");
        if (found is not null)
        {
            if (!MatchesExpected(found, plan)) throw new InvalidOperationException("В MYCLIO уже есть этот DIKIDI ID, но поля изменились. Мост не перезаписывает запись.");
            return new JsonObject
            {
                ["ok"] = true,
                ["duplicate"] = true,
                ["snapshot_hash"] = NodeString(state, "snapshot_hash"),
                ["item"] = Clone(found)
            };
        }
        if (!allowSave) throw new InvalidOperationException("При контрольной повторной проверке запись не найдена. Второе сохранение не выполнялось.");

        import["write_attempted"] = true;
        JsonObject click;
        try { click = await ClickSaveOnceAsync(port, manageUrl, selfTest); }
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
            after = await ReadDayStateViaUiAsync(port, manageUrl, selfTest, date);
            recovered = FindByMarker(after, plan.SourceId, out recoveredCount);
            if (recoveredCount > 1) throw new InvalidOperationException("После сохранения найдено несколько записей с этим DIKIDI ID. Повторное сохранение не выполнялось.");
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

    internal static async Task<JsonObject> PanelReadBackRollingRequiredAsync(int port, string manageUrl, ImportPlan plan,
        string internalId, bool selfTest)
    {
        var state = await ReadDayStateViaUiAsync(port, manageUrl, selfTest, NodeString(plan.Payload, "date"));
        var item = FindByMarker(state, plan.SourceId, out var count);
        if (count != 1 || item is null) throw new InvalidOperationException("Обратное чтение нашло не одну, а " + count + " записей с этим DIKIDI ID.");
        if (NodeString(item, "id") != internalId) throw new InvalidOperationException("Обратное чтение вернуло другой внутренний ID.");
        if (!MatchesExpected(item, plan)) throw new InvalidOperationException("Обратное чтение MYCLIO не совпало с выбранной записью DIKIDI.");
        return new JsonObject
        {
            ["matching_source_marker_count"] = count,
            ["fields_match"] = true,
            ["internal_id"] = internalId,
            ["snapshot_hash"] = NodeString(state, "snapshot_hash"),
            ["item"] = Clone(item)
        };
    }

    internal static ImportPlan PanelBuildUpdatePlan(ImportPlan sourcePlan, JsonObject target, string internalId)
    {
        if (internalId.Length == 0 || NodeString(target, "id") != internalId || NodeBoolean(target, "deleted"))
            throw new InvalidOperationException("Выбранная запись MYCLIO больше не доступна для исправления.");
        var payload = Clone(sourcePlan.Payload)!.AsObject();
        payload["id"] = internalId;
        payload["original_date"] = NodeString(target, "date");
        if (NodeString(payload, "dir").Length == 0) payload["dir"] = NodeString(target, "dir");
        payload["preserve_financial"] = true;
        payload["amount"] = Clone(target["amount"]);
        payload["pay"] = Clone(target["pay"]);
        payload["reward"] = Clone(target["reward"]);
        payload["done"] = 0;
        payload["state"] = "";
        var oldComment = NodeString(target, "comment").Trim();
        if (oldComment.Length > 0 && !oldComment.StartsWith("DIKIDI ID:", StringComparison.Ordinal))
        {
            var suffix = " · прежний комментарий MYCLIO: " + oldComment;
            var comment = NodeString(payload, "comment") + suffix;
            payload["comment"] = comment.Length <= 500 ? comment : comment[..500];
        }
        return new ImportPlan(sourcePlan.Source, payload, sourcePlan.MappingKind + "+confirmed_update");
    }

    private static JsonObject? PanelFindByInternalId(JsonObject state, string internalId)
    {
        var matches = state["items"]?.AsArray().OfType<JsonObject>()
            .Where(x => !NodeBoolean(x, "deleted") && NodeString(x, "id") == internalId).ToList() ?? new List<JsonObject>();
        if (matches.Count > 1) throw new InvalidOperationException("В MYCLIO обнаружено несколько активных записей с одним внутренним ID.");
        return matches.Count == 1 ? Clone(matches[0])!.AsObject() : null;
    }

    internal static async Task<JsonObject> PanelUpdateRollingOnceWithRecoveryAsync(int port, string manageUrl, ImportPlan plan,
        JsonObject import, bool selfTest)
    {
        var internalId = NodeString(plan.Payload, "id");
        var originalDate = NodeString(plan.Payload, "original_date");
        var targetDate = NodeString(plan.Payload, "date");
        if (internalId.Length == 0 || originalDate.Length == 0) throw new InvalidOperationException("Не задана существующая запись MYCLIO для исправления.");
        // RecheckPrefillAsync уже подтвердил выбранный ID и неизменный состав исходного дня.
        // Не открываем другие карточки здесь: это закрыло бы подготовленную форму до Save.
        // ClickSaveOnceAsync повторно проверяет тот же internal ID непосредственно перед save.click().
        import["write_attempted"] = true;
        JsonObject click;
        try { click = await ClickSaveOnceAsync(port, manageUrl, selfTest, internalId); }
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
        JsonObject? after = null;
        for (var attempt = 0; attempt < 50; attempt++)
        {
            after = await ReadDayStateViaUiAsync(port, manageUrl, selfTest, targetDate);
            recovered = PanelFindByInternalId(after, internalId);
            if (recovered is not null && MatchesExpected(recovered, plan)) break;
            await Task.Delay(300);
        }
        if (recovered is null || after is null)
            throw new InvalidOperationException("MYCLIO не подтвердила исправление через интерфейс. Повторное нажатие «Сохранить» НЕ выполнялось; проверьте запись вручную.");
        if (!MatchesExpected(recovered, plan))
        {
            import["update_last_observed_item"] = Clone(recovered);
            import["update_expected_payload"] = Clone(plan.Payload);
            throw new InvalidOperationException("Запись MYCLIO найдена, но поля после исправления отличаются. Повторное сохранение не выполнялось.");
        }
        if (originalDate != targetDate)
        {
            var oldDay = await ReadDayStateViaUiAsync(port, manageUrl, selfTest, originalDate);
            if (PanelFindByInternalId(oldDay, internalId) is not null)
                throw new InvalidOperationException("После изменения даты запись осталась и в прежнем дне. Повторное сохранение не выполнялось.");
        }
        var unknown = NodeBoolean(click, "dispatch_result_unknown") || !NodeBoolean(click, "card_closed");
        return new JsonObject
        {
            ["ok"] = true,
            ["updated"] = true,
            ["recovered_after_unknown"] = unknown,
            ["retry_sent"] = false,
            ["save_button_click_calls"] = 1,
            ["save_button_clicks"] = NodeBoolean(click, "save_click_dispatched") ? 1 : 0,
            ["ui_save"] = click,
            ["snapshot_hash"] = NodeString(after, "snapshot_hash"),
            ["item"] = Clone(recovered)
        };
    }

    internal static async Task<JsonObject> PanelReadBackRollingUpdateRequiredAsync(int port, string manageUrl, ImportPlan plan,
        string internalId, bool selfTest)
    {
        var state = await ReadDayStateViaUiAsync(port, manageUrl, selfTest, NodeString(plan.Payload, "date"));
        var item = PanelFindByInternalId(state, internalId)
                   ?? throw new InvalidOperationException("Обратное чтение не нашло исправленную запись с прежним внутренним ID.");
        if (!MatchesExpected(item, plan)) throw new InvalidOperationException("Обратное чтение MYCLIO не совпало с подтверждённым исправлением.");
        return new JsonObject
        {
            ["same_internal_id"] = true,
            ["fields_match"] = true,
            ["internal_id"] = internalId,
            ["snapshot_hash"] = NodeString(state, "snapshot_hash"),
            ["item"] = Clone(item)
        };
    }

    internal static void PanelWriteLedgerAfterUpdate(ImportPlan plan, string internalId) => WriteLedgerAfterUpdate(plan, internalId);

    internal static bool PanelRollingWriteAllowed(ImportPlan plan, bool selfTest)
    {
        var payload = plan.Payload;
        if (plan.SourceId.Length == 0 || NodeString(payload, "date").Length == 0 || NodeString(payload, "start").Length == 0 ||
            NodeString(payload, "end").Length == 0 || NodeString(payload, "client").Length == 0 ||
            NodeString(payload, "service").Length == 0 || NodeString(payload, "spec").Length == 0) return false;
        if (NodeBoolean(payload, "requires_staff_phone") && NodeString(payload, "phone").Length == 0) return false;
        if (!NodeBoolean(payload, "preserve_financial") && (payload["amount"] is not null || payload["pay"] is not null || payload["reward"] is not null)) return false;
        return true;
    }

    internal static string PanelRollingConfirmPhrase(bool selfTest) => "СОХРАНИТЬ ОДНУ ЗАПИСЬ";

    internal static ImportPlan PanelBuildDikidiCreatePlan(JsonObject entry)
    {
        if (NodeString(entry, "direction") != "myclio_to_dikidi" || NodeString(entry, "kind") != "new")
            throw new InvalidOperationException("Запись больше не доступна для переноса из MYCLIO в DIKIDI.");
        var source = new JsonObject
        {
            ["source_id"] = NodeString(entry, "myclio_id"),
            ["record_type"] = "booking",
            ["date"] = NodeString(entry, "date"),
            ["start"] = NodeString(entry, "start"),
            ["end"] = NodeString(entry, "end"),
            ["client"] = NodeString(entry, "client"),
            ["phone"] = NodeString(entry, "phone"),
            ["service"] = NodeString(entry, "service"),
            ["staff"] = NodeString(entry, "staff"),
            ["status"] = "planned",
            ["details_read"] = true,
            ["details_status"] = "read"
        };
        using var document = JsonDocument.Parse(source.ToJsonString());
        var id = NodeString(entry, "myclio_id");
        var payload = new JsonObject
        {
            ["source_id"] = id,
            ["myclio_id"] = id,
            ["direction"] = "myclio_to_dikidi",
            ["date"] = source["date"]!.GetValue<string>(),
            ["start"] = source["start"]!.GetValue<string>(),
            ["end"] = source["end"]!.GetValue<string>(),
            ["client"] = source["client"]!.GetValue<string>(),
            ["phone"] = source["phone"]!.GetValue<string>(),
            ["service"] = source["service"]!.GetValue<string>(),
            ["spec"] = source["staff"]!.GetValue<string>(),
            ["comment"] = $"MYCLIO ID: {id} · контролируемый перенос · выбранный период",
            ["done"] = 0,
            ["state"] = "",
            ["amount"] = null,
            ["pay"] = null,
            ["reward"] = null
        };
        return new ImportPlan(document.RootElement.Clone(), payload, "myclio_to_dikidi_visible_ui");
    }

    internal static bool PanelDikidiWriteAllowed(ImportPlan plan)
    {
        var p = plan.Payload;
        return plan.SourceId.Length > 0 && NodeString(p, "direction") == "myclio_to_dikidi" &&
               new[] { "date", "start", "end", "client", "service", "spec" }.All(x => NodeString(p, x).Length > 0) &&
               p["amount"] is null && p["pay"] is null && p["reward"] is null && NodeInt(p, "done") == 0;
    }

    private static async Task<BrowserPage> FindDikidiWritePageAsync(int port, bool selfTest, bool requireAdd = true)
    {
        var pages = await GetBrowserPagesAsync(port);
        foreach (var page in pages.Where(x => Program.IsDikidiJournalPage(x.Url, selfTest)))
        {
            try
            {
                await using var cdp = new CdpClient(new Uri(page.Socket));
                await cdp.ConnectAsync();
                var state = await cdp.EvaluateAsync("""
                (() => {
                  const visible=e=>{if(!e)return false;const s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;};
                  const add=document.getElementById('journal-add')||Array.from(document.querySelectorAll('button,a,[role="button"]')).filter(visible).filter(e=>!e.closest('[role="dialog"],dialog[open],#record-dialog')).find(e=>{const t=String(e.innerText||e.textContent||'').replace(/\s+/g,' ').trim();return t==='+'||/^(?:новая запись|добавить запись|добавить)$/i.test(t);});
                  let form=document.getElementById('journal-create-form');
                  if(!visible(form))form=Array.from(document.querySelectorAll('form,[role="dialog"],dialog[open]')).filter(visible).filter(e=>e.id!=='record-dialog').find(e=>e.querySelector('input[name="date"],#dc-date')&&e.querySelector('input[name="client"],#dc-client'));
                  return {ready:!!add,formOpen:visible(form),captcha:!!document.querySelector('iframe[src*="captcha" i],[class*="captcha" i],[id*="captcha" i]')};
                })()
                """);
                if (Program.GetBoolean(state, "captcha"))
                    throw new InvalidOperationException("DIKIDI показывает CAPTCHA или ограничение. Мост не обходит его; создание остановлено.");
                if (requireAdd ? Program.GetBoolean(state, "ready") : Program.GetBoolean(state, "formOpen")) return page;
            }
            catch (InvalidOperationException) { throw; }
            catch { }
        }
        throw new InvalidOperationException(requireAdd
            ? "В открытом журнале DIKIDI не найдена видимая кнопка «+» / «Новая запись». Откройте «Журнал записей» и проверьте интерфейс; создание не запускалось."
            : "Подготовленная видимая форма DIKIDI не найдена при повторной проверке. Save не выполнялся.");
    }

    private static string DikidiFormScript(ImportPlan plan, bool open) => $$"""
    (() => {
      const p={{plan.Payload.ToJsonString()}};
      const visible=e=>{if(!e)return false;const s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;};
      const compact=v=>String(v??'').replace(/\s+/g,' ').trim();
      if(!location.pathname.toLowerCase().includes('/journal'))return {ok:false,error:'Это не страница журнала DIKIDI'};
      if(document.querySelector('iframe[src*="captcha" i],[class*="captcha" i],[id*="captcha" i]'))return {ok:false,error:'CAPTCHA или ограничение DIKIDI; обход запрещён'};
      if({{(open ? "true" : "false")}}){
        const add=document.getElementById('journal-add')||Array.from(document.querySelectorAll('button,a,[role="button"]')).filter(visible).filter(e=>!e.closest('[role="dialog"],dialog[open],#record-dialog')).find(e=>{const t=compact(e.innerText||e.textContent);return t==='+'||/^(?:новая запись|добавить запись|добавить)$/i.test(t);});
        if(!add)return {ok:false,error:'Не найдена видимая кнопка создания записи DIKIDI'};
        add.click();
      }
      let form=document.getElementById('journal-create-form');
      if(!visible(form)){
        form=Array.from(document.querySelectorAll('form,[role="dialog"],dialog[open]')).filter(visible).filter(e=>e.id!=='record-dialog').find(e=>e.querySelector('input[name="date"],input[id="dc-date"]')&&e.querySelector('input[name="client"],input[id="dc-client"]'));
      }
      if(!visible(form))return {ok:false,error:'После «+» не открылась распознанная видимая форма новой записи DIKIDI'};
      const selectors={
        date:['#dc-date','input[name="date"]'],start:['#dc-start','input[name="start"]','input[name="time"]'],
        end:['#dc-end','input[name="end"]'],duration:['#dc-duration','input[name="duration"]','select[name="duration"]'],
        client:['#dc-client','input[name="client"]'],phone:['#dc-phone','input[name="phone"]','input[type="tel"]'],
        service:['#dc-service','[name="service"]'],staff:['#dc-staff','[name="staff"]','[name="master"]'],
        comment:['#dc-comment','textarea[name="comment"]']
      };
      const controls={};
      for(const [name,list] of Object.entries(selectors)){
        for(const selector of list){
          const el=form.querySelector(selector);
          if(el){controls[name]=el;break;}
        }
      }
      const required=['date','start','client','service','staff'];
      if(!controls.end&&!controls.duration)required.push('end');
      const missing=required.filter(x=>!controls[x]);
      if(missing.length)return {ok:false,error:'В форме DIKIDI не распознаны поля: '+missing.join(', '),missing};
      const set=(el,value)=>{
        if(el.tagName==='SELECT'){
          const option=Array.from(el.options).find(o=>String(o.value)===String(value)||compact(o.textContent)===compact(value));
          if(!option)throw Error('Нет точного значения «'+value+'» в поле '+(el.name||el.id));
          el.value=option.value;
        }else el.value=String(value??'');
        el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));
      };
      const value=name=>{
        const el=controls[name];if(!el)return '';
        return el.tagName==='SELECT'?compact(el.selectedOptions[0]?.textContent):String(el.value??'');
      };
      try{
        set(controls.date,p.date);set(controls.start,p.start);
        if(controls.end)set(controls.end,p.end);else{
          const a=p.start.split(':').map(Number),b=p.end.split(':').map(Number),minutes=b[0]*60+b[1]-a[0]*60-a[1];
          set(controls.duration,String(minutes));
        }
        set(controls.client,p.client);if(controls.phone)set(controls.phone,p.phone||'');
        set(controls.service,p.service);set(controls.staff,p.spec);if(controls.comment)set(controls.comment,p.comment);
        const actual={date:value('date'),start:value('start'),end:value('end'),duration:value('duration'),client:value('client'),phone:value('phone'),service:value('service'),spec:value('staff'),comment:value('comment')};
        const mismatch=[];
        for(const field of ['date','start','client','service'])if(actual[field]!==String(p[field]||''))mismatch.push(field);
        if(actual.spec!==String(p.spec||''))mismatch.push('staff');
        if(controls.end&&actual.end!==p.end)mismatch.push('end');
        if(controls.phone&&actual.phone!==String(p.phone||''))mismatch.push('phone');
        if(controls.comment&&actual.comment!==String(p.comment||''))mismatch.push('comment');
        if(mismatch.length)return {ok:false,error:'Поля DIKIDI не сохранили точные значения: '+mismatch.join(', '),actual};
        const save=form.querySelector('#dc-save')||Array.from(form.querySelectorAll('button[type="submit"],button,input[type="submit"]')).filter(visible).find(e=>/^(?:сохранить|создать|добавить)$/i.test(compact(e.innerText||e.value)));
        if(!save||save.disabled)return {ok:false,error:'Кнопка сохранения новой записи DIKIDI недоступна'};
        return {ok:true,visible_ui_form:true,saved:false,actual,save_present:true};
      }catch(e){return {ok:false,error:String(e.message||e)};}
    })()
    """;

    private static async Task<JsonObject> RunDikidiFormAsync(int port, bool selfTest, ImportPlan plan, bool open)
    {
        var page = await FindDikidiWritePageAsync(port, selfTest, requireAdd: open);
        await using var cdp = new CdpClient(new Uri(page.Socket));
        await cdp.ConnectAsync();
        if (open)
        {
            await cdp.PressEscapeAsync();
            await Task.Delay(750);
        }
        JsonElement result = default;
        for (var attempt = 0; attempt < 30; attempt++)
        {
            result = await cdp.EvaluateAsync(DikidiFormScript(plan, open && attempt == 0));
            if (Program.GetBoolean(result, "ok")) break;
            await Task.Delay(150);
        }
        if (!Program.GetBoolean(result, "ok"))
            throw new InvalidOperationException("Форма DIKIDI не подготовлена: " + Program.GetString(result, "error") + " Сохранение не выполнялось.");
        if (open) await ActivatePageAsync(port, page.Id);
        var report = JsonNode.Parse(result.GetRawText())!.AsObject();
        report["production_form"] = !selfTest;
        return report;
    }

    internal static async Task<JsonObject> PanelPrepareDikidiCreateFormAsync(int port, bool selfTest, ImportPlan plan)
    {
        if (!PanelDikidiWriteAllowed(plan)) throw new InvalidOperationException("Запись MYCLIO не содержит обязательных полей для DIKIDI.");
        var before = await Program.CaptureDikidiDateAsync(port, selfTest, NodeString(plan.Payload, "date"), 500);
        var existing = FindDikidiMatches(before, plan).ToList();
        if (existing.Count > 0) throw new InvalidOperationException("Перед подготовкой в DIKIDI уже найдена такая же запись. Обновите реестр; создание не выполнялось.");
        var beforeIds = before.SelectMany(x => Program.GetRecords(x.Local)).Select(x => Program.GetString(x, "source_id"))
            .Where(x => x.Length > 0).Distinct(StringComparer.Ordinal).OrderBy(x => x, StringComparer.Ordinal).ToArray();
        plan.Payload["before_dikidi_ids"] = new JsonArray(beforeIds.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());
        return await RunDikidiFormAsync(port, selfTest, plan, true);
    }

    internal static Task<JsonObject> PanelRecheckDikidiCreateFormAsync(int port, bool selfTest, ImportPlan plan) =>
        RunDikidiFormAsync(port, selfTest, plan, false);

    internal static async Task<JsonObject> PanelCreateDikidiOnceWithRecoveryAsync(int port, bool selfTest, ImportPlan plan)
    {
        if (!PanelDikidiWriteAllowed(plan)) throw new InvalidOperationException("План создания DIKIDI неполон или содержит финансовые поля.");
        var page = await FindDikidiWritePageAsync(port, selfTest, requireAdd: false);
        await ActivatePageAsync(port, page.Id);
        await using var cdp = new CdpClient(new Uri(page.Socket));
        await cdp.ConnectAsync();
        var click = new JsonObject();
        try
        {
            var dispatched = await cdp.EvaluateAsync("""
            (() => {
              const form=document.getElementById('journal-create-form')||Array.from(document.querySelectorAll('form,[role="dialog"],dialog[open]')).find(e=>e.id!=='record-dialog'&&e.querySelector('input[name="date"],#dc-date'));
              if(!form)return {dispatched:false,error:'Форма новой записи DIKIDI закрылась'};
              const visible=e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;};
              const save=form.querySelector('#dc-save')||Array.from(form.querySelectorAll('button[type="submit"],button,input[type="submit"]')).filter(visible).find(e=>/^(?:сохранить|создать|добавить)$/i.test(String(e.innerText||e.value||'').replace(/\s+/g,' ').trim()));
              if(!save||save.disabled)return {dispatched:false,error:'Кнопка сохранения DIKIDI недоступна'};
              save.click();return {dispatched:true};
            })()
            """);
            click["save_click_dispatched"] = Program.GetBoolean(dispatched, "dispatched");
            click["dispatch_result_unknown"] = false;
            if (!Program.GetBoolean(dispatched, "dispatched"))
                click["error"] = Program.GetString(dispatched, "error");
        }
        catch (Exception ex)
        {
            click["save_click_dispatched"] = false;
            click["dispatch_result_unknown"] = true;
            click["error_type"] = ex.GetType().Name;
        }
        if (!NodeBoolean(click, "save_click_dispatched") && !NodeBoolean(click, "dispatch_result_unknown"))
            throw new InvalidOperationException("Save DIKIDI не отправлен: " + NodeString(click, "error") + " Повторное нажатие не выполнялось.");

        if (NodeBoolean(click, "save_click_dispatched"))
        {
            var closed = false;
            for (var attempt = 0; attempt < 12 && !closed; attempt++)
            {
                await Task.Delay(100);
                try
                {
                    var state = await cdp.EvaluateAsync("""
                    (() => {
                      const visible=e=>{if(!e)return false;const s=getComputedStyle(e),r=e.getBoundingClientRect();return s.display!=='none'&&s.visibility!=='hidden'&&r.width>0&&r.height>0;};
                      let form=document.getElementById('journal-create-form');
                      if(!visible(form))form=Array.from(document.querySelectorAll('form,[role="dialog"],dialog[open]')).filter(visible).find(e=>e.id!=='record-dialog'&&e.querySelector('input[name="date"],#dc-date'));
                      return {closed:!visible(form)};
                    })()
                    """);
                    closed = Program.GetBoolean(state, "closed");
                }
                catch { break; }
            }
            click["card_closed"] = closed;
            click["dispatch_result_unknown"] = !closed;
        }

        var beforeIds = plan.Payload["before_dikidi_ids"]?.AsArray().Select(x => x?.GetValue<string>() ?? "").ToHashSet(StringComparer.Ordinal)
                        ?? new HashSet<string>(StringComparer.Ordinal);
        for (var attempt = 0; attempt < 30; attempt++)
        {
            await Task.Delay(400);
            var after = await Program.CaptureDikidiDateAsync(port, selfTest, NodeString(plan.Payload, "date"), 500);
            var matches = FindDikidiMatches(after, plan).Where(x => !beforeIds.Contains(Program.GetString(x, "source_id"))).ToList();
            if (matches.Count > 1) throw new InvalidOperationException("После Save в DIKIDI найдено несколько подходящих новых записей. Повторное сохранение не выполнялось.");
            if (matches.Count == 1)
            {
                var created = matches[0];
                var id = Program.GetString(created, "source_id");
                if (id.Length == 0) throw new InvalidOperationException("Новая запись DIKIDI найдена без ID. Повторное сохранение не выполнялось.");
                var unknown = NodeBoolean(click, "dispatch_result_unknown") || !NodeBoolean(click, "card_closed");
                return new JsonObject
                {
                    ["ok"] = true,
                    ["created"] = true,
                    ["duplicate"] = false,
                    ["recovered_after_unknown"] = unknown,
                    ["retry_sent"] = false,
                    ["save_button_click_calls"] = 1,
                    ["save_button_clicks"] = NodeBoolean(click, "save_click_dispatched") ? 1 : 0,
                    ["ui_save"] = click,
                    ["dikidi_id"] = id,
                    ["creation_observed_in_visible_journal"] = true,
                    ["read_back_verified"] = false,
                    ["item"] = RollingSync.SourceRecord(created)
                };
            }
        }
        throw new InvalidOperationException("DIKIDI не подтвердила новую запись через видимый журнал и read-back. Повторный Save НЕ выполнялся; проверьте журнал вручную.");
    }

    internal static async Task<JsonObject> PanelReadBackDikidiRequiredAsync(int port, bool selfTest, ImportPlan plan, string dikidiId)
    {
        var scans = await Program.CaptureDikidiDateAsync(port, selfTest, NodeString(plan.Payload, "date"), 500);
        var all = scans.SelectMany(x => Program.GetRecords(x.Local)).Where(x => Program.GetString(x, "source_id") == dikidiId).ToList();
        var groups = all.GroupBy(x => Program.GetString(x, "source_id"), StringComparer.Ordinal).ToList();
        if (groups.Count != 1 || all.Count == 0) throw new InvalidOperationException("Read-back не нашёл подтверждённый DIKIDI ID.");
        var matches = FindDikidiMatches(scans, plan);
        if (matches.Count != 1 || Program.GetString(matches[0], "source_id") != dikidiId)
            throw new InvalidOperationException("Read-back нашёл несколько одинаковых новых записей DIKIDI или другой ID. Результат не подтверждён; повторный Save и автоматическое удаление не выполнялись.");
        return new JsonObject { ["dikidi_id"] = dikidiId, ["fields_match"] = true, ["read_back_verified"] = true };
    }

    private static List<JsonElement> FindDikidiMatches(IReadOnlyList<ScanResult> scans, ImportPlan plan)
    {
        return scans.SelectMany(x => Program.GetRecords(x.Local))
            .Where(x => Program.GetString(x, "record_type") == "booking" && Program.GetString(x, "status") == "planned" &&
                        Program.GetBoolean(x, "details_read") && !Program.GetBoolean(x, "review_required") && DikidiFieldsMatch(x, plan))
            .GroupBy(x => Program.GetString(x, "source_id"), StringComparer.Ordinal).Select(x => x.First()).ToList();
    }

    private static bool DikidiFieldsMatch(JsonElement record, ImportPlan plan)
    {
        foreach (var field in new[] { "date", "start", "end", "service" })
            if (Program.GetString(record, field) != NodeString(plan.Payload, field)) return false;
        if (NormalizeDikidiText(Program.GetString(record, "client")) != NormalizeDikidiText(NodeString(plan.Payload, "client")) ||
            NormalizeDikidiText(Program.GetString(record, "staff")) != NormalizeDikidiText(NodeString(plan.Payload, "spec"))) return false;
        return NormalizeDikidiPhone(Program.GetString(record, "phone")) == NormalizeDikidiPhone(NodeString(plan.Payload, "phone"));
    }

    private static string NormalizeDikidiText(string value) => string.Join(' ', value.Trim().Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries)).ToUpperInvariant();
    private static string NormalizeDikidiPhone(string value)
    {
        var digits = new string(value.Where(char.IsDigit).ToArray());
        if (digits.Length == 11 && digits.StartsWith('8')) digits = "7" + digits[1..];
        return digits;
    }
}
