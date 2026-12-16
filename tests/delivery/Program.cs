using IFSee;

static void Check(bool valid)
{
    if (!valid) throw new Exception("Delivery assertion failed.");
}

static void Reject<T>(Action action) where T : Exception
{
    try { action(); }
    catch (T) { return; }
    throw new Exception($"Expected {typeof(T).Name}.");
}

string root = Directory.CreateTempSubdirectory("IFSeeTest-").FullName;
try
{
    string job = Directory.CreateDirectory(Path.Combine(root, "job")).FullName;
    string source = Path.Combine(job, "model.ifc"), report = Path.Combine(job, "report.json");
    string copy = Path.Combine(job, "reused.ifc");
    File.WriteAllText(source, "abc");
    File.WriteAllText(report, "{}");
    string digest = Delivery.Hash(source), reportDigest = Delivery.Hash(report);
    Check(digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");

    Check(!Delivery.TryReuse(source + ".missing", copy, digest));
    Check(!Delivery.TryReuse(source, copy, reportDigest));
    Check(!File.Exists(copy));
    Check(Delivery.TryReuse(source, copy, digest));
    Check(!Delivery.TryReuse(report, copy, reportDigest));
    Check(Delivery.Hash(copy) == digest);

    string Publish(string name) => Delivery.Publish(job, root, name, digest, reportDigest);
    string approved = Publish("r42");
    Reject<IOException>(() => Publish("r42"));
    Reject<ArgumentException>(() => Publish("../escape"));
    File.WriteAllText(source, "substitution");
    Reject<InvalidDataException>(() => Publish("r43"));
    File.WriteAllText(source, "abc");
    File.WriteAllText(report, "changed");
    Reject<InvalidDataException>(() => Publish("r43"));
    File.Delete(report);
    Reject<FileNotFoundException>(() => Publish("r43"));

    Check(Directory.GetFileSystemEntries(root).Length == 2);
    Check(Directory.GetFileSystemEntries(job).Length == 2);
    Check(Delivery.Hash(Path.Combine(approved, "model.ifc")) == digest);
    Check(Delivery.Hash(Path.Combine(approved, "report.json")) == reportDigest);
    Console.WriteLine("PASS: cache integrity, no overwrite, pair approval and failure recovery.");
}
finally { Directory.Delete(root, recursive: true); }
