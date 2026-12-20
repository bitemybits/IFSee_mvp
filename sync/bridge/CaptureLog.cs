using System.IO;

namespace IFSee.Sync;

// Only write at lifecycle boundaries and on anomalies. Never read a Revit object
// while formatting an exception, or allow logging to interrupt a capture.
internal sealed class CaptureLog
{
    readonly string? file;
    int omissions, optional;
    bool writable;
    internal string Stage { get; set; } = "initialization";
    internal string Scope { get; private set; } = "host";
    internal long? Element { get; set; }
    internal string? Category { get; set; }
    internal string Context => $"{Stage} | {Scope} | element {Element?.ToString() ?? "-"} | {Category ?? "-"}";
    internal string Location => writable ? file! : "Diagnostic log unavailable";
    internal CaptureLog(string? root = null, string? id = null)
    {
        if (root is null) return;
        try
        {
            var dir = Directory.CreateDirectory(Path.Combine(root, "diagnostics"));
            file = Path.Combine(dir.FullName, $"capture-{DateTime.UtcNow:yyyyMMdd-HHmmss-fff}-{id}.log");
            Write("START IFSee Sync / capture 0.6.1 / " + typeof(CaptureLog).Assembly.GetName().Version);
        }
        catch (Exception) { /* optional */ }
    }

    internal void At(string scope, string stage, long? element = null)
    {
        Scope = scope;
        Stage = stage;
        Element = element;
        Category = null;
    }

    internal void Issue(string action, Exception ex)
    {
        int issues = action == "OMITTED" ? ++omissions : ++optional;
        if (issues <= 16) Write($"{action} | {Context}", ex);
        if (issues == 17) Write($"Further {action} exceptions suppressed.");
    }

    internal void Write(string message, Exception? ex = null)
    {
        if (file is null) return;
        try
        {
            string detail = ex is null ? "" : Environment.NewLine + ex;
            File.AppendAllText(file, $"{DateTimeOffset.UtcNow:O} {message}{detail}{Environment.NewLine}");
            writable = true;
        }
        catch (Exception) { writable = false; }
    }
}
