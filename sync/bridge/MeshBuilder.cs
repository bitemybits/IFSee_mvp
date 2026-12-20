using Autodesk.Revit.DB;
using System.IO;
using Rvt = Autodesk.Revit.Exceptions;

namespace IFSee.Sync;

/// <summary>One tessellated occurrence, transformed into the host's internal frame in metres.</summary>
internal sealed class MeshBuilder
{
    readonly List<double> points = new();
    readonly List<int> faces = new();
    readonly Dictionary<(double, double, double), int> indices = new();
    internal IReadOnlyList<double> Vertices => points;
    internal IReadOnlyList<int> Indices => faces;
    internal bool FellBack { get; private set; }
    internal bool HadFaces { get; private set; }
    internal ElementId? Material { get; private set; }
    internal Exception? MaterialError { get; private set; }

    static bool GeometryFailure(Exception ex) => ex is not Rvt.OperationCanceledException &&
        ex is Rvt.InvalidOperationException or Rvt.ArgumentException or Rvt.InvalidObjectException or Rvt.InternalException;

    internal void Append(GeometryElement geometry, Transform parent, SolidOrShellTessellationControls controls)
    {
        try { AppendGeometry(geometry, parent, controls); }
        catch (Exception ex) when (GeometryFailure(ex))
        {
            throw new InvalidDataException($"Revit could not read the complete geometry ({ex.Message}).", ex);
        }
    }

    void AppendGeometry(GeometryElement geometry, Transform parent, SolidOrShellTessellationControls controls)
    {
        if (geometry is null || parent is null)
            throw new InvalidDataException("Missing geometry or placement.");
        foreach (GeometryObject item in geometry)
        {
            CaptureCommand.CheckCancelled();
            switch (item)
            {
                case null:
                    throw new InvalidDataException("Missing object in Revit geometry.");
                case GeometryInstance instance:
                {
                    // Symbol coordinates are local. Apply the composed transform exactly once.
                    using var local = instance.GetSymbolGeometry()
                        ?? throw new InvalidDataException("Missing instance symbol geometry.");
                    using var placement = instance.Transform
                        ?? throw new InvalidDataException("Missing instance placement.");
                    using var frame = parent.Multiply(placement);
                    AppendGeometry(local, frame, controls);
                    break;
                }
                case Solid solid:
                    AddSolid(solid, parent, controls);
                    break;
                case Mesh mesh when mesh.NumTriangles != 0:
                    HadFaces = true;
                    AddMesh(mesh, parent);
                    if (Material is null) ReadMaterial(() => mesh.MaterialElementId);
                    break;
            }
        }
    }

    void ReadMaterial(Func<ElementId?> read)
    {
        try { Material = read(); }
        catch (Exception ex) when (ex is NullReferenceException || GeometryFailure(ex)) { MaterialError ??= ex; }
    }

    void AddSolid(Solid solid, Transform transform, SolidOrShellTessellationControls controls)
    {
        var surfaces = solid.Faces ?? throw new InvalidDataException("Missing solid face collection.");
        if (surfaces.Size == 0) return; // Empty solids are common in family instances.
        HadFaces = true;
        int startPoint = points.Count, startIndex = faces.Count;
        try
        {
            AddShells(solid, transform, controls);
        }
        catch (Exception ex) when (ex is InvalidDataException || GeometryFailure(ex))
        {
            // A late shell failure must not leave triangles or orphaned vertex keys behind.
            // Keep earlier solids, including any vertices shared with this one.
            faces.RemoveRange(startIndex, faces.Count - startIndex);
            for (int i = startPoint; i < points.Count; i += 3)
                indices.Remove((points[i], points[i + 1], points[i + 2]));
            points.RemoveRange(startPoint, points.Count - startPoint);
            FellBack = true;
            for (int i = 0; i < surfaces.Size; i++)
            {
                CaptureCommand.CheckCancelled();
                var surface = surfaces.get_Item(i)
                    ?? throw new InvalidDataException($"Missing solid face {i} during fallback.", ex);
                using var mesh = surface.Triangulate()
                    ?? throw new InvalidDataException($"No triangulation for solid face {i}.", ex);
                AddMesh(mesh, transform);
            }
        }
        if (Material is null) ReadMaterial(() => surfaces.get_Item(0)?.MaterialElementId);
    }

    void AddShells(Solid solid, Transform transform, SolidOrShellTessellationControls controls)
    {
        using var shells = SolidUtils.TessellateSolidOrShell(solid, controls);
        if (shells is null || shells.ShellComponentCount <= 0)
            throw new InvalidDataException("Solid tessellation returned no shells.");
        bool mirrored = transform.HasReflection;
        for (int n = 0; n < shells.ShellComponentCount; n++)
        {
            using var shell = shells.GetShellComponent(n)
                ?? throw new InvalidDataException($"Missing shell {n}.");
            int count = shell.VertexCount, triangles = shell.TriangleCount;
            if (count < 3 || triangles <= 0) throw new InvalidDataException($"Empty shell {n}.");
            int start = faces.Count;
            var mapped = new int[count];
            for (int i = 0; i < mapped.Length; i++)
            {
                if ((i & 4095) == 0) CaptureCommand.CheckCancelled();
                mapped[i] = AddPoint(transform, shell.GetVertex(i));
            }
            for (int i = 0; i < triangles; i++)
            {
                if ((i & 4095) == 0) CaptureCommand.CheckCancelled();
                using var tri = shell.GetTriangle(i)
                    ?? throw new InvalidDataException($"Missing triangle {i} in shell {n}.");
                AddTriangle(mapped, tri.VertexIndex0, tri.VertexIndex1, tri.VertexIndex2, mirrored);
            }
            if (faces.Count == start) throw new InvalidDataException($"No usable triangles in shell {n}.");
        }
    }

    void AddMesh(Mesh mesh, Transform transform)
    {
        bool mirrored = transform.HasReflection;
        var source = mesh.Vertices;
        int triangles = mesh.NumTriangles;
        if (source is null || source.Count < 3 || triangles <= 0)
            throw new InvalidDataException("Missing mesh vertices or triangles.");
        var mapped = new int[source.Count];
        for (int i = 0; i < mapped.Length; i++)
        {
            if ((i & 4095) == 0) CaptureCommand.CheckCancelled();
            mapped[i] = AddPoint(transform, source[i]);
        }

        int start = faces.Count;
        for (int i = 0; i < triangles; i++)
        {
            if ((i & 4095) == 0) CaptureCommand.CheckCancelled();
            var tri = mesh.get_Triangle(i)
                ?? throw new InvalidDataException($"Missing mesh triangle {i}.");
            AddTriangle(mapped, tri.get_Index(0), tri.get_Index(1), tri.get_Index(2), mirrored);
        }
        if (faces.Count == start) throw new InvalidDataException("Mesh contains no usable triangles.");
    }

    int AddPoint(Transform transform, XYZ local)
    {
        if (local is null) throw new InvalidDataException("Missing vertex.");
        var world = transform.OfPoint(local);
        if (world is null || !double.IsFinite(world.X) || !double.IsFinite(world.Y) || !double.IsFinite(world.Z))
            throw new InvalidDataException("Missing or non-finite transformed vertex.");
        // Revit internal length is always feet, independently of the project display unit.
        var p = (Math.Round(world.X * 0.3048, 8), Math.Round(world.Y * 0.3048, 8), Math.Round(world.Z * 0.3048, 8));
        if (indices.TryGetValue(p, out int index)) return index;
        index = indices.Count;
        points.Add(p.Item1);
        points.Add(p.Item2);
        points.Add(p.Item3);
        indices[p] = index;
        return index;
    }

    void AddTriangle(int[] mapped, long i, long j, long k, bool mirrored)
    {
        if (i < 0 || j < 0 || k < 0 || i >= mapped.Length || j >= mapped.Length || k >= mapped.Length)
            throw new InvalidDataException("Triangle references a vertex outside its mesh.");
        int a = mapped[i], b = mapped[j], c = mapped[k];
        if (a == b || b == c || c == a) return;
        double Delta(int index, int axis) => points[3 * index + axis] - points[3 * a + axis];
        double ux = Delta(b, 0), uy = Delta(b, 1), uz = Delta(b, 2);
        double vx = Delta(c, 0), vy = Delta(c, 1), vz = Delta(c, 2);
        double x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx;
        if (x * x + y * y + z * z < 1e-28) return;
        faces.Add(a);
        faces.Add(mirrored ? c : b);
        faces.Add(mirrored ? b : c);
    }
}
