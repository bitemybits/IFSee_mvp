using Autodesk.Revit.DB;
using System.Diagnostics;
using System.IO;
using System.Text.Json;
using RvtCancelled = Autodesk.Revit.Exceptions.OperationCanceledException;

namespace IFSee.Sync;

internal enum QueueOutcome { Queued, Failed, Cancelled }

internal static class Snapshot
{
    internal static QueueOutcome Submit(Document doc, string root, Func<int, string, bool> approve, out string message,
                                        bool cuda = false)
    {
        message = "";
        string inbox = Path.Combine(root, "inbox");
        string id = Guid.NewGuid().ToString("N");
        string staging = Path.Combine(inbox, id + ".partial");
        var log = new CaptureLog(root, id);
        bool published = false;
        try
        {
            var timer = Stopwatch.StartNew();
            var start = DateTimeOffset.UtcNow;
            log.Stage = "create staging folder";
            Directory.CreateDirectory(staging);
            log.Stage = "read project header";
            var header = ModelInfo.Header(doc, start);
            if (cuda)
            {
                header["ifcBackend"] = "cuda";
                log.Write("Requested IFC backend: cuda");
            }
            log.Write($"Revit {header["revitVersion"]} | identity {header["identityKind"]} | workshared {header["workshared"]}");
            log.Stage = "write project header";
            WriteJson(staging, "header.json", header);
            log.Stage = "initialize capture";
            int omitted;
            bool complete;
            var cache = new CaptureCache(doc, root, (string)header["modelId"], id, log);
            using (var capture = new Capture(log, cache))
            {
                log.Stage = "open element stream";
                using (var output = new FileStream(Path.Combine(staging, "elements.ndjson"),
                        FileMode.CreateNew, FileAccess.Write, FileShare.None, 256 * 1024, FileOptions.SequentialScan))
                {
                    log.Stage = "read host";
                    capture.Read(doc, output);
                    log.At("host", "check captured elements");
                    if (capture.Count == 0)
                        throw new InvalidDataException("No model triangles found. Check that the intended worksets and links are open.");
                    log.Stage = "flush element stream";
                    output.Flush(true);
                    header["captureBytes"] = output.Length;
                }
                CaptureCommand.CheckCancelled();
                omitted = capture.Skipped;
                complete = omitted == 0 && capture.MetadataErrors == 0;
                log.Stage = "summarize capture";
                header["captureId"] = id;
                header["captureCount"] = capture.Count;
                header["captureReused"] = capture.Reused;
                if (capture.Reused > 0)
                {
                    header["format"] = 2;
                    header["captureBase"] = cache.BaseId!;
                }
                var warnings = capture.Warnings;
                header["warnings"] = warnings;
                header["links"] = capture.Links;
                log.Write($"SUMMARY captured={capture.Count} links={capture.Links.Count} omitted={omitted} optionalErrors={capture.MetadataErrors} warnings={warnings.Count} reused={capture.Reused} extracted={capture.Count - capture.Reused}");
                log.Stage = "dispose capture";
            }
            timer.Stop();
            if (omitted > 0)
            {
                log.Stage = "review omissions";
                if (!approve(omitted, log.Location))
                {
                    log.Write("CANCELLED at review. No snapshot submitted.");
                    return QueueOutcome.Cancelled;
                }
                log.Write("Incomplete snapshot explicitly accepted.");
            }

            CaptureCommand.CheckCancelled();
            header["captureSeconds"] = timer.Elapsed.TotalSeconds;
            log.Stage = "write metadata";
            WriteJson(staging, "meta.json", header);
            log.Stage = "queue snapshot";
            Directory.Move(staging, Path.Combine(inbox, id + ".ready"));
            published = true;
            cache.Commit(complete);
            log.Write($"QUEUED captureSeconds={timer.Elapsed.TotalSeconds:F3}");
        }
        catch (Exception ex) when (ex is OperationCanceledException or RvtCancelled)
        {
            log.Write($"CANCELLED | {log.Context}");
            return QueueOutcome.Cancelled;
        }
        catch (Exception ex)
        {
            log.Write($"FAILED | {log.Context}", ex);
            message = $"IFSee Sync could not capture this project. No snapshot was submitted.\n{log.Context}\n{ex.GetType().Name}: {ex.Message}\n{log.Location}";
            return QueueOutcome.Failed;
        }
        finally
        {
            if (!published)
            {
                try { if (Directory.Exists(staging)) Directory.Delete(staging, true); }
                catch (IOException) { } // Incomplete directories are never imported.
                catch (UnauthorizedAccessException) { }
            }
        }
        return QueueOutcome.Queued;
    }

    static void WriteJson(string folder, string name, object value)
    {
        string target = Path.Combine(folder, name);
        using (var file = new FileStream(target + ".tmp", FileMode.CreateNew, FileAccess.Write))
        {
            JsonSerializer.Serialize(file, value);
            file.Flush(true);
        }
        File.Move(target + ".tmp", target);
    }
}
