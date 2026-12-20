using System.Text.Json;
using Autodesk.Revit.DB;
using System.IO;
using Rvt = Autodesk.Revit.Exceptions;

namespace IFSee.Sync;

internal sealed class Capture : IDisposable
{
    readonly Options options = new() { DetailLevel = ViewDetailLevel.Fine, ComputeReferences = false, IncludeNonVisibleObjects = false };
    readonly SolidOrShellTessellationControls controls = new() { LevelOfDetail = 0.5 };
    readonly HashSet<string> ancestors = new(StringComparer.Ordinal);
    readonly List<string> warnings = new();
    readonly CaptureLog log;
    int skipped, faceFallback, optionalErrors;
    readonly CaptureCache? cache;
    internal Capture(CaptureLog? diagnostics = null, CaptureCache? cache = null)
    {
        log = diagnostics ?? new CaptureLog();
        this.cache = cache;
    }
    internal int Reused { get; private set; }
    internal int Skipped => skipped;
    internal int MetadataErrors => optionalErrors;
    static bool Recoverable(Exception ex) => ex is NullReferenceException or InvalidDataException
        or Rvt.InvalidOperationException or Rvt.InvalidObjectException or Rvt.ArgumentException or Rvt.InternalException;

    internal int Count { get; private set; }
    internal List<object> Links { get; } = new();
    internal List<string> Warnings
    {
        get
        {
            var result = new List<string>(warnings);
            if (skipped > 0)
                result.Add($"{skipped} elements could not be captured. Snapshot is incomplete.");
            if (optionalErrors > 0)
                result.Add($"{optionalErrors} optional metadata reads failed. Check element properties and materials.");
            if (faceFallback > 0)
                result.Add($"{faceFallback} elements used per-face tessellation. Check curved surfaces and shell seams.");
            return result;
        }
    }

    public void Dispose()
    {
        options.Dispose();
        controls.Dispose();
    }

    internal void Read(Document host, Stream output)
    {
        using var origin = Transform.Identity;
        Walk(host, "", origin, output, "host");
    }

    void Walk(Document doc, string source, Transform world, Stream output, string scope)
    {
        log.At(scope, "document identity");
        var (id, kind) = ModelInfo.Identity(doc);
        ancestors.Add(id);
        string title = ModelInfo.Title(doc);
        if (kind == "session")
            warnings.Add($"{title} has no reliable persistent identity. Its history is scoped to this open session.");

        log.Stage = "worksets";
        var worksets = new Dictionary<WorksetId, string>();
        var closed = new List<string>();
        if (doc.IsWorkshared)
        {
            using var sets = new FilteredWorksetCollector(doc);
            foreach (Workset workset in sets.OfKind(WorksetKind.UserWorkset))
            {
                if (workset?.Id is not { } ws)
                {
                    warnings.Add($"{title}: a workset could not be identified. Check the workset list.");
                    continue;
                }
                worksets[ws] = workset.Name ?? "";
                if (!workset.IsOpen) closed.Add(worksets[ws]);
            }
            if (closed.Count > 0)
                warnings.Add($"{title}: {closed.Count} closed worksets. Snapshot is incomplete. " +
                             string.Join(", ", closed.Take(8)) + (closed.Count > 8 ? " …" : ""));
        }

        bool reuse = cache?.BeginScope(doc, source, world, closed) == true;

        // Do not filter by the active view: otherwise a crop or temporary hide would
        // masquerade as a deletion in the next revision.
        log.Stage = "collect elements";
        var linkIds = new List<ElementId>();
        using var all = new FilteredElementCollector(doc);
        foreach (Element e in all.WhereElementIsNotElementType().WhereElementIsViewIndependent())
        {
            CaptureCommand.CheckCancelled();
            log.At(scope, "element identity");
            object? row;
            try
            {
                var eid = e?.Id ?? throw new InvalidDataException("Missing element or ID.");
                log.Element = eid.Value;
                if (e is RevitLinkInstance) { linkIds.Add(eid); continue; }
                if (e is SpatialElement or Group or AssemblyInstance) continue;
                log.Stage = "category";
                var category = e!.Category;
                if (category is null || category.CategoryType != CategoryType.Model) continue;
                var bic = category.BuiltInCategory;
                log.Category = bic.ToString();
                row = Extract(doc, e, category, bic, source, world, worksets, reuse);
            }
            catch (Exception ex) when (Recoverable(ex))
            {
                Failed(title, ex);
                continue;
            }
            // A partial JSON record must never be allowed through the queue.
            if (row is null) continue;
            log.Stage = "write element";
            JsonSerializer.Serialize(output, row);
            output.WriteByte((byte)'\n');
            Count++;
        }

        foreach (var linkId in linkIds)
        {
            CaptureCommand.CheckCancelled();
            log.At(scope, "resolve link", linkId.Value);
            Document linked;
            string key;
            Transform childFrame;
            string name = $"Link {linkId.Value}";
            string path = Key(source, $"unresolved-{linkId.Value}");
            try
            {
                if (doc.GetElement(linkId) is not RevitLinkInstance link)
                    throw new InvalidDataException("Missing link instance.");
                path = Key(source, RequireUid(link));
                if (Resolve(doc, link.GetTypeId()) is not RevitLinkType type)
                    throw new InvalidDataException("Missing link type. Cannot establish nesting or attachment.");
                // A direct overlay is included. Nested overlays and duplicate nested instances are excluded.
                if (type.IsNestedLink || (source != "" && type.AttachmentType == AttachmentType.Overlay)) continue;
                name = Optional("link name", () => type.Name) ?? name;
                log.Stage = "open link";
                var child = link.GetLinkDocument();
                if (child is null)
                {
                    Links.Add(new { key = path, name, loaded = false });
                    warnings.Add($"{title}: link {name} [{linkId.Value}] is unloaded or unavailable. Its geometry was omitted.");
                    continue;
                }
                linked = child;
                log.Stage = "link identity";
                var linkedId = ModelInfo.Identity(linked).Id;
                key = path + "@" + linkedId;
                if (ancestors.Contains(linkedId) || ancestors.Count >= 32)
                    throw new InvalidDataException("Cyclic or excessively deep link.");
                var info = new { key, name, loaded = true, modelId = linkedId,
                                workshared = linked.IsWorkshared, revision = ModelInfo.Revision(linked) };
                log.Stage = "link transform";
                using var placement = link.GetTransform() ?? throw new InvalidDataException("No link transform.");
                childFrame = world.Multiply(placement) ?? throw new InvalidDataException("No composed link transform.");
                Links.Add(info);
            }
            catch (Exception ex) when (Recoverable(ex))
            {
                Links.Add(new { key = path, name, loaded = false });
                Failed(title, ex);
                continue;
            }
            // Never retry a link after any of its children may have been written.
            using (childFrame) Walk(linked, key, childFrame, output, $"{scope}/{linkId.Value}");
        }
        log.At(scope, "finish document");
        ancestors.Remove(id);
    }

    void Failed(string title, Exception ex)
    {
        skipped++;
        log.Issue("OMITTED", ex);
        if (skipped <= 12)
            warnings.Add($"{title}: element {log.Element?.ToString() ?? "unknown"} omitted during {log.Stage} ({ex.GetType().Name}).");
    }

    T? Optional<T>(string stage, Func<T?> read) where T : class
    {
        log.Stage = stage;
        try { return read(); }
        catch (Exception ex) when (Recoverable(ex))
        {
            optionalErrors++;
            log.Issue("OPTIONAL", ex);
            return null;
        }
    }

    static Element? Resolve(Document doc, ElementId? id) => id is null || id.Value < 0 ? null : doc.GetElement(id);
    static string RequireUid(Element e)
    {
        var uid = e.UniqueId;
        return string.IsNullOrWhiteSpace(uid) ? throw new InvalidDataException("Missing unique ID.") : uid;
    }

    static string Key(string source, string uid) => string.IsNullOrEmpty(source) ? uid : source + "/" + uid;

    object? Extract(Document doc, Element e, Category category, BuiltInCategory bic, string source,
                    Transform world, Dictionary<WorksetId, string> worksets, bool reuse)
    {
        log.Stage = "unique ID";
        var uid = RequireUid(e);
        var key = Key(source, uid);
        var stamp = cache is null ? null : CaptureCache.Describe(doc, e, bic, source.Length > 0);
        var old = reuse && stamp != null ? cache!.Find(key, stamp) : null;
        MeshBuilder? mesh = null;
        ElementId? material;
        if (old is null)
        {
            log.Stage = "read geometry";
            using GeometryElement? geometry = e.get_Geometry(options);
            if (geometry is null) return null;
            log.Stage = "tessellate geometry";
            mesh = new MeshBuilder();
            mesh.Append(geometry, world, controls);
            if (mesh.Indices.Count == 0)
            {
                if (mesh.HadFaces) throw new InvalidDataException("No usable triangles.");
                return null;
            }
            material = mesh.Material;
            if (mesh.MaterialError is { } materialError)
            {
                log.Stage = "material ID";
                optionalErrors++;
                log.Issue("OPTIONAL", materialError);
            }
        }
        else material = old.Material is long m ? new ElementId(m) : null;
        bool fallback = mesh?.FellBack ?? old!.Fallback;
        if (fallback) faceFallback++;
        // Re-read current instance, type, level, workset and colour on every pass.
        var typeElement = Optional("type", () => Resolve(doc, e.GetTypeId()) as ElementType);
        var categoryName = Optional("category name", () => category.Name) ?? bic.ToString();
        var properties = new Dictionary<string, object> { ["Category"] = categoryName };
        if (worksets.Count > 0 && Optional("workset", () => e.WorksetId) is { } ws &&
            worksets.TryGetValue(ws, out string? set)) properties["Workset"] = set;
        var typeName = Optional("type name", () => typeElement?.Name) ?? "";
        var familyName = Optional("family name", () => typeElement?.FamilyName);
        if (!string.IsNullOrWhiteSpace(familyName)) properties["Family"] = familyName;
        string? rating = Optional("fire rating", () => Text(e, BuiltInParameter.FIRE_RATING) ?? Text(typeElement, BuiltInParameter.FIRE_RATING));
        if (rating is not null) properties["FireRating"] = rating;
        var reference = Optional("type mark", () => Text(typeElement, BuiltInParameter.ALL_MODEL_TYPE_MARK)) ?? typeName;
        if (reference != "") properties["Reference"] = reference;
        string? mark = Optional("mark", () => Text(e, BuiltInParameter.ALL_MODEL_MARK));
        if (mark is not null) properties["Mark"] = mark;
        Optional("structural properties", () =>
        {
            var load = e.get_Parameter(BuiltInParameter.WALL_STRUCTURAL_SIGNIFICANT) ??
                       e.get_Parameter(BuiltInParameter.FLOOR_PARAM_IS_STRUCTURAL);
            if (load is { HasValue: true, StorageType: StorageType.Integer })
                properties["LoadBearing"] = load.AsInteger() != 0;
            if (typeElement is WallType wallType && wallType.Function is WallFunction.Exterior or WallFunction.Interior)
                properties["IsExternal"] = wallType.Function == WallFunction.Exterior;
            return properties;
        });

        string level = Optional("level", () => (Resolve(doc, e.LevelId) as Level)?.Name) ?? "";
        string? name = Optional("element name", () => e.Name);
        var row = new Dictionary<string, object>
        {
            ["key"] = key,
            ["uid"] = uid,
            ["name"] = string.IsNullOrWhiteSpace(name) ? categoryName : name,
            ["ifcClass"] = IfcClass(bic),
            ["level"] = level,
            ["type"] = typeName,
            ["source"] = source,
            ["properties"] = properties
        };
        if (mesh != null)
        {
            row["vertices"] = mesh.Vertices;
            row["indices"] = mesh.Indices;
        }
        else row["reuse"] = true;
        if (e is FamilyInstance family &&
            Optional("host", () => family.Host is Wall host ? RequireUid(host) : null) is string hostUid)
            row["hostKey"] = Key(source, hostUid);
        if (material is not null)
        {
            var color = Optional("material color", () =>
            {
                var c = (Resolve(doc, material) as Material)?.Color;
                return c is { IsValid: true } ? $"#{c.Red:x2}{c.Green:x2}{c.Blue:x2}" : null;
            });
            if (color is not null) row["color"] = color;
        }
        if (stamp != null) cache!.Remember(key, stamp, material?.Value, fallback);
        if (mesh is null) Reused++;
        log.Stage = "finish geometry";
        return row;
    }

    static string? Text(Element? e, BuiltInParameter key)
    {
        var parameter = e?.get_Parameter(key);
        if (parameter is not { StorageType: StorageType.String, HasValue: true }) return null;
        string? value = parameter.AsString();
        return string.IsNullOrWhiteSpace(value) ? null : value;
    }

    static string IfcClass(BuiltInCategory category) => category switch
    {
        BuiltInCategory.OST_Walls => "IfcWall",
        BuiltInCategory.OST_Floors => "IfcSlab",
        BuiltInCategory.OST_Doors => "IfcDoor",
        BuiltInCategory.OST_Windows => "IfcWindow",
        BuiltInCategory.OST_Columns or BuiltInCategory.OST_StructuralColumns => "IfcColumn",
        BuiltInCategory.OST_StructuralFraming => "IfcBeam",
        BuiltInCategory.OST_Roofs => "IfcRoof",
        BuiltInCategory.OST_Ceilings => "IfcCovering",
        BuiltInCategory.OST_CurtainWallMullions => "IfcMember",
        BuiltInCategory.OST_CurtainWallPanels => "IfcPlate",
        BuiltInCategory.OST_Furniture or BuiltInCategory.OST_Casework => "IfcFurniture",
        BuiltInCategory.OST_Stairs => "IfcStair",
        BuiltInCategory.OST_StairsRuns => "IfcStairFlight",
        BuiltInCategory.OST_StairsLandings => "IfcSlab",
        BuiltInCategory.OST_StairsRailing => "IfcRailing",
        BuiltInCategory.OST_Ramps => "IfcRamp",
        BuiltInCategory.OST_PipeCurves => "IfcPipeSegment",
        BuiltInCategory.OST_PipeFitting => "IfcPipeFitting",
        BuiltInCategory.OST_DuctCurves => "IfcDuctSegment",
        BuiltInCategory.OST_DuctFitting => "IfcDuctFitting",
        BuiltInCategory.OST_DuctTerminal => "IfcAirTerminal",
        BuiltInCategory.OST_LightingFixtures => "IfcLightFixture",
        BuiltInCategory.OST_PlumbingFixtures => "IfcSanitaryTerminal",
        _ => "IfcBuildingElementProxy"
    };
}
