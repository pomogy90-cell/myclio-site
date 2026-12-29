using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Logging;

namespace MyclioSafeInbound;

internal sealed record ApiResult(JsonObject Body, int Status = 200, bool Abort = false, bool Malformed = false);

internal sealed class StagingServer : IAsyncDisposable
{
    private readonly string _dataDirectory;
    private readonly bool _selfTest;
    private readonly bool _dropFirstSaveResponse;
    private readonly object _sync = new();
    private readonly int _port;
    private WebApplication? _app;
    private bool _dropConsumed;
    private int _saveRequests;
    private int _createdRecords;
    private int _updatedRecords;
    private int _duplicateRequests;
    private int _http404;

    internal StagingServer(string dataRoot, bool selfTest)
    {
        _selfTest = selfTest;
        _dropFirstSaveResponse = selfTest && Environment.GetEnvironmentVariable("MYCLIO_STAGE_DROP_SAVE_RESPONSE_ONCE") == "1";
        _dataDirectory = Path.Combine(dataRoot, "myclio-staging");
        _port = Program.GetFreePort();
        Token = Guid.NewGuid().ToString("N");
    }

    internal string Token { get; }
    internal string BaseUrl => $"http://127.0.0.1:{_port}/";
    internal string ManageUrl => BaseUrl + "app/manage.html";
    private string BookingsPath => Path.Combine(_dataDirectory, "bookings.json");
    private string LedgerPath => Path.Combine(_dataDirectory, "import-ledger.json");
    private string EventsPath => Path.Combine(_dataDirectory, "manage-events.json");
    private string HistoryPath => Path.Combine(_dataDirectory, "manage-history.jsonl");

    internal async Task StartAsync()
    {
        Directory.CreateDirectory(_dataDirectory);
        EnsureStorage();

        var builder = WebApplication.CreateBuilder(new WebApplicationOptions
        {
            Args = [],
            EnvironmentName = "Production",
            ContentRootPath = AppContext.BaseDirectory
        });
        builder.Logging.ClearProviders();
        builder.WebHost.UseKestrel(options =>
        {
            options.Listen(IPAddress.Loopback, _port);
            options.Limits.MaxRequestBodySize = 1024 * 1024;
        });
        _app = builder.Build();
        _app.MapMethods("/api/manage.php", ["GET", "POST"], HandleApiAsync);
        _app.MapGet("/", context =>
        {
            context.Response.Redirect("/app/manage.html", false);
            return Task.CompletedTask;
        });
        _app.MapMethods("/{**path}", ["GET", "HEAD"], ServeStaticAsync);
        await _app.StartAsync();
    }

    private void EnsureStorage()
    {
        if (!File.Exists(BookingsPath)) WriteJsonAtomic(BookingsPath, new JsonObject
        {
            ["version"] = 0,
            ["seq"] = 0,
            ["items"] = new JsonArray()
        });
        if (!File.Exists(LedgerPath)) WriteJsonAtomic(LedgerPath, new JsonObject
        {
            ["version"] = 1,
            ["items"] = new JsonObject()
        });
        if (!File.Exists(EventsPath)) WriteJsonAtomic(EventsPath, new JsonObject
        {
            ["seq"] = 0,
            ["items"] = new JsonArray()
        });
        WriteJsonAtomic(Path.Combine(_dataDirectory, "manage-meta.json"), BuildMeta());
    }

    private async Task ServeStaticAsync(HttpContext context)
    {
        var path = context.Request.Path.Value?.TrimStart('/') ?? "";
        if (path.Length == 0) path = "app/manage.html";
        if (path.Contains("..", StringComparison.Ordinal) || !path.All(c => char.IsAsciiLetterOrDigit(c) || c is '/' or '.' or '-' or '_'))
        {
            await WriteTextAsync(context, "Bad path", 400);
            return;
        }
        if (path == "favicon.ico")
        {
            context.Response.StatusCode = 204;
            return;
        }

        var resourceName = "staging/" + path;
        var assembly = typeof(StagingServer).Assembly;
        await using var stream = assembly.GetManifestResourceStream(resourceName);
        if (stream is null)
        {
            lock (_sync) _http404++;
            await WriteTextAsync(context, "Not found", 404);
            return;
        }

        context.Response.Headers.CacheControl = "no-store";
        context.Response.ContentType = ContentType(path);
        if (context.Request.Method == "HEAD") return;
        if (path == "app/manage.html")
        {
            using var reader = new StreamReader(stream, Encoding.UTF8);
            var html = await reader.ReadToEndAsync();
            await WriteTextAsync(context, html.Replace("__STAGING_TOKEN__", Token, StringComparison.Ordinal), 200, "text/html; charset=utf-8");
            return;
        }
        await stream.CopyToAsync(context.Response.Body);
    }

    private static string ContentType(string path) => Path.GetExtension(path).ToLowerInvariant() switch
    {
        ".html" => "text/html; charset=utf-8",
        ".js" => "text/javascript; charset=utf-8",
        ".css" => "text/css; charset=utf-8",
        ".json" or ".webmanifest" => "application/json; charset=utf-8",
        ".jpg" or ".jpeg" => "image/jpeg",
        ".png" => "image/png",
        ".webp" => "image/webp",
        _ => "application/octet-stream"
    };

    private async Task HandleApiAsync(HttpContext context)
    {
        JsonObject body = new();
        if (context.Request.Method == "POST")
        {
            try
            {
                using var document = await JsonDocument.ParseAsync(context.Request.Body);
                if (document.RootElement.ValueKind == JsonValueKind.Object)
                    body = JsonNode.Parse(document.RootElement.GetRawText())!.AsObject();
            }
            catch (JsonException)
            {
                await WriteJsonAsync(context, new ApiResult(new JsonObject { ["ok"] = false, ["err"] = "Некорректный JSON." }, 400));
                return;
            }
        }

        if (!string.Equals(context.Request.Headers["X-Token"].ToString(), Token, StringComparison.Ordinal))
        {
            await WriteJsonAsync(context, new ApiResult(new JsonObject { ["ok"] = false, ["err"] = "Нужна авторизация тестового контура." }, 401));
            return;
        }

        var action = context.Request.Method == "GET"
            ? context.Request.Query["action"].ToString()
            : NodeString(body, "action");
        ApiResult result;
        lock (_sync)
        {
            result = action switch
            {
                "whoami" => new(new JsonObject { ["ok"] = true, ["name"] = "Тестовый владелец", ["role"] = "owner" }),
                "state" => State(context.Request.Query["since"].ToString()),
                "events" => Events(context.Request.Query["since"].ToString()),
                "history" => History(),
                "leads" => new(new JsonObject { ["ok"] = true, ["leads"] = new JsonArray() }),
                "meta" => new(new JsonObject { ["ok"] = true, ["meta"] = BuildMeta() }),
                "logout" => new(new JsonObject { ["ok"] = true }),
                "save" when context.Request.Method == "POST" => Save(body),
                "save_meta" or "delete" or "cash_opening" or "cash_deposit" or "cash_payout" or "lead_done" or "lead_delete" =>
                    new(new JsonObject { ["ok"] = false, ["err"] = "Это действие отключено в изолированном тесте моста." }, 403),
                _ => new(new JsonObject { ["ok"] = false, ["err"] = "Действие не поддерживается изолированным тестом." }, 404)
            };
        }

        if (result.Malformed)
        {
            context.Response.StatusCode = 200;
            context.Response.ContentType = "application/json";
            await context.Response.WriteAsync("{\"ok\":");
            return;
        }
        if (result.Abort)
        {
            context.Abort();
            return;
        }
        await WriteJsonAsync(context, result);
    }

    private ApiResult State(string sinceText)
    {
        var since = int.TryParse(sinceText, out var parsed) ? parsed : 0;
        var bookings = LoadObject(BookingsPath, new JsonObject { ["version"] = 0, ["seq"] = 0, ["items"] = new JsonArray() });
        var items = new JsonArray();
        foreach (var node in bookings["items"]?.AsArray() ?? new JsonArray())
        {
            if (node is not JsonObject item || NodeInt(item, "v") <= since) continue;
            items.Add(PublicItem(item));
        }
        return new ApiResult(new JsonObject
        {
            ["ok"] = true,
            ["version"] = NodeInt(bookings, "version"),
            ["now"] = DateTimeOffset.UtcNow.ToUnixTimeSeconds(),
            ["items"] = items,
            ["cash"] = EmptyCash(),
            ["meta"] = BuildMeta()
        });
    }

    private ApiResult Events(string sinceText)
    {
        var since = int.TryParse(sinceText, out var parsed) ? parsed : 0;
        var events = LoadObject(EventsPath, new JsonObject { ["seq"] = 0, ["items"] = new JsonArray() });
        var rows = new JsonArray();
        foreach (var node in events["items"]?.AsArray() ?? new JsonArray())
            if (node is JsonObject item && NodeInt(item, "seq") > since) rows.Add(Clone(item));
        return new ApiResult(new JsonObject { ["ok"] = true, ["seq"] = NodeInt(events, "seq"), ["items"] = rows });
    }

    private ApiResult History()
    {
        var rows = new JsonArray();
        if (File.Exists(HistoryPath))
        {
            var lines = File.ReadAllLines(HistoryPath).Where(x => !string.IsNullOrWhiteSpace(x)).Reverse().Take(150);
            foreach (var line in lines)
            {
                try { rows.Add(JsonNode.Parse(line)); }
                catch (JsonException) { }
            }
        }
        return new ApiResult(new JsonObject { ["ok"] = true, ["rows"] = rows });
    }

    private ApiResult Save(JsonObject body)
    {
        _saveRequests++;
        var id = NodeString(body, "id");
        var isNew = id.Length == 0;
        var date = NodeString(body, "date");
        var start = NodeString(body, "start");
        var end = NodeString(body, "end");
        var client = Limit(NodeString(body, "client"), 80);
        var phone = Limit(NodeString(body, "phone"), 30);
        var dir = Limit(NodeString(body, "dir"), 80);
        var service = Limit(NodeString(body, "service"), 120);
        var spec = Limit(NodeString(body, "spec"), 40);
        var comment = Limit(NodeString(body, "comment"), 500);
        var sourceId = NodeString(body, "source_id");
        var importKey = NodeString(body, "import_key");
        var integrationImport = sourceId.Length > 0 || importKey.Length > 0;

        if (!DateTime.TryParseExact(date, "yyyy-MM-dd", null, System.Globalization.DateTimeStyles.None, out _))
            return Error("Неверная дата.", 400);
        if (!TimeSpan.TryParseExact(start, @"hh\:mm", null, out var startTime) ||
            !TimeSpan.TryParseExact(end, @"hh\:mm", null, out var endTime) || endTime <= startTime)
            return Error("Время окончания должно быть позже начала.", 400);
        if (service.Length == 0) return Error("Укажите услугу.", 400);
        if (spec.Length == 0) return Error("Выберите специалиста.", 400);

        var services = new JsonArray();
        if (body["services"] is JsonArray requestedServices)
        {
            foreach (var node in requestedServices)
            {
                var value = Limit(NodeString(node), 120);
                if (value.Length > 0 && !services.Any(x => NodeString(x) == value)) services.Add(value);
                if (services.Count >= 10) break;
            }
        }
        if (services.Count == 0) services.Add(service);
        service = NodeString(services[0]);

        if (integrationImport)
        {
            if (!isNew || sourceId.Length == 0 || importKey.Length == 0 || sourceId.Length > 80 || importKey.Length > 120 ||
                !sourceId.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-'))
                return Error("Некорректные ключи тестового импорта.", 400);
            if (NodeBoolean(body, "done") || NodeString(body, "state").Length > 0 ||
                body["amount"] is not null || body["pay"] is not null || body["reward"] is not null)
                return Error("Тестовый импорт DIKIDI не принимает деньги, оплату, вознаграждение и терминальный статус.", 400);
        }
        var state = NodeString(body, "state") is "canceled" or "noshow" ? NodeString(body, "state") : "";
        if (!AssignmentAllowed(spec, dir, services)) return Error("Специалист не оказывает выбранные услуги в тестовом mapping.", 422);

        var fingerprint = Fingerprint(new JsonObject
        {
            ["date"] = date,
            ["start"] = start,
            ["end"] = end,
            ["client"] = client,
            ["phone"] = phone,
            ["dir"] = dir,
            ["service"] = service,
            ["services"] = Clone(services),
            ["spec"] = spec,
            ["comment"] = comment,
            ["state"] = state
        });

        var bookings = LoadObject(BookingsPath, new JsonObject { ["version"] = 0, ["seq"] = 0, ["items"] = new JsonArray() });
        var items = bookings["items"]!.AsArray();
        var now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();

        if (integrationImport)
        {
            JsonObject? existing = null;
            foreach (var node in items)
            {
                if (node is not JsonObject candidate || NodeBoolean(candidate, "deleted")) continue;
                if (NodeString(candidate, "external_id") == sourceId || NodeString(candidate, "import_key") == importKey)
                {
                    existing = candidate;
                    break;
                }
            }
            if (existing is not null)
            {
                if (NodeString(existing, "import_fingerprint") != fingerprint)
                    return Error("Этот DIKIDI ID уже связан с другой записью. Автоматическая перезапись запрещена.", 409);
                _duplicateRequests++;
                UpsertLedger(sourceId, importKey, existing, fingerprint, now);
                return new ApiResult(new JsonObject
                {
                    ["ok"] = true,
                    ["duplicate"] = true,
                    ["idempotent_replay"] = true,
                    ["version"] = NodeInt(bookings, "version"),
                    ["item"] = PublicItem(existing)
                });
            }

            var ledger = LoadLedger();
            if (ledger["items"]?[sourceId] is not null)
                return Error("Связка ID существует, но запись не найдена. Нужна проверка; новая запись не создана.", 409);
        }

        JsonObject item;
        var created = false;
        if (isNew)
        {
            var seq = NodeInt(bookings, "seq") + 1;
            bookings["seq"] = seq;
            item = new JsonObject
            {
                ["id"] = "b" + seq,
                ["history"] = new JsonArray(),
                ["src"] = integrationImport ? "dikidi" : "panel"
            };
            items.Add(item);
            created = true;
            if (integrationImport)
            {
                item["external_id"] = sourceId;
                item["external_source"] = "dikidi";
                item["import_key"] = importKey;
                item["import_fingerprint"] = fingerprint;
            }
        }
        else
        {
            item = items.OfType<JsonObject>().FirstOrDefault(x => NodeString(x, "id") == id)
                   ?? throw new InvalidOperationException("Запись тестового контура не найдена.");
        }

        item["date"] = date;
        item["start"] = start;
        item["end"] = end;
        item["client"] = client;
        item["phone"] = phone;
        item["dir"] = dir;
        item["service"] = service;
        item["services"] = Clone(services);
        item["spec"] = spec;
        item["spec_id"] = FindMasterId(spec);
        item["comment"] = comment;
        item["done"] = NodeBoolean(body, "done") ? 1 : 0;
        var pay = NodeString(body, "pay");
        item["amount"] = body["amount"] is null ? null : Math.Max(0, NodeInt(body, "amount"));
        item["pay"] = pay is "cash" or "qr" or "sbp" or "term" ? pay : null;
        item["reward"] = body["reward"] is null ? null : Math.Max(0, NodeInt(body, "reward"));
        item["state"] = state;
        item["cash_at"] = null;
        item["paid_at"] = null;

        var history = item["history"] as JsonArray ?? new JsonArray();
        item["history"] = history;
        history.Add(new JsonObject
        {
            ["t"] = now,
            ["u"] = integrationImport ? "DIKIDI test bridge" : "Тестовый владелец",
            ["m"] = created ? "Создана запись изолированным импортом" : "Запись изменена в тестовом контуре"
        });
        var version = NodeInt(bookings, "version") + 1;
        bookings["version"] = version;
        item["v"] = version;
        WriteJsonAtomic(BookingsPath, bookings);
        AppendEvent(item, created ? "create" : "edit", now);

        if (integrationImport)
            UpsertLedger(sourceId, importKey, item, fingerprint, now);
        if (created) _createdRecords++;
        else _updatedRecords++;

        var malformed = _dropFirstSaveResponse && !_dropConsumed;
        if (malformed) _dropConsumed = true;
        return new ApiResult(new JsonObject
        {
            ["ok"] = true,
            ["duplicate"] = false,
            ["version"] = version,
            ["item"] = PublicItem(item)
        }, 200, Malformed: malformed);
    }

    private static ApiResult Error(string message, int status) =>
        new(new JsonObject { ["ok"] = false, ["err"] = message }, status);

    private JsonObject LoadLedger() => LoadObject(LedgerPath, new JsonObject { ["version"] = 1, ["items"] = new JsonObject() });

    private void UpsertLedger(string sourceId, string importKey, JsonObject item, string fingerprint, long now)
    {
        var ledger = LoadLedger();
        var rows = ledger["items"] as JsonObject ?? new JsonObject();
        ledger["items"] = rows;
        var previous = rows[sourceId] as JsonObject;
        rows[sourceId] = new JsonObject
        {
            ["source"] = "dikidi",
            ["internal_id"] = NodeString(item, "id"),
            ["import_key"] = importKey,
            ["fingerprint"] = fingerprint,
            ["created_at"] = previous is null ? now : previous["created_at"]?.GetValue<long>() ?? now,
            ["last_verified_at"] = now
        };
        WriteJsonAtomic(LedgerPath, ledger);
    }

    private void AppendEvent(JsonObject item, string type, long now)
    {
        var events = LoadObject(EventsPath, new JsonObject { ["seq"] = 0, ["items"] = new JsonArray() });
        var seq = NodeInt(events, "seq") + 1;
        events["seq"] = seq;
        var ev = new JsonObject
        {
            ["t"] = now,
            ["user"] = "DIKIDI test bridge",
            ["src"] = NodeString(item, "src"),
            ["type"] = type,
            ["obj"] = "booking",
            ["oid"] = NodeString(item, "id"),
            ["title"] = type == "create" ? "Создана тестовая запись" : "Изменена тестовая запись",
            ["info"] = $"{NodeString(item, "date")} {NodeString(item, "start")}–{NodeString(item, "end")} · {NodeString(item, "service")} · {NodeString(item, "spec")}",
            ["client"] = NodeString(item, "client"),
            ["phone"] = NodeString(item, "phone"),
            ["spec"] = NodeString(item, "spec"),
            ["service"] = NodeString(item, "service"),
            ["seq"] = seq
        };
        var rows = events["items"] as JsonArray ?? new JsonArray();
        events["items"] = rows;
        rows.Add(Clone(ev));
        while (rows.Count > 300) rows.RemoveAt(0);
        WriteJsonAtomic(EventsPath, events);
        File.AppendAllText(HistoryPath, ev.ToJsonString() + Environment.NewLine, Program.Utf8NoBom);
    }

    private JsonObject BuildMeta()
    {
        var profiles = new JsonArray
        {
            MasterProfile("stage-dina", "Дина", ("Массаж и СПА", "Релакс 20"), ("Массаж и СПА", "Релакс 30"), ("Массаж и СПА", "Спины женский")),
            MasterProfile("stage-daria", "Дарья", ("Ногтевой сервис", "Маникюр комплекс аппаратный сухой (снятие, выравнивание, маникюр, покрытие)"))
        };
        return new JsonObject
        {
            ["v"] = 1,
            ["specialists"] = new JsonArray("Дина", "Дарья"),
            ["master_profiles"] = profiles,
            ["master_profiles_view"] = Clone(profiles)
        };
    }

    private static JsonObject MasterProfile(string id, string name, params (string Dir, string Name)[] services)
    {
        return new JsonObject
        {
            ["id"] = id,
            ["name"] = name,
            ["active"] = true,
            ["configured"] = true,
            ["services"] = new JsonArray(services.Select(x => (JsonNode)new JsonObject { ["dir"] = x.Dir, ["name"] = x.Name }).ToArray())
        };
    }

    private bool AssignmentAllowed(string spec, string dir, JsonArray services)
    {
        var profile = BuildMeta()["master_profiles"]!.AsArray().OfType<JsonObject>().FirstOrDefault(x => NodeString(x, "name") == spec);
        if (profile is null || !NodeBoolean(profile, "active") || dir.Length == 0) return false;
        if (services.Count > 0 && services.All(x => NodeString(x) == "Уточнить услугу")) return true;
        if (!NodeBoolean(profile, "configured")) return true;
        var allowed = profile["services"]!.AsArray().OfType<JsonObject>();
        return services.All(service => allowed.Any(x => NodeString(x, "dir") == dir && NodeString(x, "name") == NodeString(service)));
    }

    private string FindMasterId(string name)
    {
        var profile = BuildMeta()["master_profiles"]!.AsArray().OfType<JsonObject>().FirstOrDefault(x => NodeString(x, "name") == name);
        return profile is null ? "" : NodeString(profile, "id");
    }

    private static JsonObject PublicItem(JsonObject item)
    {
        var result = Clone(item)!.AsObject();
        var state = NodeString(result, "state");
        var status = state.Length > 0 ? state
            : result["reward"] is not null ? "done"
            : result["amount"] is not null && NodeString(result, "pay").Length > 0 ? "paid"
            : NodeInt(result, "done") != 0 ? "service" : "planned";
        result["status"] = status;
        result["unfinished"] = new JsonArray();
        return result;
    }

    private static JsonObject EmptyCash() => new()
    {
        ["opening_set"] = false,
        ["opening"] = 0,
        ["in"] = 0,
        ["in_full"] = 0,
        ["rewards"] = 0,
        ["dep"] = 0,
        ["out"] = 0,
        ["balance"] = 0,
        ["payouts"] = new JsonArray(),
        ["history"] = new JsonArray()
    };

    internal JsonObject GetStatsSnapshot()
    {
        lock (_sync)
        {
            return new JsonObject
            {
                ["storage"] = "ISOLATED_LOOPBACK_JSON",
                ["save_requests"] = _saveRequests,
                ["created_records"] = _createdRecords,
                ["updated_records"] = _updatedRecords,
                ["duplicate_requests"] = _duplicateRequests,
                ["http_404"] = _http404,
                ["fcm_enabled"] = false,
                ["mail_enabled"] = false,
                ["google_calendar_enabled"] = false,
                ["production_myclio_enabled"] = false,
                ["external_side_effects"] = 0
            };
        }
    }

    private static JsonObject LoadObject(string path, JsonObject fallback)
    {
        if (!File.Exists(path)) return Clone(fallback)!.AsObject();
        try
        {
            return JsonNode.Parse(File.ReadAllText(path, Encoding.UTF8))?.AsObject()
                   ?? throw new InvalidOperationException("Пустой JSON в тестовом хранилище: " + Path.GetFileName(path));
        }
        catch (Exception ex) when (ex is JsonException or InvalidOperationException)
        {
            throw new InvalidOperationException("Тестовое хранилище повреждено; запись остановлена: " + Path.GetFileName(path), ex);
        }
    }

    private static void WriteJsonAtomic(string path, JsonObject value)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temp = path + ".tmp-" + Guid.NewGuid().ToString("N");
        File.WriteAllText(temp, value.ToJsonString(Program.PrettyJson), Program.Utf8NoBom);
        File.Move(temp, path, true);
    }

    private static string Fingerprint(JsonObject value)
    {
        var hash = SHA256.HashData(Encoding.UTF8.GetBytes(value.ToJsonString()));
        return Convert.ToHexString(hash).ToLowerInvariant();
    }

    private static string Limit(string value, int length)
    {
        var text = value.Trim();
        return text.Length > length ? text[..length] : text;
    }

    private static string NodeString(JsonObject item, string name) => NodeString(item[name]);

    private static string NodeString(JsonNode? node)
    {
        if (node is not JsonValue value) return "";
        if (value.TryGetValue<string>(out var text)) return text?.Trim() ?? "";
        if (value.TryGetValue<int>(out var number)) return number.ToString();
        if (value.TryGetValue<long>(out var longNumber)) return longNumber.ToString();
        if (value.TryGetValue<bool>(out var boolean)) return boolean ? "true" : "false";
        return "";
    }

    private static int NodeInt(JsonObject item, string name)
    {
        if (item[name] is not JsonValue value) return 0;
        if (value.TryGetValue<int>(out var number)) return number;
        return int.TryParse(NodeString(value), out number) ? number : 0;
    }

    private static bool NodeBoolean(JsonObject item, string name)
    {
        if (item[name] is not JsonValue value) return false;
        if (value.TryGetValue<bool>(out var boolean)) return boolean;
        if (value.TryGetValue<int>(out var number)) return number != 0;
        return NodeString(value) is "1" or "true";
    }

    private static JsonNode? Clone(JsonNode? node) => node is null ? null : JsonNode.Parse(node.ToJsonString());

    private static async Task WriteJsonAsync(HttpContext context, ApiResult result)
    {
        context.Response.StatusCode = result.Status;
        context.Response.Headers.CacheControl = "no-store";
        context.Response.ContentType = "application/json; charset=utf-8";
        await context.Response.WriteAsync(result.Body.ToJsonString(), Program.Utf8NoBom);
    }

    private static async Task WriteTextAsync(HttpContext context, string text, int status = 200, string? contentType = null)
    {
        context.Response.StatusCode = status;
        context.Response.Headers.CacheControl = "no-store";
        context.Response.ContentType = contentType ?? "text/plain; charset=utf-8";
        await context.Response.WriteAsync(text, Program.Utf8NoBom);
    }

    public async ValueTask DisposeAsync()
    {
        if (_app is not null)
        {
            try { await _app.StopAsync(TimeSpan.FromSeconds(3)); }
            catch { }
            await _app.DisposeAsync();
            _app = null;
        }
    }
}
