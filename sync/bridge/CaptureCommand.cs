using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.IO;

namespace IFSee.Sync;

/// <summary>Revit callbacks are single threaded. Never pass an API handle to the worker.</summary>
[Transaction(TransactionMode.ReadOnly)]
public sealed class CaptureCommand : IExternalCommand
{
    internal const string Home = "http://127.0.0.1:8741/";
    const string Title = "IFSee Sync";

    [DllImport("user32.dll")]
    static extern short GetAsyncKeyState(int vKey);

    internal static void CheckCancelled()
    {
        if (GetAsyncKeyState(0x1B) < 0)
            throw new OperationCanceledException();
    }

    public Result Execute(ExternalCommandData data, ref string message, ElementSet elements) =>
        Run(data, ref message, cuda: false);

    internal static Result Run(ExternalCommandData data, ref string message, bool cuda)
    {
        var doc = data.Application.ActiveUIDocument?.Document;
        if (doc is null || doc.IsFamilyDocument || doc.IsLinked)
        {
            message = "Open a Revit project to capture its model and loaded links.";
            return Result.Failed;
        }

        string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "IFSee", "Sync");
        string launcher = Path.Combine(root, "start.cmd");
        bool launched = false;
        // A running worker is optional. Finished snapshots queue safely while it is offline.
        if (File.Exists(launcher))
        {
            try
            {
                using var process = Process.Start(new ProcessStartInfo(launcher, "--bridge")
                    { UseShellExecute = true, WorkingDirectory = root, WindowStyle = ProcessWindowStyle.Minimized });
                launched = process != null;
            }
            catch (Exception ex) when (ex is System.ComponentModel.Win32Exception or InvalidOperationException)
            {
                launched = false;
            }
        }

        var outcome = Snapshot.Submit(doc, root, ReviewOmissions, out string error, cuda);
        if (outcome == QueueOutcome.Cancelled) return Result.Cancelled;
        if (outcome == QueueOutcome.Failed)
        {
            message = error;
            return Result.Failed;
        }

        // Poll without occupying the Revit main thread. Only immutable primitive
        // arguments are captured. The background task never calls the Revit API.
        _ = Task.Run(() => OpenDashboardAsync(root, launched));
        if (!launched)
            TaskDialog.Show(Title, $"Snapshot queued. If the local IFSee service is offline, start it and open {Home}");
        return Result.Succeeded;
    }

    static async Task OpenDashboardAsync(string root, bool launched)
    {
        try
        {
            using var client = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
                { Timeout = TimeSpan.FromSeconds(2) };
            var timer = Stopwatch.StartNew();
            do
            {
                try
                {
                    using var response = await client.GetAsync(Home + "api/health").ConfigureAwait(false);
                    if (!response.IsSuccessStatusCode) return;
                    using var payload = JsonDocument.Parse(await response.Content.ReadAsStringAsync().ConfigureAwait(false));
                    if (payload.RootElement.GetProperty("app").GetString() != "IFSee" ||
                        payload.RootElement.GetProperty("ok").ValueKind != JsonValueKind.True) return;
                    using var browser = Process.Start(new ProcessStartInfo(Home) { UseShellExecute = true });
                    return;
                }
                catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException) { }
                if (!launched) return;
                await Task.Delay(350).ConfigureAwait(false);
            } while (timer.Elapsed.TotalSeconds < 45);
            File.WriteAllText(Path.Combine(root, "dashboard-error.txt"), $"Start IFSee and open {Home} to check your queued snapshot.");
        }
        catch (Exception ex)
        {
            // Missing default browser or another process on the configured port.
            // Do not lose the published job or access Revit from the background.
            Trace.TraceWarning($"IFSee dashboard: {ex.GetType().Name}");
        }
    }

    static bool ReviewOmissions(int omitted, string location)
    {
        var review = new TaskDialog(Title)
        {
            MainInstruction = $"IFSee could not capture {omitted} element(s) or link(s).",
            MainContent = "The snapshot is incomplete. Omitted items can appear as deletions when compared with the previous version. Cancel to keep the previous version unchanged.\n\n" + location,
            CommonButtons = TaskDialogCommonButtons.Cancel,
            DefaultButton = TaskDialogResult.Cancel,
            AllowCancellation = true
        };
        review.AddCommandLink(TaskDialogCommandLinkId.CommandLink1, "Queue incomplete snapshot with warnings");
        return review.Show() == TaskDialogResult.CommandLink1;
    }
}

[Transaction(TransactionMode.ReadOnly)]
public sealed class CudaCommand : IExternalCommand
{
    public Result Execute(ExternalCommandData data, ref string message, ElementSet elements) =>
        CaptureCommand.Run(data, ref message, cuda: true);
}
