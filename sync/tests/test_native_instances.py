"""Exercise the actual native IFC worker independently of queue scheduling."""
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest import TestCase

import ifcopenshell as ifc
from ifcopenshell import geom
from ifsee.capture import encode, gid, normalize
from ifsee.mesh import pack
from ifsee.progress import Job
from ifsee.store import native


def wall(key, x, width=2, rating="EI60", color="#123456"):
    row = dict(uid=key, key=key, source="", name="Wall", type="W", ifcClass="IfcWall", level="P0",
               properties={"FireRating":rating, "Reference":"Wall", "LoadBearing":False}, color=color,
               vertices=[x,0,0,x+width,0,0,x,1,0], indices=[0,1,2])
    return normalize(row, "test", set())


def stage(base, rows, changed=None, geometry=None):
    base.mkdir(exist_ok=True)
    (base/"request.json").write_bytes(encode(dict(modelId="test", name="Project", levels=["P0"],
        incremental=changed is not None,total=len(rows), patchCount=len(rows if changed is None else changed))))
    offsets = {}
    with (base/"patch.ndjson").open("wb") as stream, (base/"verify.ndjson").open("wb") as audit, (
            base/"meshes.bin").open("wb") as binary:
        for item, shape in rows:
            audit.write(encode(item)+b"\n")
            if changed is not None and item["key"] not in changed:
                continue
            entry = dict(item=item, shared=True)
            if geometry is None or item["key"] in geometry:
                key = item["shape"]
                if key not in offsets:
                    data = pack(shape)
                    offsets[key] = binary.tell(), len(data)
                    binary.write(data)
                start,length = offsets[key]
                entry.update(meshRef=key, meshOffset=start, meshLength=length)
            stream.write(encode(entry)+b"\n")


class NativeInstances(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)/"start"
        self.rows = [wall("a", 0), wall("b", 10), wall("c", 20, color="#888888")]

    def build(self, base, publish=True):
        native("build", base, job=Job("test"))
        if publish:
            path = base.with_suffix(".ifc")
            native("publish", base, path, job=Job("test"))
            return ifc.open(path)

    def test_shared_geometry_edits_are_isolated(self):
        rows = self.rows
        stage(self.base, rows)
        self.assertEqual((self.base/"meshes.bin").stat().st_size, len(pack(rows[0][1])))
        first = self.build(self.base)
        self.assertEqual(len(first.by_type("IfcTriangulatedFaceSet")), 2)
        self.assertEqual(len(first.by_type("IfcMappedItem")), 3)
        self.assertEqual(len(first.by_type("IfcStyledItem")), 2)
        original = json.loads((self.base/"index.json").read_bytes())["products"]
        self.assertEqual(original["a"]["mapId"], original["b"]["mapId"])
        self.assertNotEqual(original["a"]["mapId"], original["c"]["mapId"])

        second = shutil.copytree(self.base, self.base.parent/"move")
        rows[1] = wall("b", 15, rating="EI120")
        stage(second, rows, {"b"}, set())
        self.assertEqual((second/"meshes.bin").stat().st_size, 0)
        moved = self.build(second)
        self.assertEqual(len(moved.by_type("IfcTriangulatedFaceSet")), 2)
        self.assertEqual(json.loads((second/"index.json").read_bytes())["products"]["b"]["mapId"],
                         original["b"]["mapId"])

        third = shutil.copytree(second, self.base.parent/"edit")
        rows[1] = wall("b", 15, width=4, rating="EI120")
        stage(third, rows, {"b"}, {"b"})
        edited = self.build(third)
        self.assertEqual(len(edited.by_type("IfcTriangulatedFaceSet")), 3)
        after = json.loads((third/"index.json").read_bytes())["products"]
        self.assertEqual(after["a"]["mapId"], original["a"]["mapId"])
        self.assertNotEqual(after["b"]["mapId"], original["b"]["mapId"])
        settings = geom.settings()
        settings.set("use-world-coords", True)
        for model, key, bounds in [(first, "b", (10.,12.)), (moved, "b", (15.,17.)),
                                  (edited, "a", (0.,2.)), (edited, "b", (15.,19.)),
                                  (edited, "c", (20.,22.))]:
            product = model.by_guid(gid("test","product",key))
            instance = geom.create_shape(settings, product)
            xs = instance.geometry.verts[0::3]
            self.assertEqual((min(xs),max(xs)), bounds)

    def test_add_properties_to_existing_and_new_sets_without_geometry(self):
        rows = self.rows
        stage(self.base, rows)
        self.build(self.base, publish=False)
        rows[0][0]["properties"].update(IsExternal=True, Mark="Building A")
        stage(self.base, rows, {"a"}, set())
        self.assertEqual((self.base/"meshes.bin").stat().st_size, 0)
        model = self.build(self.base)
        self.assertEqual(len(model.by_type("IfcTriangulatedFaceSet")), 2)
        for key in ("a","b"):
            obj = model.by_guid(gid("test", "product", key))
            values = {p.Name:p.NominalValue.wrappedValue for rel in obj.IsDefinedBy
                      for p in rel.RelatingPropertyDefinition.HasProperties}
            if key == "a":
                self.assertIs(values["IsExternal"], True)
                self.assertEqual(values["Mark"], "Building A")
            else:
                self.assertNotIn("IsExternal", values)
                self.assertNotIn("Mark", values)

    def test_typed_reference_round_trip_and_legacy_labels(self):
        rows = self.rows
        rows[0][0].pop("mappingVersion", None)
        rows[1][0]["mappingVersion"] = 2
        stage(self.base, rows)
        self.build(self.base, publish=False)
        rows[1][0]["properties"]["Reference"] = "W-101"
        stage(self.base, rows, {"b"}, set())
        model = self.build(self.base)
        for key, kind, value in (("a","IfcLabel","Wall"), ("b","IfcIdentifier","W-101")):
            obj = model.by_guid(gid("test", "product", key))
            ref, = [p.NominalValue for rel in obj.IsDefinedBy
                    for p in rel.RelatingPropertyDefinition.HasProperties if p.Name=="Reference"]
            self.assertEqual((ref.is_a(),ref.wrappedValue), (kind,value))

    def test_mesh_digest_and_bounds_checked(self):
        for mode in ["digest", "range"]:
            root = self.base.parent/mode
            stage(root, self.rows)
            stream = root/"patch.ndjson"
            entries = [json.loads(line) for line in stream.read_bytes().splitlines()]
            if mode == "digest":
                (root/"meshes.bin").write_bytes(pack(wall("bad", 0, width=9)[1]))
            else:
                entries[1]["meshOffset"] += 1
                stream.write_bytes(b"".join(encode(row)+b"\n" for row in entries))
            with self.assertRaisesRegex(RuntimeError, "mesh"):
                self.build(root, publish=False)
