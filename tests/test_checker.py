"""Exercise the complete checker in disposable job folders."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from checker.main import check


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class CheckerTests(unittest.TestCase):
    def setUp(self):
        job = tempfile.TemporaryDirectory()
        self.addCleanup(job.cleanup)
        self.job = Path(job.name)
        self.ifc = self.job / "model.ifc"
        self.ids = self.job / "requirements.ids"
        self.request = self.job / "request.json"
        self.load("pass")

    def load(self, sample):
        for path in (self.ifc, self.ids, self.request):
            shutil.copyfile(EXAMPLES / sample / path.name, path)
        self.data = json.loads(self.request.read_bytes())

    def verify(self, status):
        self.request.write_text(json.dumps(self.data), encoding="utf-8")
        result = check(self.job)
        self.assertEqual(result["status"], status, result.get("error"))
        self.assertEqual(json.loads((self.job / "report.json").read_bytes()), result)
        return result

    def test_verified_bytes_and_sql_index(self):
        before = self.ifc.read_bytes()
        report = self.verify("verified")
        self.assertEqual(self.ifc.read_bytes(), before)
        self.assertEqual(report["sha256"], sha256(before).hexdigest())
        self.assertEqual(report["requestSha256"], sha256(self.request.read_bytes()).hexdigest())
        self.assertEqual((len(report["checks"]), report["issueCount"], report["idsStatus"]), (5, 0, "passed"))
        with closing(sqlite3.connect(self.job / "checks.sqlite")) as db:
            metadata = json.loads(db.execute("SELECT metadata FROM run").fetchone()[0])
            self.assertEqual(metadata["revision"], self.data["revision"])
            self.assertEqual(metadata["sha256"], report["sha256"])
            row = db.execute("SELECT expected, unit, actual, actualUnit FROM checks WHERE label='W-204'").fetchone()
            self.assertEqual(row, (200, "mm", 0.2, "m"))

    def test_all_five_reference_cases(self):
        self.load("fail")
        report = self.verify("issues")
        self.assertEqual((report["issueCount"], report["idsStatus"]), (4, "failed"))
        rows = {r["label"]: r for r in report["checks"]}
        self.assertEqual({k: r["result"] for k, r in rows.items()}, {
            "D-102": "Match", "D-103": "Value mismatch", "W-204": "Missing IFC property",
            "P-12": "Wrong assignment", "D-104": "Blank source"})
        self.assertEqual(rows["D-102"]["level"], "type")
        door = rows["D-103"]
        self.assertEqual((door["type"], door["instance"], door["actual"]), ("EI60", "EI30", "EI30"))
        self.assertEqual((rows["P-12"]["valueOk"], rows["P-12"]["assignmentOk"]), (1, 0))
        self.assertEqual({r["globalId"] for r in report["idsIssues"]}, {door["globalId"], rows["D-104"]["globalId"]})

    def test_matching_whitespace_never_passes(self):
        self.ids.unlink()
        self.data["idsSha256"] = None
        self.data["expectations"][3]["expected"] = "\t"
        self.ifc.write_bytes(self.ifc.read_bytes().replace(b"SN-012", b"\t"))
        self.assertEqual(self.verify("issues")["checks"][3]["result"], "Blank source")

    def test_ids_can_block_faithfully_exported_values(self):
        self.ids.write_bytes(self.ids.read_bytes().replace(b"EI60", b"EI90"))
        self.data["idsSha256"] = sha256(self.ids.read_bytes()).hexdigest()
        report = self.verify("issues")
        self.assertEqual((report["issueCount"], report["idsStatus"], len(report["idsIssues"])), (0, "failed", 3))

    def test_ids_must_be_present_intact_and_readable_if_requested(self):
        self.ids.unlink()
        self.verify("incomplete")
        self.ids.write_bytes(b"<unreadable>")
        self.assertIn("hash", self.verify("incomplete")["error"])
        self.data["idsSha256"] = sha256(self.ids.read_bytes()).hexdigest()
        self.assertEqual(self.verify("incomplete")["idsStatus"], "incomplete")
        self.data["idsSha256"] = None
        self.verify("incomplete")  # An untracked IDS must not be silently ignored.
        self.ids.unlink()
        self.assertEqual(self.verify("verified")["idsStatus"], "not requested")

    def test_length_tolerance_is_inclusive_after_unit_conversion(self):
        self.ids.unlink()
        self.data["idsSha256"] = None
        wall = next(e for e in self.data["expectations"] if e["label"] == "W-204")
        for value, status in [(199.9, "verified"), (200.1, "verified"), (200.101, "issues")]:
            with self.subTest(value=value):
                wall["expected"] = value
                self.verify(status)

    def test_invalid_mappings_and_requests_never_pass(self):
        first, second = self.data["expectations"][:2]
        for key, value in (("globalId", ""), ("uniqueId", " "), ("globalId", first["globalId"]),
                           ("uniqueId", first["uniqueId"]), ("ruleId", "unknown")):
            with self.subTest(key=key, value=value):
                self.data["expectations"][1] = {**second, key: value}
                self.verify("incomplete")
        self.data["expectations"][1] = {**second, "globalId": "0" * 22}
        self.assertEqual(self.verify("issues")["issueCount"], 1)
        self.data["expectations"] = []
        self.verify("incomplete")
        self.load("pass")
        self.data["profile"]["rules"][1]["tolerance"] = float("nan")
        self.verify("incomplete")
        self.request.write_bytes(b"{")
        self.assertEqual(check(self.job)["status"], "incomplete")

    def test_changed_or_missing_ifc_cannot_keep_a_prior_success(self):
        self.verify("verified")

        def substitute(*_):
            shutil.copyfile(EXAMPLES / "fail" / "model.ifc", self.ifc)
            return []

        with patch("checker.main.run_ids", side_effect=substitute):
            self.assertIn("changed", self.verify("incomplete")["error"])
        self.ifc.unlink()
        self.verify("incomplete")
