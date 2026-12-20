using Autodesk.Revit.DB;
using System.Runtime.CompilerServices;
using System.Security.Cryptography;
using System.Text;

namespace IFSee.Sync;

internal static class ModelInfo
{
    static readonly ConditionalWeakTable<Document,string> TemporaryModels = new();

    internal static Dictionary<string, object> Header(Document doc, DateTimeOffset started)
    {
        var identity = Identity(doc);
        return new()
        {
            ["format"] = 1,
            ["modelId"] = identity.Id,
            ["name"] = Title(doc),
            ["workshared"] = doc.IsWorkshared,
            ["revision"] = Revision(doc),
            ["startedAt"] = started.ToString("O"),
            ["identityKind"] = identity.Kind,
            ["revitVersion"] = doc.Application?.VersionNumber ?? "unknown",
            ["modified"] = doc.IsModified,
            ["detached"] = doc.IsDetached
        };
    }

    internal static string Revision(Document doc)
    {
        DocumentVersion v = Document.GetDocumentVersion(doc);
        return (v is null ? "unknown" : $"{v.VersionGUID:N}.{v.NumberOfSaves}") + (doc.IsModified ? "+local" : "");
    }

    internal static string Title(Document doc) =>
        !string.IsNullOrWhiteSpace(doc.Title) ? doc.Title : doc.IsDetached ? "Detached project" : "Unsaved project";

    // WorksharingCentralGUID is a Revit Server concept only. Central file paths are
    // used for LAN projects so each user's local copy resolves to the same source.
    internal static (string Id, string Kind) Identity(Document doc)
    {
        static (string, string) Hash(string kind, string material) =>
            (Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(kind + "|" + material))).ToLowerInvariant(), kind);

        if (!doc.IsDetached)
        {
            if (doc.IsModelInCloud)
            {
                var path = doc.GetCloudModelPath();
                if (path is null || path.GetModelGUID() == Guid.Empty || path.GetProjectGUID() == Guid.Empty)
                    return Session();
                return Hash("cloud", $"{path.GetProjectGUID():N}|{path.GetModelGUID():N}");
            }
            string project = doc.ProjectInformation?.UniqueId ?? "";
            if (doc.IsWorkshared)
            {
                var path = doc.GetWorksharingCentralModelPath();
                if (path is not null)
                {
                    if (path.ServerPath)
                    {
                        try
                        {
                            Guid central = doc.WorksharingCentralGUID;
                            if (central != Guid.Empty) return Hash("server", central.ToString("N"));
                        }
                        catch (Autodesk.Revit.Exceptions.InvalidOperationException) { /* Older server model */ }
                    }
                    string centralPath = ModelPathUtils.ConvertModelPathToUserVisiblePath(path);
                    if (!string.IsNullOrWhiteSpace(centralPath))
                        return Hash("central", project + "|" + centralPath.ToUpperInvariant());
                }
            }
            else if (!string.IsNullOrWhiteSpace(doc.PathName))
                return Hash("local", project + "|" + doc.PathName.ToUpperInvariant());
        }
        // Distinct detached copies of a central share their original project UID.
        // Do not merge their histories into the original while they are unsaved.
        return Session();

        (string, string) Session() => Hash("session", TemporaryModels.GetValue(doc, _ => Guid.NewGuid().ToString("N")));
    }
}
