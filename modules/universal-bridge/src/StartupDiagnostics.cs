using System.Runtime.InteropServices;
using System.Text;

namespace MyclioSafeInbound;

/// <summary>Диагностика холодного GUI-запуска без обязательной консоли.</summary>
internal static class StartupDiagnostics
{
    private static readonly object Sync = new();

    internal static string DefaultDataRoot => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MYCLIO", "DIKIDI-Bridge-Production-22");

    internal static void Trace(string dataRoot, string message)
    {
        try
        {
            Directory.CreateDirectory(dataRoot);
            var line = DateTime.UtcNow.ToString("O") + " " + message + Environment.NewLine;
            lock (Sync) File.AppendAllText(Path.Combine(dataRoot, "panel-startup.log"), line, new UTF8Encoding(false));
        }
        catch { /* Диагностика не должна останавливать запуск. */ }
    }

    internal static void ShowFatal(Exception exception, string? dataRoot = null)
    {
        var root = dataRoot ?? DefaultDataRoot;
        string logPath;
        try
        {
            Directory.CreateDirectory(root);
            logPath = Path.Combine(root, "panel-startup-error.log");
            File.WriteAllText(logPath,
                "MYCLIO ← DIKIDI — ошибка запуска" + Environment.NewLine +
                "UTC: " + DateTime.UtcNow.ToString("O") + Environment.NewLine + Environment.NewLine + exception,
                new UTF8Encoding(false));
        }
        catch
        {
            logPath = "Журнал также не удалось записать: " + root;
        }

        var message = "Панель не запустилась." + Environment.NewLine + Environment.NewLine +
                      exception.Message + Environment.NewLine + Environment.NewLine +
                      "Технический журнал:" + Environment.NewLine + logPath;
        if (message.Length > 1600) message = message[..1600];
        if (OperatingSystem.IsWindows() && Environment.GetEnvironmentVariable("MYCLIO_POC_HEADLESS") != "1")
            MessageBoxW(IntPtr.Zero, message, "MYCLIO ← DIKIDI — ошибка запуска", 0x00040010);
        else Console.Error.WriteLine(message);
    }

    [DllImport("user32.dll", EntryPoint = "MessageBoxW", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr MessageBoxW(IntPtr hWnd, string text, string caption, uint type);
}
