import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from xmlschema.exceptions import XMLResourceForbidden

from checker.reader import observe, open_model, run_ids


SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "pass"


class ReaderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.model = open_model(SAMPLE / "model.ifc", "IFC4")
        self.ids = (SAMPLE / "requirements.ids").read_text(encoding="utf-8")

    def test_reject_malformed_step_and_duplicate_guid(self):
        text = (SAMPLE / "model.ifc").read_text(encoding="utf-8")
        a, b, _ = self.model.by_type("IfcDoor")
        path = self.folder / "invalid.ifc"
        for bad in (text[:-30], text.replace("DATA;", "DATA;garbage;"),
                    text.replace(",$,$);", ",$ $);"), text.replace(b.GlobalId, a.GlobalId)):
            path.write_text(bad, encoding="utf-8")
            with self.assertRaises(ValueError):
                open_model(path, "IFC4")

    def test_explicit_property_unit_before_project_unit(self):
        text = (SAMPLE / "model.ifc").read_text(encoding="utf-8")
        text = text.replace("IFCLENGTHMEASURE(0.2),$", "IFCLENGTHMEASURE(20.),#999")
        text = text.replace("ENDSEC;\nEND-ISO", "#999=IFCSIUNIT(*,.LENGTHUNIT.,.CENTI.,.METRE.);\nENDSEC;\nEND-ISO")
        path = self.folder / "units.ifc"
        path.write_text(text, encoding="utf-8")
        model = open_model(path, "IFC4")
        request = json.loads((SAMPLE / "request.json").read_text(encoding="utf-8"))
        rule = next(r for r in request["profile"]["rules"] if r["ifcClass"] == "IfcWall")
        values = observe(model, model.by_type("IfcWall")[0].GlobalId, rule)
        self.assertEqual((values["instance"], values["instanceUnit"]), (20, "cm"))

    def evaluate(self, contents):
        path = self.folder / "project.ids"
        path.write_text(contents, encoding="utf-8")
        return run_ids(self.model, path)

    def test_local_ids_version_filter(self):
        other = self.ids.replace("IFC4", "IFC2X3").replace("EI60", "EI90")
        with self.assertRaisesRegex(ValueError, "No IDS specification"):
            self.evaluate(other)
        mixed = other.split("</specifications>")[0] + self.ids.split("<specifications>")[1]
        with patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected network call")) as dns:
            self.assertEqual(self.evaluate(mixed), [])
            declaration = '<!DOCTYPE ids [<!ENTITY external SYSTEM "https://example.invalid/">]>'
            with self.assertRaises(XMLResourceForbidden):
                self.evaluate(declaration + self.ids.replace("IFSee example", "&external;"))
            dns.assert_not_called()

    def test_ids_existence_and_prohibition_without_requirement_facets(self):
        existence = self.ids.split("<requirements>")[0] + self.ids.split("</requirements>")[1]
        self.assertEqual(self.evaluate(existence), [])
        self.assertEqual(len(self.evaluate(existence.replace("IFCDOOR", "IFCSLAB"))), 1)
        prohibited = existence.replace('minOccurs="1" maxOccurs="unbounded"', 'minOccurs="0" maxOccurs="0"')
        issues = self.evaluate(prohibited)
        self.assertEqual({row["globalId"] for row in issues}, {e.GlobalId for e in self.model.by_type("IfcDoor")})
