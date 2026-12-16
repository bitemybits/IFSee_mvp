using System;
using System.IO;
using System.Security.Cryptography;

namespace IFSee;

internal static class Delivery
{
    internal static string Hash(string path)
    {
        using var file = File.OpenRead(path);
        return Convert.ToHexString(SHA256.HashData(file)).ToLowerInvariant();
    }

    private static void CopyChecked(string source, string target, string expected)
    {
        using var input = File.OpenRead(source);
        using var output = new FileStream(target, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None);
        input.CopyTo(output);
        output.Flush(flushToDisk: true);
        output.Position = 0;
        if (!Convert.ToHexString(SHA256.HashData(output)).Equals(expected, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException($"Changed or damaged file: {Path.GetFileName(source)}");
    }

    internal static bool TryReuse(string source, string destination, string expectedSha256)
    {
        string temp = destination + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            CopyChecked(source, temp, expectedSha256);
            File.Move(temp, destination);
            return true;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            return false;
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }

    // Call only after explicit approval and a fresh revision check. Keep older pairs untouched.
    internal static string Publish(string jobDir, string parentDir, string name, string ifcSha256, string reportSha256)
    {
        if (string.IsNullOrWhiteSpace(name) || name is "." or ".." || name != Path.GetFileName(name)
            || name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0)
            throw new ArgumentException("Choose a single delivery folder name.", nameof(name));

        string destination = Path.Combine(parentDir, name);
        if (Directory.Exists(destination) || File.Exists(destination))
            throw new IOException("This delivery already exists. Choose a new folder name.");

        string stage = Path.Combine(parentDir, ".ifsee-" + Guid.NewGuid().ToString("N") + ".tmp");
        Directory.CreateDirectory(stage);
        try
        {
            CopyChecked(Path.Combine(jobDir, "model.ifc"), Path.Combine(stage, "model.ifc"), ifcSha256);
            CopyChecked(Path.Combine(jobDir, "report.json"), Path.Combine(stage, "report.json"), reportSha256);
            Directory.Move(stage, destination);
            return destination;
        }
        catch
        {
            Directory.Delete(stage, recursive: true);
            throw;
        }
    }
}
