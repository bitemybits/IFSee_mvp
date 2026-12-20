"""Revit's full inventory can reference geometry from one committed capture."""
from pathlib import Path
import tempfile
import time
import unittest
from uuid import uuid4

from ifsee.capture import encode, timestamp
from ifsee.server import ingest_next
from ifsee.store import Repository


def wall(key, x=0, width=2, *, reuse=False):
    row = dict(key=key, uid=key, source="", level="P0", name="Wall", type="T",
               ifcClass="IfcWall", properties={"Reference": key, "LoadBearing": False})
    if reuse:
        row["reuse"] = True
    else:
        row.update(vertices=[x,0,0, x+width,0,0, x,1,0], indices=[0,1,2])
    return row


class CaptureDeltaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.inbox = Path(tmp.name)/"inbox"
        self.repo = Repository(Path(tmp.name)/"data", background=True)
        self.addCleanup(self.repo.close)
        self.model = "a"*64
        self.receipt = self.repo.root/"capture-base"/(self.model+".txt")

    def submit(self, rows, *, reject=False, uid=None, **changes):
        uid = uid or uuid4().hex
        folder = self.inbox/(uid+".ready")
        folder.mkdir(parents=True)
        body = b"".join(encode(row)+b"\n" for row in rows)
        meta = dict(format=1, modelId=self.model, name="Model", revision="A", startedAt=timestamp(),
                    workshared=False, links=[], warnings=[], captureSeconds=0.1, captureId=uid,
                    captureCount=len(rows), captureBytes=len(body),
                    captureReused=sum(row.get("reuse") is True for row in rows))
        meta.update(changes)
        (folder/"meta.json").write_bytes(encode(meta))
        (folder/"elements.ndjson").write_bytes(body)
        if reject:
            before = self.repo.ids.copy()
            with self.assertLogs(level="ERROR"):
                self.assertTrue(ingest_next(self.repo, self.inbox))
            self.assertTrue(folder.with_suffix(".failed").is_dir())
            self.assertEqual(self.repo.ids, before)
        else:
            head = self.repo.ids[0] if uid in self.repo.ids else uid
            self.assertTrue(ingest_next(self.repo, self.inbox))
            self.assertEqual(self.repo.ids[0], head, self.repo.errors)
            self.assertEqual(self.receipt.read_text().strip(), head)
        return uid

    def ready(self, uid):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            record = self.repo.get(uid)
            if record["ifcStatus"] in ("ready", "failed"):
                self.assertEqual(record["ifcStatus"], "ready", record.get("ifcError"))
                return record
            time.sleep(.025)
        self.fail("IFC conversion timed out")

    def test_exact_base_new_metadata_and_complete_inventory(self):
        first = self.submit([wall("A", 10), wall("B")])
        newer = self.submit([wall("A", 20, 6), wall("B")])
        self.submit([wall("A", 10), wall("B")], uid=first)
        self.assertEqual(self.repo.ids, [newer, first])
        ref = wall("A", reuse=True)
        ref["properties"]["Reference"] = "updated"
        delta = self.submit([ref, wall("C")], format=2, captureBase=first)
        rows = {row["key"]:row for row in self.repo.preview(delta)}
        self.assertEqual(set(rows), {"A", "C"})
        self.assertEqual(rows["A"]["vertices"], wall("A", 10)["vertices"])
        self.assertEqual(rows["A"]["properties"]["Reference"], "updated")
        self.assertEqual(self.repo.get(delta)["removed"], 1)
        # Identical compact lines against another base must not hit the old row cache.
        other = self.submit([ref, wall("C")], format=2, captureBase=newer)
        self.assertEqual(next(self.repo.preview(other))["vertices"], wall("A", 20, 6)["vertices"])
        ref["properties"]["Reference"] = "changed again"
        last = self.submit([ref, wall("C", reuse=True)], format=2, captureBase=other)
        record = self.ready(last)
        self.assertEqual((record["captureReused"], record["dataChanged"], record["geometryWritten"]), (2,1,0))
        self.assertEqual(next(self.repo.preview(last))["properties"]["Reference"], "changed again")

    def test_reject_invalid_references_and_truncated_captures_without_advancing_base(self):
        first = self.submit([wall("A"), wall("B")])
        ref = wall("A", reuse=True)
        delta = dict(format=2, captureBase=first)
        for row, fields in [
                (ref, dict(format=2)), (ref, dict(delta, captureBase=uuid4().hex)),
                (ref, dict(delta, modelId="b"*64)), (ref, dict(delta, captureReused=0)),
                (ref, dict(delta, captureReused=2)), (dict(ref, ifcClass="IfcDoor"), delta),
                (dict(ref, origin=[5,0,0]), delta), (dict(ref, shape="f"*64), delta),
                (dict(ref, key="X"), delta), (dict(ref, uid="X"), delta),
                (dict(ref, source="link"), dict(delta, links=[dict(key="link", name="L", loaded=True)])),
                (dict(wall("A"), reuse=True), delta), (ref, dict(format=1)),
                (wall("A"), dict(captureId=uuid4().hex)), (wall("A"), dict(captureCount=2)),
                (wall("A"), dict(captureBytes=1)), (wall("A"), dict(uid=first, modelId="b"*64))]:
            with self.subTest(row=row, fields=fields):
                self.submit([row], reject=True, **fields)
                self.assertEqual(self.receipt.read_text().strip(), first)

    def test_missing_link_mesh_rejects_delta_even_if_host_has_same_uid(self):
        links = [dict(key="L", name="Link", loaded=True)]
        linked = dict(wall("A", 5, 3), key="L/A", source="L")
        first = self.submit([wall("A"), linked], links=links)
        self.ready(first)
        linked_ref = dict(wall("A", reuse=True), key="L/A", source="L")
        fields = dict(format=2, links=links, captureBase=first)
        self.submit([linked_ref], reject=True, **dict(fields, links=[dict(links[0], loaded=False)]))
        ref = self.repo._read("manifest/"+first)["L/A"]
        shape = self.repo._read("item/"+ref)["shape"]
        del self.repo.db[("geometry/"+shape).encode()]
        self.submit([linked_ref], reject=True, **fields)
        self.assertEqual(self.receipt.read_text().strip(), first)

    def test_corrupt_index_is_not_reused_and_bad_metadata_cannot_reach_preview(self):
        rows = [wall("A")]
        first = self.ready(self.submit(rows))
        (self.repo.models/first["snapshot"]/"index.json").write_bytes(b"")
        second = self.ready(self.submit(rows))
        self.assertNotEqual(first["snapshot"], second["snapshot"])
        key = "item/" + self.repo._read("manifest/"+second["id"])["A"]
        self.repo._write(**{key:dict(self.repo._read(key), name="wrong")})
        for preview in (self.repo.preview, self.repo.preview_binary):
            with self.assertRaises(ValueError):
                list(preview(second["id"]))
