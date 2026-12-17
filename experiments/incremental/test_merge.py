import json
from pathlib import Path
import tempfile
import unittest

import ifcopenshell
from ifcopenshell.guid import compress
from merge import census, digest, merge, Unsupported


def guid(n):
    return compress(f"{n:032x}")


def model(width, selective=False, other_width=3., style=False, move=False, extra=False):
    f = ifcopenshell.file(schema="IFC4")
    def point(x=0.):
        return f.create_entity("IfcCartesianPoint", Coordinates=(float(x), 0., 0.))
    axis = f.create_entity("IfcAxis2Placement3D", Location=point())
    context = f.create_entity("IfcGeometricRepresentationContext",
        ContextType="Model", CoordinateSpaceDimension=3, Precision=1e-5, WorldCoordinateSystem=axis)
    unit = f.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Name="METRE")
    units = f.create_entity("IfcUnitAssignment", Units=[unit])
    project = f.create_entity("IfcProject", GlobalId=guid(1), Name="Test",
        RepresentationContexts=[context], UnitsInContext=units)
    building = f.create_entity("IfcBuilding", GlobalId=guid(2), Name="Building")
    f.create_entity("IfcRelAggregates", GlobalId=guid(3), RelatingObject=project, RelatedObjects=[building])
    products = []
    for n, w in [(10, width), (11, other_width)]:
        if selective and n != 10 and not extra:
            continue
        placement = f.create_entity("IfcLocalPlacement", RelativePlacement=f.create_entity(
            "IfcAxis2Placement3D", Location=point(1 if move and n==10 else 0)))
        # Axis-aligned extruded box with a direct, private representation.
        profile = f.create_entity("IfcRectangleProfileDef", ProfileType="AREA", XDim=float(w), YDim=1.)
        solid = f.create_entity("IfcExtrudedAreaSolid", SweptArea=profile,
            ExtrudedDirection=f.create_entity("IfcDirection", DirectionRatios=(0.,0.,1.)), Depth=2.)
        shape = f.create_entity("IfcShapeRepresentation", ContextOfItems=context,
            RepresentationIdentifier="Body", RepresentationType="SweptSolid", Items=[solid])
        rep = f.create_entity("IfcProductDefinitionShape", Representations=[shape])
        e = f.create_entity("IfcBuildingElementProxy", GlobalId=guid(n), Name=f"Proxy {n}",
            ObjectPlacement=placement, Representation=rep)
        products.append(e)
        if style and n == 10:
            colour = f.create_entity("IfcColourRgb", Red=1., Green=0., Blue=0.)
            shading = f.create_entity("IfcSurfaceStyleShading", SurfaceColour=colour)
            surface = f.create_entity("IfcSurfaceStyle", Side="BOTH", Styles=[shading])
            f.create_entity("IfcStyledItem", Item=solid, Styles=[surface])
    f.create_entity("IfcRelContainedInSpatialStructure", GlobalId=guid(4),
        RelatedElements=products, RelatingStructure=building)
    return f


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.previous = self.run_folder("before", model(1.), model(1., True), 1)
        self.out = self.root / "candidate.ifc"

    def run_folder(self, name, full, delta, saves):
        folder = self.root / name
        folder.mkdir()
        full.write(str(folder / "full.ifc"))
        delta.write(str(folder / "delta.ifc"))
        manifest = {"format": 1, "revision": {
            "model": "test.rvt", "revitBuild": "2025 test", "exporter": "synthetic",
            "fingerprint": str(saves), "saves": saves},
            "selected": [{"globalId": guid(10)}], "fullMs": 100, "deltaMs": 10,
            "fullSha256": digest(folder / "full.ifc"), "deltaSha256": digest(folder / "delta.ifc")}
        (folder / "probe.json").write_text(json.dumps(manifest))
        return folder

    def reject(self, full, delta, pattern):
        current = self.run_folder("after", full, delta, 2)
        with self.assertRaisesRegex(Unsupported, pattern):
            merge(self.previous, current, self.out)
        self.assertFalse(self.out.exists())

    def test_geometry_update_matches_full_reference(self):
        current = self.run_folder("after", model(2.), model(2., True), 2)
        result = merge(self.previous, current, self.out)
        self.assertEqual(result["targets"], 1)
        self.assertEqual(census(ifcopenshell.open(str(self.out))), census(model(2.)))
        self.assertEqual(census(ifcopenshell.open(str(self.previous / "full.ifc"))), census(model(1.)))
        with self.assertRaisesRegex(Unsupported, "already exists"):
            merge(self.previous, current, self.out)

    def test_untracked_change(self):
        self.reject(model(2., other_width=4.), model(2., True), "differs")

    def test_option_ignored(self):
        self.reject(model(2.), model(2., extra=True), "unexpected")

    def test_missing_target(self):
        delta = model(2., True)
        delta.by_type("IfcElement")[0].GlobalId = guid(99)
        self.reject(model(2.), delta, "missed targets")

    def test_added_element(self):
        full, delta = model(2.), model(2., True)
        full.by_type("IfcElement")[0].GlobalId = guid(20)
        delta.by_type("IfcElement")[0].GlobalId = guid(20)
        current = self.run_folder("after", full, delta, 2)
        manifest = json.loads((current / "probe.json").read_text())
        manifest["selected"] = [{"globalId": guid(20)}]
        (current / "probe.json").write_text(json.dumps(manifest))
        with self.assertRaisesRegex(Unsupported, "Additions"):
            merge(self.previous, current, self.out)
        self.assertFalse(self.out.exists())

    def test_style_inverse(self):
        self.reject(model(2., style=True), model(2., True, style=True), "inverse geometry")

    def test_placement(self):
        self.reject(model(2., move=True), model(2., True, move=True), "Placement changed")

    def test_changed_relationship(self):
        full = model(2.)
        full.by_type("IfcRelContainedInSpatialStructure")[0].Name = "changed"
        self.reject(full, model(2., True), "differs")

    def test_hash_mismatch(self):
        current = self.run_folder("after", model(2.), model(2., True), 2)
        with (current / "delta.ifc").open("a") as f:
            f.write(" ")
        with self.assertRaisesRegex(Unsupported, "hash mismatch"):
            merge(self.previous, current, self.out)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
