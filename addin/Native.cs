using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.ExternalService;

namespace IFSee;

internal sealed record Rule(string Id, string Category, string Parameter, string Source, string IfcClass,
    string Pset, string Property, string Assignment, string? Unit = null, double Tolerance = 0);
internal sealed record Expectation(string UniqueId, string GlobalId, string Label, string RuleId, object? Expected);
internal sealed record Revision(string Model, string VersionGuid, int Saves, string Fingerprint, string RevitBuild, string Exporter);

// Call only from a Revit API context. Never pass Revit objects to the checker.
internal static class Native
{
    internal static Revision Identify(Document doc)
    {
        if (!doc.IsValidObject || doc.IsFamilyDocument || doc.IsLinked || doc.IsWorkshared || doc.IsModelInCloud)
            throw new InvalidOperationException("Open a standalone local Revit project for this preview.");

        string path = doc.PathName;
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path) ||
            new DriveInfo(Path.GetPathRoot(path)!).DriveType != DriveType.Fixed)
            throw new InvalidOperationException("Save the project to a local drive before exporting.");

        using var current = Document.GetDocumentVersion(doc);
        if (doc.IsModified)
            throw new InvalidOperationException($"Unsaved edits after save {current.NumberOfSaves}. Save and run IFSee again.");

        using var links = new FilteredElementCollector(doc);
        using var linkedClasses = new ElementMulticlassFilter(
            new[] { typeof(RevitLinkType), typeof(CADLinkType), typeof(PointCloudInstance) });
        // Imported CAD is self-contained. The same Revit class represents linked CAD.
        if (links.WherePasses(linkedClasses).Any(e => e is not CADLinkType || e.IsExternalFileReference()))
            throw new InvalidOperationException("This preview requires a project without Revit, CAD or point cloud links.");

        // Hold the saved file against replacement while checking both revision fields and its bytes.
        using var file = File.OpenRead(path);
        using var info = BasicFileInfo.Extract(path);
        using var saved = info.GetDocumentVersion();
        if (current.VersionGUID != saved.VersionGUID || current.NumberOfSaves != saved.NumberOfSaves)
            throw new InvalidOperationException("The project on disk differs from the open revision. Reopen it to continue.");

        return new Revision(path, saved.VersionGUID.ToString("D"), saved.NumberOfSaves,
            Convert.ToHexString(SHA256.HashData(file)), $"{doc.Application.VersionNumber} {doc.Application.VersionBuild}",
            ExporterIdentity(doc));
    }

    private static string ExporterIdentity(Document doc)
    {
        try
        {
            using var service = ExternalServiceRegistry.GetService(ExternalServices.BuiltInExternalServices.IFCExporterService);
            if (service is not SingleServerService exporter) return "";
            // Services without activation have a single application-wide server.
            using var options = exporter.GetOptions();
            Guid id = options.SupportActivation ? exporter.GetActiveServerId(doc) : Guid.Empty;
            if (id == Guid.Empty) id = exporter.GetActiveServerId();
            if (id == Guid.Empty) return "";
            var module = exporter.GetServer(id)?.GetType().Module;
            if (module == null || module.Assembly.GetName().Name != "Revit.IFC.Export") return "";
            // Changing IFSee's export options also changes its module ID, invalidating reuse.
            return $"{module.Assembly.GetName().Name} {module.Assembly.GetName().Version} {module.ModuleVersionId} " +
                $"{id} IFC4RV/full/{doc.ActiveProjectLocation.UniqueId}/{typeof(Native).Module.ModuleVersionId}";
        }
        catch (Exception)
        {
            // Missing exporter metadata disables reuse, but a fresh native export can still succeed.
            return "";
        }
    }

    internal static List<Expectation> Capture(Document doc, Rule[] rules)
    {
        var rows = new List<Expectation>();
        foreach (var group in rules.GroupBy(r => r.Category))
        {
            if (!Enum.TryParse<BuiltInCategory>(group.Key, out var category) || !Enum.IsDefined(category))
                throw new InvalidDataException($"Unknown Revit category: {group.Key}");

            using var elements = new FilteredElementCollector(doc);
            foreach (var element in elements.OfCategory(category).WhereElementIsNotElementType())
            {
                string id = Compress(ExportUtils.GetExportId(doc, element.Id));
                string? mark = element.get_Parameter(BuiltInParameter.ALL_MODEL_MARK)?.AsString();
                string label = $"{element.Category.Name} {mark} [{element.Id.Value}]";
                foreach (var rule in group)
                {
                    var owner = rule.Source switch
                    {
                        "type" => doc.GetElement(element.GetTypeId()),
                        "instance" => element,
                        _ => throw new InvalidDataException($"Invalid source for {rule.Id}.")
                    };
                    rows.Add(new(element.UniqueId, id, label, rule.Id, Read(owner, rule)));
                }
            }
        }
        return rows;
    }

    private static object? Read(Element? owner, Rule rule)
    {
        if (owner == null) return null;
        string key = rule.Parameter;
        Parameter? value;
        if (Guid.TryParse(key, out var guid))
            value = owner.get_Parameter(guid);
        else if (key.StartsWith("name:", StringComparison.Ordinal))
        {
            var matches = owner.GetParameters(key[5..]);
            if (matches.Count > 1)
                throw new InvalidDataException($"Ambiguous parameter {key} on {owner.Id}. Use a GUID or built-in ID.");
            value = matches.SingleOrDefault();
        }
        else if (Enum.TryParse<BuiltInParameter>(key, out var builtIn) && Enum.IsDefined(builtIn))
            value = owner.get_Parameter(builtIn);
        else
            throw new InvalidDataException($"Unknown Revit parameter: {key}");

        if (value == null || !value.HasValue) return null;
        var spec = value.Definition.GetDataType();
        if (rule.Unit == null)
        {
            if (value.StorageType == StorageType.String) return value.AsString();
            if (value.StorageType == StorageType.Integer && spec == SpecTypeId.Int.Integer) return value.AsInteger();
            if (value.StorageType == StorageType.Double && spec == SpecTypeId.Number) return value.AsDouble();
        }
        else if (value.StorageType == StorageType.Double && spec == SpecTypeId.Length)
        {
            var unit = rule.Unit switch
            {
                "mm" => UnitTypeId.Millimeters, "cm" => UnitTypeId.Centimeters, "m" => UnitTypeId.Meters,
                _ => throw new InvalidDataException($"Unsupported length unit: {rule.Unit}")
            };
            return UnitUtils.ConvertFromInternalUnits(value.AsDouble(), unit);
        }
        throw new InvalidDataException($"Unsupported parameter type or units for {rule.Id} on {owner.Id}.");
    }

    internal static string Compress(Guid guid)
    {
        const string alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$";
        var bits = BinaryPrimitives.ReadUInt128BigEndian(guid.ToByteArray(bigEndian: true));
        Span<char> result = stackalloc char[22];
        for (int i = 21; i >= 0; --i, bits >>= 6)
            result[i] = alphabet[(int)(bits & 63)];
        return new string(result);
    }

    internal static void Export(Document doc, string directory)
    {
        const string name = "model.ifc";
        string path = Path.Combine(directory, name);
        if (File.Exists(path)) throw new IOException("The working IFC already exists.");

        using var options = new IFCExportOptions { FileVersion = IFCVersion.IFC4RV, FilterViewId = ElementId.InvalidElementId };
        options.AddOption("ExportIFCCommonPropertySets", "true");
        options.AddOption("AllowGUIDParameterOverride", "false"); // Match GetExportId, including on re-export.
        options.AddOption("StoreIFCGUID", "false");

        // Document.Export requires an open transaction. Keep the output, discard all model changes.
        using var tx = new Transaction(doc, "IFSee export");
        if (tx.Start() != TransactionStatus.Started) throw new InvalidOperationException("Could not start IFC export.");
        bool ok;
        try { ok = doc.Export(directory, name, options); }
        finally
        {
            if (tx.RollBack() != TransactionStatus.RolledBack)
                throw new InvalidOperationException("Revit could not roll back the IFC export transaction.");
        }
        if (!ok || !File.Exists(path) || new FileInfo(path).Length == 0)
            throw new IOException("The native exporter did not produce a working IFC.");
    }
}
