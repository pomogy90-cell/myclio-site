using System.Net;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Logging;

namespace MyclioSafeInbound;

/// <summary>Loopback-only HTTP-сервер панели. Не принимает внешние подключения и не включает CORS.</summary>
internal sealed class PanelServer : IAsyncDisposable
{
    private readonly PanelBridge _owner;
    private readonly bool _selfTest;
    private readonly int _port;
    private readonly string _key = Guid.NewGuid().ToString("N");
    private WebApplication? _app;

    internal PanelServer(PanelBridge owner, bool selfTest)
    {
        _owner = owner;
        _selfTest = selfTest;
        _port = Program.GetFreePort();
    }

    internal string BaseUrl => $"http://127.0.0.1:{_port}/";

    internal async Task StartAsync()
    {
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
            options.Limits.MaxRequestBodySize = 32 * 1024;
        });
        _app = builder.Build();
        _app.Use(async (context, next) =>
        {
            var host = context.Request.Host.Host.TrimEnd('.').ToLowerInvariant();
            if (host is not ("127.0.0.1" or "localhost" or "::1") || context.Request.Host.Port != _port)
            {
                context.Response.StatusCode = 403;
                return;
            }
            context.Response.Headers.CacheControl = "no-store";
            context.Response.Headers.XContentTypeOptions = "nosniff";
            context.Response.Headers.ContentSecurityPolicy =
                "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'";
            await next();
        });
        _app.Use(async (context, next) =>
        {
            if (context.Request.Path.StartsWithSegments("/api") &&
                !string.Equals(context.Request.Headers["X-Panel-Key"].ToString(), _key, StringComparison.Ordinal))
            {
                context.Response.StatusCode = 401;
                await context.Response.WriteAsJsonAsync(new { ok = false, error = "Недействительный локальный ключ панели." });
                return;
            }
            await next();
        });

        _app.MapGet("/api/state", context => WriteJsonAsync(context, _owner.GetState()));
        _app.MapPost("/api/refresh", async context =>
        {
            var (startLocal, endLocal) = await ReadRefreshAsync(context);
            await ActionAsync(context, _owner.TryStartRefresh(startLocal, endLocal), 202);
        });
        _app.MapPost("/api/select", async context =>
        {
            var sourceId = await ReadStringAsync(context, "source_id");
            await ActionAsync(context, _owner.TrySelect(sourceId), 200);
        });
        _app.MapPost("/api/transfer-one", async context =>
        {
            var (direction, sourceId) = await ReadTransferAsync(context);
            await ActionAsync(context, _owner.TryStartSingleTransfer(direction, sourceId), 202);
        });
        _app.MapPost("/api/transfer-decision", async context =>
        {
            var (direction, sourceId, action) = await ReadTransferDecisionAsync(context);
            await ActionAsync(context, _owner.TrySetTransferDecision(direction, sourceId, action), 200);
        });
        _app.MapPost("/api/transfer-direction", async context =>
        {
            var (sourceId, targetDirection) = await ReadTransferDirectionAsync(context);
            await ActionAsync(context, _owner.TrySetTransferDirection(sourceId, targetDirection), 200);
        });
        _app.MapPost("/api/transfer-all", async context =>
        {
            var (direction, confirmation) = await ReadBatchConfirmationAsync(context);
            await ActionAsync(context, _owner.TryStartBatch(direction, confirmation), 202);
        });
        _app.MapPost("/api/staff-phone", async context =>
        {
            var (staff, phone) = await ReadStaffPhoneAsync(context);
            await ActionAsync(context, _owner.TrySetStaffPhone(staff, phone), 200);
        });
        _app.MapPost("/api/sync", context => ActionAsync(context, _owner.TryStartPrepare(), 202));
        _app.MapPost("/api/confirm", async context =>
        {
            var (sourceId, confirmation) = await ReadConfirmationAsync(context);
            await ActionAsync(context, _owner.TryStartConfirm(sourceId, confirmation), 202);
        });
        _app.MapPost("/api/cancel", context => ActionAsync(context, _owner.TryCancel(), 200));
        _app.MapPost("/api/resolve", async context =>
        {
            var (sourceId, action, internalId) = await ReadResolutionAsync(context);
            await ActionAsync(context, _owner.TryResolveDuplicate(sourceId, action, internalId), 200);
        });
        if (_selfTest)
            _app.MapPost("/api/test/shutdown", context =>
            {
                _owner.RequestShutdown();
                return WriteJsonAsync(context, new { ok = true });
            });

        _app.MapMethods("/", ["GET", "HEAD"], context => ServeResourceAsync(context, "index.html", true));
        _app.MapMethods("/index.html", ["GET", "HEAD"], context => ServeResourceAsync(context, "index.html", true));
        _app.MapMethods("/app.js", ["GET", "HEAD"], context => ServeResourceAsync(context, "app.js"));
        _app.MapMethods("/styles.css", ["GET", "HEAD"], context => ServeResourceAsync(context, "styles.css"));
        _app.MapMethods("/fonts/{name}", ["GET", "HEAD"], context => ServeResourceAsync(context, "fonts/" + (context.Request.RouteValues["name"] ?? "")));
        _app.MapGet("/favicon.ico", context =>
        {
            context.Response.StatusCode = 204;
            return Task.CompletedTask;
        });
        await _app.StartAsync();
    }

    private async Task ActionAsync(HttpContext context, PanelActionResult result, int successStatus)
    {
        context.Response.StatusCode = result.Ok ? successStatus : result.StatusCode;
        await WriteJsonAsync(context, new JsonObject
        {
            ["ok"] = result.Ok,
            ["error"] = result.Error,
            ["state"] = _owner.GetState()
        });
    }

    private static async Task<(string StartLocal, string EndLocal)> ReadRefreshAsync(HttpContext context)
    {
        try
        {
            using var document = await JsonDocument.ParseAsync(context.Request.Body);
            if (document.RootElement.ValueKind != JsonValueKind.Object) return ("invalid", "invalid");
            var start = document.RootElement.TryGetProperty("window_start_local", out var from) ? from.GetString() ?? "" : "";
            var end = document.RootElement.TryGetProperty("window_end_local", out var to) ? to.GetString() ?? "" : "";
            return (start, end);
        }
        catch (JsonException) { return ("invalid", "invalid"); }
    }

    private static async Task<(string Direction, string SourceId)> ReadTransferAsync(HttpContext context)
    {
        try
        {
            using var document = await JsonDocument.ParseAsync(context.Request.Body);
            if (document.RootElement.ValueKind != JsonValueKind.Object) return ("", "");
            var direction = document.RootElement.TryGetProperty("direction", out var way) ? way.GetString() ?? "" : "";
            var sourceId = document.RootElement.TryGetProperty("source_id", out var source) ? source.GetString() ?? "" : "";
            return (direction, sourceId);
        }
        catch (JsonException) { return ("", ""); }
    }

    private static async Task<(string Direction, string SourceId, string Action)> ReadTransferDecisionAsync(HttpContext context)
    {
        try
        {
            using var document = await JsonDocument.ParseAsync(context.Request.Body);
            if (document.RootElement.ValueKind != JsonValueKind.Object) return ("", "", "");
            var direction = document.RootElement.TryGetProperty("direction", out var way) ? way.GetString() ?? "" : "";
            var sourceId = document.RootElement.TryGetProperty("source_id", out var source) ? source.GetString() ?? "" : "";
            var action = document.RootElement.TryGetProperty("action", out var decision) ? decision.GetString() ?? "" : "";
            return (direction, sourceId, action);
        }
        catch (JsonException) { return ("", "", ""); }
    }

    private static async Task<(string SourceId, string TargetDirection)> ReadTransferDirectionAsync(HttpContext context)
    {
        try
        {
            using var document = await JsonDocument.ParseAsync(context.Request.Body);
            if (document.RootElement.ValueKind != JsonValueKind.Object) return ("", "");
            var sourceId = document.RootElement.TryGetProperty("source_id", out var source) ? source.GetString() ?? "" : "";
            var direction = document.RootElement.TryGetProperty("target_direction", out var target) ? target.GetString() ?? "" : "";
            return (sourceId, direction);
        }
        catch (JsonException) { return ("", ""); }
    }

    private static async Task<(string Direction, string Confirmation)> ReadBatchConfirmationAsync(HttpContext context)
    {
        try
        {
            using var document = await JsonDocument.ParseAsync(context.Request.Body);
            if (document.RootElement.ValueKind != JsonValueKind.Object) return ("", "");
            var direction = document.RootElement.TryGetProperty("direction", out var way) ? way.GetString() ?? "" : "";
            var confirmation = document.RootElement.TryGetProperty("confirmation", out var phrase) ? phrase.GetString() ?? "" : "";
            return (direction, confirmation);
        }
        catch (JsonException) { return ("", ""); }
    }

    private static async Task<(string Staff, string Phone)> ReadStaffPhoneAsync(HttpContext context)
    {
        try
        {
            using var document = await JsonDocument.ParseAsync(context.Request.Body);
            if (document.RootElement.ValueKind != JsonValueKind.Object) return ("", "");
            var staff = document.RootElement.TryGetProperty("staff", out var master) ? master.GetString() ?? "" : "";
            var phone = document.RootElement.TryGetProperty("phone", out var number) ? number.GetString() ?? "" : "";
            return (staff, phone);
        }
        catch (JsonException) { return ("", ""); }
    }

    private static async Task<string> ReadStringAsync(HttpContext context, string name)
    {
        try
        {
            using var document = await JsonDocument.ParseAsync(context.Request.Body);
            return document.RootElement.ValueKind == JsonValueKind.Object && document.RootElement.TryGetProperty(name, out var value)
                ? value.GetString() ?? ""
                : "";
        }
        catch (JsonException) { return ""; }
    }

    private static async Task<(string SourceId, string Confirmation)> ReadConfirmationAsync(HttpContext context)
    {
        try
        {
            using var document = await JsonDocument.ParseAsync(context.Request.Body);
            if (document.RootElement.ValueKind != JsonValueKind.Object) return ("", "");
            var sourceId = document.RootElement.TryGetProperty("source_id", out var source) ? source.GetString() ?? "" : "";
            var confirmation = document.RootElement.TryGetProperty("confirmation", out var phrase) ? phrase.GetString() ?? "" : "";
            return (sourceId, confirmation);
        }
        catch (JsonException) { return ("", ""); }
    }

    private static async Task<(string SourceId, string Action, string InternalId)> ReadResolutionAsync(HttpContext context)
    {
        try
        {
            using var document = await JsonDocument.ParseAsync(context.Request.Body);
            if (document.RootElement.ValueKind != JsonValueKind.Object) return ("", "", "");
            var sourceId = document.RootElement.TryGetProperty("source_id", out var source) ? source.GetString() ?? "" : "";
            var action = document.RootElement.TryGetProperty("action", out var decision) ? decision.GetString() ?? "" : "";
            var internalId = document.RootElement.TryGetProperty("internal_id", out var target) ? target.GetString() ?? "" : "";
            return (sourceId, action, internalId);
        }
        catch (JsonException) { return ("", "", ""); }
    }

    private async Task ServeResourceAsync(HttpContext context, string name, bool insertKey = false)
    {
        if (name.Contains("..", StringComparison.Ordinal) || name.Any(c => !(char.IsAsciiLetterOrDigit(c) || c is '/' or '.' or '-' or '_')))
        {
            context.Response.StatusCode = 400;
            return;
        }
        await using var stream = typeof(PanelServer).Assembly.GetManifestResourceStream("panel/" + name);
        if (stream is null)
        {
            context.Response.StatusCode = 404;
            return;
        }
        context.Response.ContentType = ContentType(name);
        if (context.Request.Method == "HEAD") return;
        if (insertKey)
        {
            using var reader = new StreamReader(stream, Encoding.UTF8);
            var html = await reader.ReadToEndAsync();
            await context.Response.WriteAsync(html.Replace("__PANEL_KEY__", _key, StringComparison.Ordinal), Encoding.UTF8);
            return;
        }
        await stream.CopyToAsync(context.Response.Body);
    }

    private static string ContentType(string name) => Path.GetExtension(name).ToLowerInvariant() switch
    {
        ".html" => "text/html; charset=utf-8",
        ".js" => "text/javascript; charset=utf-8",
        ".css" => "text/css; charset=utf-8",
        ".ttf" => "font/ttf",
        ".woff2" => "font/woff2",
        ".txt" => "text/plain; charset=utf-8",
        _ => "application/octet-stream"
    };

    private static async Task WriteJsonAsync(HttpContext context, object value)
    {
        var payload = JsonSerializer.SerializeToUtf8Bytes(value);
        context.Response.ContentType = "application/json; charset=utf-8";
        context.Response.ContentLength = payload.Length;
        await context.Response.Body.WriteAsync(payload.AsMemory(), context.RequestAborted);
    }

    public async ValueTask DisposeAsync()
    {
        if (_app is null) return;
        await _app.StopAsync(TimeSpan.FromSeconds(3));
        await _app.DisposeAsync();
    }
}
