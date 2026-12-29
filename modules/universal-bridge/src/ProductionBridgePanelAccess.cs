using System.Text.Json;
using System.Text.Json.Nodes;

namespace MyclioSafeInbound;

/// <summary>
/// Узкий адаптер между проверенным консольным POC 6.2 и постоянной панелью 7.0.
/// Сама логика чтения, заполнения, сохранения и восстановления не дублируется.
/// </summary>
internal static partial class ProductionBridge
{
    internal const string PanelVersion = "7.3";
    internal static string PanelTargetDate => TargetDate;
    internal static string PanelTargetDateRu => TargetDateRu;
    internal static string PanelConfirmPhrase => ConfirmPhrase;
    internal static string PanelProductionManageUrl => ProductionManageUrl;
    internal static string PanelProductionContentUrl => ProductionContentUrl;

    internal static void PanelConfigureDataRoot(string dataRoot)
    {
        _dataRoot = dataRoot;
        _ledgerPath = Path.Combine(dataRoot, "production-import-ledger.json");
    }

    internal static Task<BrowserLaunch> PanelPrepareBrowserAsync(string dataRoot, string profile, string manageUrl, string dikidiUrl, bool selfTest) =>
        PrepareBrowserAsync(dataRoot, profile, manageUrl, dikidiUrl, selfTest);

    internal static Task PanelEnsureTabsAsync(int port, string manageUrl, string dikidiUrl, bool selfTest) =>
        EnsureTabsAsync(port, manageUrl, dikidiUrl, selfTest);

    internal static Task PanelRequireMyclioReadyAsync(int port, string manageUrl, bool selfTest) =>
        RequireMyclioReadyAsync(port, manageUrl, selfTest);

    internal static Task<JsonObject> PanelReadTargetDayStateViaUiAsync(int port, string manageUrl, bool selfTest) =>
        ReadTargetDayStateViaUiAsync(port, manageUrl, selfTest);

    internal static Task<JsonElement> PanelGetContentAsync(HttpClient http, string contentUrl) =>
        GetContentAsync(http, contentUrl);

    internal static Task<JsonObject> PanelBuildUiMetaAsync(int port, string manageUrl, List<ScanResult> scans, JsonElement content, bool selfTest) =>
        BuildUiMetaAsync(port, manageUrl, scans, content, selfTest);

    internal static List<ImportPlan> PanelBuildPlans(List<ScanResult> scans, JsonElement content, JsonObject meta, out JsonArray skipped) =>
        BuildPlans(scans, content, meta, out skipped);

    internal static JsonObject PanelPlanReport(ImportPlan plan) => PlanReport(plan);

    internal static Task<JsonObject> PanelPrefillMyclioFormAsync(int port, string manageUrl, ImportPlan plan, bool selfTest) =>
        PrefillMyclioFormAsync(port, manageUrl, plan, selfTest);

    internal static Task<JsonObject> PanelRecheckPrefillAsync(int port, string manageUrl, ImportPlan plan, JsonObject initialState, bool selfTest) =>
        RecheckPrefillAsync(port, manageUrl, plan, initialState, selfTest);

    internal static Task<JsonObject> PanelImportOnceWithRecoveryAsync(int port, string manageUrl, ImportPlan plan,
        JsonObject initialState, JsonObject import, bool allowSave, bool selfTest) =>
        ImportOnceWithRecoveryAsync(port, manageUrl, plan, initialState, import, allowSave, selfTest);

    internal static Task<JsonObject> PanelReadBackRequiredAsync(int port, string manageUrl, ImportPlan plan, string internalId, bool selfTest) =>
        ReadBackRequiredAsync(port, manageUrl, plan, internalId, selfTest);

    internal static void PanelWriteLedger(ImportPlan plan, string internalId) => WriteLedger(plan, internalId);

    internal static Task<JsonObject> PanelVerifyMyclioUiAsync(int port, string manageUrl, ImportPlan plan, string internalId,
        bool selfTest, string outputDirectory, string stamp) =>
        VerifyMyclioUiAsync(port, manageUrl, plan, internalId, selfTest, outputDirectory, stamp);

    internal static Task<JsonObject> PanelDescribeBrowserAsync(int port, string manageUrl, bool selfTest) =>
        DescribeBrowserAsync(port, manageUrl, selfTest);

    internal static Task<IReadOnlyList<BrowserPage>> PanelGetBrowserPagesAsync(int port) => GetBrowserPagesAsync(port);
    internal static Task PanelCreatePageAsync(int port, string url) => CreatePageAsync(port, url);
    internal static Task PanelActivatePageAsync(int port, string id) => ActivatePageAsync(port, id);
    internal static Task PanelWaitForBrowserCloseAsync(int port) => WaitForBrowserCloseAsync(port);

    internal static string PanelSkipReason(string code) => SkipReason(code);
    internal static string PanelNodeString(JsonObject? item, string name) => NodeString(item, name);
    internal static int PanelNodeInt(JsonObject? item, string name) => NodeInt(item, name);
    internal static bool PanelNodeBoolean(JsonObject? item, string name) => NodeBoolean(item, name);
    internal static JsonNode? PanelClone(JsonNode? node) => Clone(node);
    internal static List<JsonObject> PanelItemsOnTarget(JsonObject state) => ItemsOnTarget(state);
    internal static string? PanelTryMarkerSource(JsonObject item) => TryMarkerSource(item);
}
