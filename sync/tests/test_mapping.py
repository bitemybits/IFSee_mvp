"""Cross-check Revit fallback mapping and property sets against the pinned IFC4 schema."""
import unittest
from copy import deepcopy

import ifcopenshell as ifc
from ifcopenshell import validate
from ifcopenshell.util.pset import get_template

from ifsee import native
from ifsee.capture import normalize
from ifsee.fields import props, value_type
from ifsee.mapping import _CATEGORIES, _COMMON, common_fields, map_class
from ifsee.quality import MappingAudit


PROXY = "IfcBuildingElementProxy"


def raw(label, cls=PROXY):
    return dict(ifcClass=cls, name="Window", type="Doors", level="P1", source="",
                uid=label, key=label, vertices=[0,0,0, 1,0,0, 0,1,0], indices=[0,1,2],
                properties=dict(Category=label, Family="Wall", Workset="Architecture",
                                IsExternal=False, LoadBearing=True, Reference="T-03",
                                FireRating="EI60", Mark="007"))


class MappingTests(unittest.TestCase):
    def test_bridge_class_has_priority_and_conflicts_are_reported(self):
        for label, cls, reason in [
                ("Wände", "IfcWall", "bridge"),
                ("OST_Sprinklers", "IfcFireSuppressionTerminal", "bridge"),
                ("Structural Framing", "IfcMember", "bridge"),
                ("Structural Framing", "IfcBeam", "broad"),
                ("Generic Models", "IfcDiscreteAccessory", "bridge"),
                ("Doors", "IfcWindow", "conflict")]:
            row = raw(label, cls)
            before = deepcopy(row)
            self.assertEqual(map_class(row), (cls, reason))
            self.assertEqual(row, before)

    def test_localized_labels_and_builtin_tokens(self):
        for label, cls in [
                ("OST_FlexPipeCurves", "IfcPipeSegment"),
                ("Chemins de câbles", "IfcCableCarrierSegment"),
                ("  KABELTRASSEN  ", "IfcCableCarrierSegment"),
                ("Raccordi passerella", "IfcCableCarrierFitting"),
                ("Sprinklers", "IfcFireSuppressionTerminal"),
                ("OST_DuctInsulations", "IfcCovering"),
                ("Fene\u0302tres", "IfcWindow")]:
            row = raw(label)
            self.assertEqual(map_class(row), (cls, "category"))
            self.assertEqual(row["properties"]["Category"], label)
            self.assertEqual(row["ifcClass"], PROXY)

    def test_no_guessing_from_names_partial_matches_or_ambiguous_categories(self):
        for label in ["", "Generic Models", "OST_StructuralFoundation", "Structural Framing",
                      "Specialty Equipment", "Mechanical Equipment", "Furniture Systems",
                      "Walls and Doors", "OST_WallsCutPattern", 42, None]:
            self.assertEqual(map_class(raw(label)), (PROXY, "proxy"))
        row = raw("Walls")
        del row["properties"]["Category"]
        self.assertEqual(map_class(row), (PROXY, "proxy"))

    def test_audit_counts_conflicts_proxies_and_present_false_values(self):
        audit = MappingAudit()
        for row in [raw("Walls"), raw("Walls"), raw("Doors", "IfcWindow"),
                    raw("Generic Models"), raw("Ducts", "IfcDuctSegment")]:
            cls, reason = map_class(row)
            row.update(ifcClass=cls, mappingVersion=2, mappingReason=reason)
            audit.inspect(row)
        report = audit.report()
        self.assertEqual(report["review"], 2)
        reasons = {c["reason"]: c["count"] for c in report["categories"]}
        self.assertEqual(reasons, dict(category=2, proxy=1, conflict=1, bridge=1))
        fields = {f["name"]: f for f in report["fields"]}
        self.assertEqual(fields["IsExternal"]["count"], 5)
        self.assertEqual(fields["Reference"]["count"], 5)
        self.assertIn("IFSee_Revit", fields["Reference"]["groups"])
        self.assertIn("Pset_WallCommon", fields["Reference"]["groups"])

    def test_all_category_targets_round_trip_as_ifc4_occurrences(self):
        model = ifc.file(schema="IFC4")
        info = dict(modelId="test", name="Test", levels=["P1"])
        index = native.init_project(model, info)
        native.init_levels(model, info, index)
        for cls, token, *labels in _CATEGORIES:
            for label in [token, *labels]:
                self.assertEqual(map_class(raw(label)), (cls, "category"), label)
            item, shape = normalize(raw(token), "test", set())
            item.update(ifcClass=cls, mappingVersion=2)
            native.create_product(model, index, dict(item=item, mesh=shape), native.MeshInputs(None), {})
        result = ifc.file.from_string(model.to_string())
        by_tag = {p.Tag: p for p in result.by_type("IfcElement")}
        self.assertEqual({tag: p.is_a() for tag, p in by_tag.items()},
                         {token: cls for cls, token, *_ in _CATEGORIES})
        for token, product in by_tag.items():
            values = {}
            for rel in product.IsDefinedBy:
                pset = rel.RelatingPropertyDefinition
                if pset.Name == "IFSee_Identity":
                    continue
                for field in pset.HasProperties:
                    if field.Name == "Reference" and pset.Name.startswith("Pset_"):
                        self.assertEqual(field.NominalValue.is_a(), "IfcIdentifier")
                    self.assertNotIn(field.Name, values)
                    values[field.Name] = field.NominalValue.wrappedValue
            self.assertEqual(values, raw(token)["properties"])
        log = validate.json_logger()
        validate.validate(result, log, express_rules=True)
        self.assertFalse(log.statements, str(log.statements[:2]))

    def test_common_fields_match_typed_occurrence_templates(self):
        schema = ifc.schema_by_name("IFC4")
        template = get_template("IFC4")
        supported = dict(Reference="IfcIdentifier", FireRating="IfcLabel",
                         IsExternal="IfcBoolean", LoadBearing="IfcBoolean")
        expected = {}
        for entry in schema.declarations():
            if not isinstance(entry, ifc.ifcopenshell_wrapper.entity) or entry.is_abstract():
                continue
            parent = entry
            while parent and parent.name() != "IfcElement":
                parent = parent.supertype()
            if parent is None:
                continue
            cls = entry.name()
            allowed = frozenset(
                prop.Name for pset in template.get_applicable(cls)
                if pset.Name == "Pset_" + cls[3:] + "Common"
                for prop in pset.HasPropertyTemplates
                if prop.TemplateType == "P_SINGLEVALUE" and prop.Name in supported
                and prop.PrimaryMeasureType == supported[prop.Name])
            if allowed:
                expected[cls] = allowed
            self.assertIsInstance(common_fields(cls), frozenset)
            self.assertEqual(common_fields(cls), allowed, cls)
        self.assertEqual(_COMMON, expected)

    def test_main_parameters_are_preserved_and_typed(self):
        for cls in ("IfcWall", "IfcDoor", "IfcRailing", "IfcStairFlight", "IfcDuctSegment", PROXY):
            row = dict(raw("Example", cls), mappingVersion=2)
            groups = dict(props(row))
            group = "Pset_" + cls[3:] + "Common"
            common = groups.get(group, {})
            self.assertEqual(set(common), common_fields(cls))
            self.assertFalse(common.keys() & groups["IFSee_Revit"].keys())
            self.assertEqual({**groups["IFSee_Revit"], **common}, row["properties"])
            self.assertEqual(groups["IFSee_Identity"]["Type"], row["type"])
            for k, v in common.items():
                kind = {"Reference":"IfcIdentifier", "FireRating":"IfcLabel"}.get(k, "IfcBoolean")
                self.assertEqual(value_type(v, group, k, row), kind)

    def test_ill_typed_and_overlength_values_remain_custom_and_legacy_is_unchanged(self):
        row = raw("Doors", "IfcDoor")
        legacy = dict(props(row))["Pset_DoorCommon"]
        self.assertIn("LoadBearing", legacy)
        self.assertEqual(value_type(legacy["Reference"], "Pset_DoorCommon", "Reference", row),
                         "IfcLabel")
        row["mappingVersion"] = 2
        row["properties"].update(Reference="x"*256, IsExternal=1, FireRating=60)
        groups = dict(props(row))
        self.assertNotIn("Pset_DoorCommon", groups)
        self.assertEqual(groups["IFSee_Revit"], row["properties"])
