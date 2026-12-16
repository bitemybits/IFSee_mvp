using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using Microsoft.Win32;

namespace IFSee;

public partial class Review : Window, IExternalEventHandler
{
    private sealed record Row(string Label, string Rule, string Expected, string Type, string Instance,
        string Result, string Detail, string GlobalId);
    private readonly List<Row> rows = new();
    private readonly Document document;
    private readonly Revision revision;
    private readonly Settings settings;
    private readonly Profile profile;
    private readonly string dir;
    private readonly FileStream workingIfc;
    private readonly ExternalEvent approval;
    private readonly CancellationTokenSource stop = new();
    private string? destination, idsHash, modelHash, reportHash;
    private bool closed;

    internal Review(Document doc, Revision rev, Settings config, Profile mapping, string folder)
    {
        InitializeComponent();
        document = doc;
        revision = rev;
        settings = config;
        profile = mapping;
        dir = folder;
        approval = ExternalEvent.Create(this);
        // Deny edits and replacement from the moment the working file is offered.
        workingIfc = File.OpenRead(Path.Combine(dir, "model.ifc"));
        ModelInfo.Text = $"{Path.GetFileName(rev.Model)}    /    Save {rev.Saves}    /    IFC4 Reference View";
        Status.Text = "IFC ready  ·  Unverified";
        Summary.Text = "Checking the exported file locally. You can keep working in Revit.";
        Closed += (_, _) => { closed = true; stop.Cancel(); workingIfc.Dispose(); approval.Dispose(); };
    }

    // Run only file and process operations off the Revit thread.
    private async Task<(int ExitCode, byte[] Bytes, string Request, string Model)> RunChecker(
        List<Expectation> expectations, bool reuse, object timings, CancellationToken token)
    {
        string model = Path.Combine(dir, "model.ifc"), request = Path.Combine(dir, "request.json");
        if (settings.IdsPath != null)
        {
            string ids = Path.Combine(dir, "requirements.ids");
            File.Copy(settings.IdsPath, ids);
            idsHash = Delivery.Hash(ids);
        }
        var bytes = JsonSerializer.SerializeToUtf8Bytes(new {
            format = 1, mode = reuse ? "reuse" : "fresh", revision, profile,
            idsSha256 = idsHash, expectations, timings
        }, App.Json);
        File.WriteAllBytes(request, bytes);
        using var readOnly = File.OpenRead(request);
        string expectedRequest = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
        token.ThrowIfCancellationRequested();
        var start = new ProcessStartInfo(Path.Combine(App.Home, "checker", "IFSeeChecker.exe")) {
            UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = App.Home, ArgumentList = { dir }
        };
        using var process = Process.Start(start) ?? throw new IOException("Could not start the checker.");
        try { await process.WaitForExitAsync(token); }
        catch (OperationCanceledException)
        {
            if (!process.HasExited) process.Kill(entireProcessTree: true);
            await process.WaitForExitAsync();
            throw;
        }
        token.ThrowIfCancellationRequested();
        return (process.ExitCode, File.ReadAllBytes(Path.Combine(dir, "report.json")),
                expectedRequest, Delivery.Hash(model));
    }

    internal async void Check(List<Expectation> expectations, bool reuse, long readyMs, object timings)
    {
        if (closed) return;
        Timing.Text = $"{(reuse ? "Reused" : "Fresh")} IFC in {readyMs / 1000.0:0.00} s";
        try
        {
            var result = await Task.Run(() => RunChecker(expectations, reuse, timings, stop.Token));
            stop.Token.ThrowIfCancellationRequested();
            using var json = JsonDocument.Parse(result.Bytes);
            var report = json.RootElement;
            string status = report.GetProperty("status").GetString()!;
            if (status == "incomplete")
                throw new InvalidDataException(report.GetProperty("error").GetString());
            if (report.GetProperty("requestSha256").GetString() != result.Request ||
                report.GetProperty("sha256").GetString() != result.Model ||
                report.GetProperty("idsSha256").GetString() != idsHash)
                throw new InvalidDataException("The report does not match this job.");
            string ids = report.GetProperty("idsStatus").GetString()!;
            var labels = new Dictionary<string, string>();
            foreach (var c in report.GetProperty("checks").EnumerateArray())
            {
                string Field(string key) => c.GetProperty(key).ToString();
                string Value(string key, string unit) => c.GetProperty(key).ValueKind == JsonValueKind.Null
                    ? "—" : (Field(key) + " " + Field(unit)).TrimEnd();
                if (rows.Count >= expectations.Count ||
                    expectations[rows.Count].GlobalId != Field("globalId") ||
                    expectations[rows.Count].UniqueId != Field("uniqueId") ||
                    expectations[rows.Count].RuleId != Field("ruleId"))
                    throw new InvalidDataException("The reported element or rule differs from the capture.");
                labels[Field("globalId")] = Field("label");
                rows.Add(new(Field("label"), Field("target"), Value("expected", "unit"), Value("type", "typeUnit"),
                    Value("instance", "instanceUnit"), Field("result"), Field("detail"), Field("globalId")));
            }
            int count = rows.Count;
            foreach (var item in report.GetProperty("idsIssues").EnumerateArray())
            {
                var id = item.GetProperty("globalId").ToString();
                rows.Add(new(labels.GetValueOrDefault(id, id), item.GetProperty("rule").ToString(),
                    "", "", "", "IDS failure", item.GetProperty("message").ToString(), id));
            }
            int issues = rows.Count(r => r.Result != "Match");
            UpdateRows();
            Summary.Text = $"{count} property checks   /   {issues} total issues   /   IDS {ids}";
            Timing.Text += $"   ·   Checked in {report.GetProperty("verificationMs").GetInt64() / 1000.0:0.00} s";
            if (status == "issues" && result.ExitCode == 1)
            {
                Status.Text = "IFC ready  ·  Review required";
                return;
            }
            if (status != "verified" || result.ExitCode != 0 || issues != 0 || count == 0 ||
                count != expectations.Count || report.GetProperty("issueCount").GetInt32() != 0 ||
                ids != (idsHash == null ? "not requested" : "passed"))
                throw new InvalidDataException("Required checks did not complete.");
            modelHash = result.Model;
            reportHash = Convert.ToHexString(SHA256.HashData(result.Bytes)).ToLowerInvariant();
            ExportCommand.Remember(document, revision, Path.Combine(dir, "model.ifc"), modelHash);
            Status.Text = $"Verified for save {revision.Saves}  ·  Awaiting approval";
            Approve.IsEnabled = true;
        }
        catch (OperationCanceledException) { Unverified("Checks stopped. The working IFC is still available."); }
        catch (Exception error) { Unverified(error.Message); }
        finally { Stop.Visibility = System.Windows.Visibility.Collapsed; }
    }

    private void Unverified(string reason)
    {
        Status.Text = "IFC ready  ·  Unverified";
        Summary.Text = reason;
        Approve.IsEnabled = false;
    }

    private void Filter(object sender, RoutedEventArgs e) => UpdateRows();

    private void UpdateRows() =>
        Table.ItemsSource = Issues.IsChecked == true ? rows.Where(r => r.Result != "Match") : rows;

    private void Cancel(object sender, RoutedEventArgs e)
    {
        Stop.IsEnabled = false;
        Status.Text = "Stopping checks…";
        stop.Cancel();
    }

    private void OpenFolder(object sender, RoutedEventArgs e)
    {
        try { Process.Start(new ProcessStartInfo(dir) { UseShellExecute = true }); }
        catch (Exception error) { MessageBox.Show(this, error.Message, "IFSee"); }
    }

    private void ChooseDestination(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFolderDialog { Title = "Choose a parent folder for a new approved IFC and report" };
        if (dialog.ShowDialog(this) != true) return;
        destination = dialog.FolderName;
        Approve.IsEnabled = false;
        if (approval.Raise() != ExternalEventRequest.Accepted)
        {
            destination = null;
            Approve.IsEnabled = true;
            MessageBox.Show(this, "Revit is busy. Try approving again.", "IFSee");
        }
    }

    // Re-enter Revit through ExternalEvent. A modeless window must never read the API directly.
    public void Execute(UIApplication app)
    {
        if (closed || destination == null || modelHash == null || reportHash == null) return;
        try
        {
            if (!ReferenceEquals(app.ActiveUIDocument?.Document, document) || Native.Identify(document) != revision ||
                Settings.Load() != settings || !settings.ReadProfile().Rules.SequenceEqual(profile.Rules) ||
                (settings.IdsPath != null && Delivery.Hash(settings.IdsPath) != idsHash))
                throw new InvalidOperationException("Model, settings or IDS changed. Export and verify again.");
            string name = $"{Path.GetFileNameWithoutExtension(revision.Model)}-r{revision.Saves}-{DateTime.Now:yyyyMMdd-HHmmss}";
            string saved = Delivery.Publish(dir, destination, name, modelHash, reportHash);
            Status.Text = $"Approved  ·  Save {revision.Saves}";
            Summary.Text = saved;
        }
        catch (Exception error) { Unverified(error.Message); }
        finally { destination = null; }
    }

    public string GetName() => "IFSee approval";
}
