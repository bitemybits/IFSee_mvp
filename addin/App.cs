using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Windows.Interop;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

namespace IFSee;

public sealed class App : IExternalApplication
{
    internal static Review? Active;
    internal static readonly string Home = Path.GetFullPath(Path.Combine(
        Path.GetDirectoryName(typeof(App).Assembly.Location)!, ".."));
    internal static readonly string Data = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BIMTHISWAY", "IFSee");
    internal static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow
    };

    public Result OnStartup(UIControlledApplication application)
    {
        if (Environment.Version.Major != 8) return Result.Cancelled;
        var panel = application.CreateRibbonPanel("IFSee");
        string dll = Assembly.GetExecutingAssembly().Location;
        panel.AddItem(new PushButtonData("IFSee.Check", "Export & Verify", dll, typeof(ExportCommand).FullName)
            { ToolTip = "Export a saved IFC4 model and check its properties and optional IDS locally." });
        panel.AddItem(new PushButtonData("IFSee.Settings", "Settings", dll, typeof(SettingsCommand).FullName)
            { ToolTip = "Choose a mapping profile and optional IDS file." });
        panel.AddItem(new PushButtonData("IFSee.Experimental", "Experimental IFC Probe", dll, typeof(IncrementalProbe).FullName)
            { ToolTip = "Research only: export selected IDs plus a full reference IFC." });
        return Result.Succeeded;
    }

    public Result OnShutdown(UIControlledApplication application)
    {
        Active?.Close();
        return Result.Succeeded;
    }
}

internal sealed record Profile(string Schema, Rule[] Rules);
internal sealed record Settings(string ProfilePath, string? IdsPath)
{
    internal static readonly string FileName = Path.Combine(App.Data, "settings.json");
    internal static readonly string Default = Path.Combine(App.Home, "profile.json");

    internal static Settings Load() => File.Exists(FileName)
        ? JsonSerializer.Deserialize<Settings>(File.ReadAllBytes(FileName), App.Json)
          ?? throw new InvalidDataException("Invalid IFSee settings.")
        : new(Default, null);

    internal Profile ReadProfile()
    {
        var profile = JsonSerializer.Deserialize<Profile>(File.ReadAllBytes(ProfilePath), App.Json);
        if (profile?.Schema != "IFC4" || profile.Rules is not { Length: > 0 })
            throw new InvalidDataException("Choose an IFC4 profile with at least one mapping.");
        return profile;
    }
}

[Transaction(TransactionMode.Manual)]
public sealed class SettingsCommand : IExternalCommand
{
    public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
    {
        try
        {
            var settings = new Preferences(Settings.Load());
            new WindowInteropHelper(settings).Owner = data.Application.MainWindowHandle;
            settings.ShowDialog();
            return Result.Succeeded;
        }
        catch (Exception e) { message = e.Message; return Result.Failed; }
    }
}

[Transaction(TransactionMode.Manual)]
public sealed class ExportCommand : IExternalCommand
{
    private sealed record Baseline(Document Document, Revision Revision, string Path, string Sha);
    private static Baseline? last;

    internal static void Remember(Document doc, Revision revision, string path, string sha)
    {
        if (revision.Exporter.Length != 0) last = new(doc, revision, path, sha);
    }

    public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
    {
        if (App.Active is { } review) { review.Activate(); return Result.Succeeded; }
        var timer = Stopwatch.StartNew();
        try
        {
            var doc = data.Application.ActiveUIDocument?.Document
                ?? throw new InvalidOperationException("Open a saved Revit project first.");
            var settings = Settings.Load();
            var profile = settings.ReadProfile();
            var rev = Native.Identify(doc);
            long identifyMs = timer.ElapsedMilliseconds;
            var rows = Native.Capture(doc, profile.Rules);
            long captureMs = timer.ElapsedMilliseconds - identifyMs;
            string dir = Directory.CreateDirectory(Path.Combine(App.Data, "jobs", Guid.NewGuid().ToString("N"))).FullName;
            string ifc = Path.Combine(dir, "model.ifc");
            bool reuse = last != null && ReferenceEquals(last.Document, doc) && rev == last.Revision
                && Delivery.TryReuse(last.Path, ifc, last.Sha);
            if (!reuse) Native.Export(doc, dir);
            long readyMs = timer.ElapsedMilliseconds;
            var window = new Review(doc, rev, settings, profile, dir);
            new WindowInteropHelper(window).Owner = data.Application.MainWindowHandle;
            App.Active = window;
            window.Closed += (_, _) => App.Active = null;
            window.Show();
            long commandMs = timer.ElapsedMilliseconds;
            _ = window.Dispatcher.InvokeAsync(() => window.Check(rows, reuse, readyMs, new {
                identifyMs, captureMs, exportOrReuseMs = readyMs - identifyMs - captureMs, readyMs, commandMs
            }));
            return Result.Succeeded;
        }
        catch (Exception error)
        {
            App.Active?.Close();
            TaskDialog.Show("IFSee", error.Message);
            return Result.Cancelled;
        }
    }
}
