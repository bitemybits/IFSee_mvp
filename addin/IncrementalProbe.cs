using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

namespace IFSee;

// Experiment only: no cache, approval, delivery or production settings changes.
[Transaction(TransactionMode.Manual)]
public sealed class IncrementalProbe : IExternalCommand
{
    public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
    {
        try
        {
            var ui = data.Application.ActiveUIDocument
                ?? throw new InvalidOperationException("Open a saved standalone test model.");
            var doc = ui.Document;
            var rev = Native.Identify(doc);
            if (rev.Exporter.Length == 0)
                throw new InvalidOperationException("Cannot identify the Autodesk exporter.");
            var ids = ui.Selection.GetElementIds().OrderBy(id => id.Value).ToArray();
            if (ids.Length == 0 || ids.Any(id => id.Value <= 0 || doc.GetElement(id) is null or ElementType))
                throw new InvalidOperationException("Select one or more existing instance elements first.");
            // Use exactly the same GUID mapping as the production checker.
            var selected = ids.Select(id => new {
                elementId = id.Value,
                uniqueId = doc.GetElement(id).UniqueId,
                globalId = Native.Compress(ExportUtils.GetExportId(doc, id))
            }).ToArray();
            var prompt = new TaskDialog("IFSee experimental probe") {
                MainInstruction = "Export selected IDs and a full reference IFC?",
                MainContent = "For disposable test models only. Two native exports will block Revit. " +
                    "No candidate is approved or delivered. The full reference is required for comparison.",
                CommonButtons = TaskDialogCommonButtons.Yes | TaskDialogCommonButtons.No,
                DefaultButton = TaskDialogResult.No
            };
            if (prompt.Show() != TaskDialogResult.Yes) return Result.Cancelled;

            string dir = Directory.CreateDirectory(Path.Combine(App.Data, "experiments",
                Guid.NewGuid().ToString("N"))).FullName;
            string list = string.Join(";", ids.Select(id => id.Value.ToString(CultureInfo.InvariantCulture)));
            long Measure(string name, string? key, string? value)
            {
                using var options = new IFCExportOptions {
                    FileVersion = IFCVersion.IFC4RV, FilterViewId = ElementId.InvalidElementId
                };
                options.AddOption("ExportIFCCommonPropertySets", "true");
                options.AddOption("AllowGUIDParameterOverride", "false");
                options.AddOption("StoreIFCGUID", "false");
                if (key != null) options.AddOption(key, value!);
                using var tx = new Transaction(doc, "IFSee experimental export");
                if (tx.Start() != TransactionStatus.Started) throw new InvalidOperationException("Transaction failed.");
                var watch = Stopwatch.StartNew();
                bool ok;
                try { ok = doc.Export(dir, name, options); }
                finally
                {
                    if (tx.RollBack() != TransactionStatus.RolledBack)
                        throw new InvalidOperationException("Experimental export rollback failed.");
                }
                watch.Stop();
                if (!ok || !File.Exists(Path.Combine(dir, name)) || new FileInfo(Path.Combine(dir, name)).Length == 0)
                    throw new IOException("No IFC produced: " + name);
                if (Native.Identify(doc) != rev) throw new InvalidOperationException("Source revision changed.");
                return watch.ElapsedMilliseconds;
            }

            long deltaMs = Measure("delta.ifc", "ElementsForExport", list);
            long fullMs = Measure("full.ifc", null, null);
            string Hash(string name) {
                using var stream = File.OpenRead(Path.Combine(dir, name));
                return Convert.ToHexString(SHA256.HashData(stream));
            }
            File.WriteAllText(Path.Combine(dir, "probe.json"), JsonSerializer.Serialize(new {
                format = 1, revision = rev, selected, options = list, deltaMs, fullMs,
                deltaSha256 = Hash("delta.ifc"), fullSha256 = Hash("full.ifc")
            }, new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase, WriteIndented = true }));
            TaskDialog.Show("IFSee experimental probe", $"Selected: {deltaMs} ms; full: {fullMs} ms\n{dir}");
            return Result.Succeeded;
        }
        catch (Exception e) { TaskDialog.Show("IFSee experimental probe", e.Message); return Result.Cancelled; }
    }
}
