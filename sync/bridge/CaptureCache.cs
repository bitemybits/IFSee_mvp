using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Events;
using System.IO;

namespace IFSee.Sync;

// A single active session. Only primitives survive between commands besides the
// open host document. Revit callbacks run on the UI thread, never on the server.
internal sealed class CaptureCache
{
    internal sealed record Stamp(long Id, Guid Version, long TypeId, Guid TypeVersion,
                                 long HostId, long LevelId, BuiltInCategory Category, bool Linked);
    internal sealed record Entry(Stamp Stamp, long? Material, bool Fallback);
    sealed record Frame(string Revision, string[] Closed, double[] Transform);
    sealed class Session(Document doc, string model, string id)
    {
        internal readonly Document Doc = doc;
        internal readonly string Model = model, Id = id;
        internal readonly Dictionary<string,Entry> Rows = new();
        internal readonly Dictionary<string,Frame> Frames = new();
        internal readonly HashSet<long> Dirty = new();
    }

    static Session? last;
    static bool listening;
    static long generation;
    readonly Session next;
    readonly Session? prior;
    readonly long started;
    internal string? BaseId => prior?.Id;

    // VersionGuid alone misses edits, undo and redo between saves.
    static void Changed(object? sender, DocumentChangedEventArgs args)
    {
        generation++;
        if (last is null) return;
        try
        {
            if (!ReferenceEquals(last.Doc, args.GetDocument())) { last = null; return; }
            foreach (var id in args.GetAddedElementIds()) last.Dirty.Add(id.Value);
            foreach (var id in args.GetModifiedElementIds()) last.Dirty.Add(id.Value);
            foreach (var id in args.GetDeletedElementIds()) last.Dirty.Add(id.Value);
        }
        catch (Exception) { last = null; } // Never disrupt a Revit transaction.
    }

    internal CaptureCache(Document doc, string root, string model, string id, CaptureLog log)
    {
        started = generation;
        next = new(doc, model, id);
        try
        {
            if (!listening)
            {
                doc.Application.DocumentChanged += Changed;
                doc.Application.DocumentClosing += (_, _) => { last = null; generation++; };
                listening = true;
            }
            if (last is null || !ReferenceEquals(last.Doc, doc) || last.Model != model ||
                File.Exists(Path.Combine(root, "force-full.flag"))) return;
            // A queued, failed or discarded capture is not a source of geometry.
            string receipt = Path.Combine(root, "data", "capture-base", model + ".txt");
            if (!File.Exists(receipt) || new FileInfo(receipt).Length != 32 || File.ReadAllText(receipt) != last.Id) return;
            // Resolve hosts before enumeration. An inserted or removed door can
            // change the wall even when the wall precedes the door in the collector.
            foreach (long changed in last.Dirty.ToArray())
            {
                CaptureCommand.CheckCancelled();
                Element? item = doc.GetElement(new ElementId(changed));
                if (item is Family or Group or AssemblyInstance) return;
                if (item is FamilyInstance { Host: { } host }) last.Dirty.Add(host.Id.Value);
            }
            if (last.Dirty.Count > 0)
            {
                // Revit IDs are local to a document. Propagate type and level
                // changes before checking both ends of a host relationship.
                var hostRows = last.Rows.Values.Select(row => row.Stamp).Where(s => !s.Linked);
                foreach (var s in hostRows)
                    if (last.Dirty.Contains(s.TypeId) || last.Dirty.Contains(s.LevelId))
                        last.Dirty.Add(s.Id);
                foreach (var s in hostRows)
                    if (s.HostId >= 0 && last.Dirty.Contains(s.Id)) last.Dirty.Add(s.HostId);
            }
            prior = last;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or
            Autodesk.Revit.Exceptions.ApplicationException or InvalidOperationException)
        {
            if (ex is Autodesk.Revit.Exceptions.OperationCanceledException) throw;
            log.Write("Full capture. Change tracking unavailable: " + ex.GetType().Name);
        }
    }

    internal void Commit(bool complete) =>
        last = complete && listening && generation == started ? next : null;

    internal bool BeginScope(Document doc, string source, Transform world, List<string> closed)
    {
        // Linked geometry is already transformed into host coordinates. Require
        // the same saved link, composed basis, translation and workset state.
        string revision = source.Length == 0 ? "" : ModelInfo.Revision(doc);
        if (source.Length > 0 && (doc.IsModified || revision.StartsWith("unknown") ||
                                  revision.StartsWith(Guid.Empty.ToString("N")))) return false;
        var xyz = new[] {world.Origin, world.BasisX, world.BasisY, world.BasisZ};
        var frame = new Frame(revision, closed.Order(StringComparer.Ordinal).ToArray(),
            xyz.SelectMany(p => new[] {p.X, p.Y, p.Z}).ToArray());
        next.Frames[source] = frame;
        return prior != null && prior.Frames.TryGetValue(source, out var old) &&
            old.Revision == revision && old.Closed.SequenceEqual(frame.Closed) &&
            old.Transform.SequenceEqual(frame.Transform);
    }

    internal static Stamp? Describe(Document doc, Element e, BuiltInCategory category, bool linked)
    {
        try
        {
            var type = e.GetTypeId();
            var version = e.VersionGuid;
            if (type is null || version == Guid.Empty) return null;
            var typeVersion = type.Value < 0 ? Guid.Empty : doc.GetElement(type)?.VersionGuid ?? Guid.Empty;
            if (type.Value >= 0 && typeVersion == Guid.Empty) return null;
            return new(e.Id.Value, version, type.Value, typeVersion,
                (e as FamilyInstance)?.Host?.Id.Value ?? -1, e.LevelId?.Value ?? -1, category, linked);
        }
        catch (Exception ex) when (ex is Autodesk.Revit.Exceptions.ApplicationException or NullReferenceException)
        {
            if (ex is Autodesk.Revit.Exceptions.OperationCanceledException) throw;
            return null; // Transient/versionless elements always use normal extraction.
        }
    }

    internal Entry? Find(string key, Stamp stamp)
    {
        if (prior == null || !prior.Rows.TryGetValue(key, out var entry) || stamp != entry.Stamp) return null;
        var dirty = prior.Dirty;
        return !stamp.Linked && (dirty.Contains(stamp.Id) || dirty.Contains(stamp.TypeId) ||
            dirty.Contains(stamp.HostId) || dirty.Contains(stamp.LevelId)) ? null : entry;
    }

    internal void Remember(string key, Stamp stamp, long? material, bool fallback) =>
        next.Rows[key] = new(stamp, material, fallback);
}
