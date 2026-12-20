"""Local 0.4.1 progress, storage and incremental-update regression tests."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import zlib

from ifsee.capture import encode, normalize, timestamp
from ifsee.progress import Job
from ifsee.server import CapturedRows
from ifsee.store import BlobBatch, Repository, native


def sample():
    meta = dict(format=1, modelId="progress", name="Edificio", revision="a", startedAt=timestamp(),
                workshared=False, warnings=[], links=[], captureSeconds=3.25)
    rows = [dict(uid=key, key=key, name="Muro nord", type="T", ifcClass="IfcWall", source="", level="P0",
                 properties={"FireRating": "EI30", "Order": 0}, vertices=[0,0,0,2,0,0,0,1,0],
                 indices=[0,1,2]) for key in ("wall1", "wall2", "wall3")]
    return meta, rows


class ProgressTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = Repository(self.root/"data")
        self.addCleanup(self.repo.close)

    def test_activity_and_private_protocol(self):
        job = Job("One", 4)
        job.report("catalog", "Acquisizione")
        self.assertIsNone(job.snapshot()["total"])
        self.assertGreaterEqual(job.snapshot()["elapsed"], 4)
        for bad in [b"noise", b"IFSEE null", b"IFSEE {}", b"IFSEE {",
                    b'IFSEE {"stage":"bad","phase":"bad","done":5,"total":4}']:
            self.assertFalse(job.child_message(bad))
        self.assertEqual("catalog", job.snapshot()["stage"])
        self.assertTrue(job.child_message(b'IFSEE {"stage":"verify","phase":"Verifica","done":2,"total":7}'))
        activity = job.snapshot()
        self.assertEqual((activity["done"], activity["total"], activity["stage"]), (2,7,"verify"))
        self.assertEqual(activity["remaining"], 5)
        self.assertEqual([x["stage"] for x in job.timings()], ["catalog", "verify"])

    def test_capture_totals_use_matching_log_or_count_legacy_rows(self):
        folder = self.root/"inbox"/("a"*32+".ready")
        folder.mkdir(parents=True)
        logs = self.root/"diagnostics"
        logs.mkdir()
        (logs/("capture-other-"+"b"*32+".log")).write_text("SUMMARY captured=123 links=1")
        rows = CapturedRows(folder)
        rows.path.write_bytes(b'\xef\xbb\xbf{"v":1}\r\n   \r\n{"v":2}')
        self.assertEqual(len(rows), 2)
        self.assertEqual(list(rows), [{"v":1},{"v":2}])
        (logs/("capture-20261220-"+folder.stem+".log")).write_text("t SUMMARY captured=2 links=0")
        with patch.object(CapturedRows, "__iter__", side_effect=AssertionError("extra read")):
            rows.path.unlink()
            self.assertEqual(len(rows), 2)

    def test_batch_deduplication_and_byte_limits(self):
        batch = BlobBatch(self.repo.db)
        batch.MAX_KEYS = 2
        batch.add("a", b"payload")
        batch.add("a", b"duplicate")
        self.assertEqual(len(batch.pending), 1)
        batch.add("b", b"two")
        self.assertFalse(batch.pending)
        self.assertEqual(zlib.decompress(self.repo.db[b"a"]), b"payload")
        batch.MAX_BYTES = 10
        batch.add("c", b"one large blob")
        self.assertFalse(batch.pending)
        self.assertEqual(zlib.decompress(self.repo.db[b"c"]), b"one large blob")

    def test_progress_and_parameter_only_patch(self):
        meta, rows = sample()
        events = []
        receive = Job.child_message

        def record(job, line):
            result = receive(job, line)
            if result:
                state = self.repo.summary()
                self.assertEqual(len(state["active"]),1)
                events.append(state["active"][0])
            return result

        with patch.object(Job, "child_message", record):
            first = self.repo.ingest(meta,rows)
            self.assertTrue(any(x["stage"]=="build" and x["detail"]=="IfcWall · Muro nord" for x in events))
            self.assertTrue(any(x["stage"]=="verify" and x["done"]==3 for x in events))
            self.assertFalse(self.repo.summary()["active"])
            events.clear()
            rows[0]["properties"]["FireRating"]="EI60"
            with patch.object(self.repo, "_content", wraps=self.repo._content) as content:
                second = self.repo.ingest(meta,rows)
            self.assertFalse(any(c.args[0]=="geometry/" for c in content.call_args_list))
            self.assertEqual(second["mode"], "incremental")
            counts = {s["stage"]:(s["done"],s["total"]) for s in second["stages"]}
            self.assertEqual(counts["patch"], (1,1))
            self.assertEqual(counts["verify"], (3,3))
            self.assertAlmostEqual(second["seconds"]-second["dbSeconds"],meta["captureSeconds"],places=2)
            self.assertTrue(self.repo.publish(second["id"]).is_file())
            self.assertTrue(any(x["stage"]=="publish_verify" and x["done"]==3 for x in events))
            self.assertFalse(self.repo.summary()["active"])
            self.assertEqual(next(self.repo.preview(first["id"]))["properties"]["FireRating"], "EI30")
            self.assertEqual(next(self.repo.preview(second["id"]))["properties"]["FireRating"], "EI60")

    def test_preflight_prevents_copy_and_fallback_still_works(self):
        meta, rows = sample()
        first = self.repo.ingest(meta, rows)
        rows[1]["properties"]["Order"] = "changed type"
        with patch.object(shutil, "copytree", side_effect=AssertionError("incompatible patch copied")):
            rebuilt = self.repo.ingest(meta, rows)
        self.assertEqual(rebuilt["mode"],"rebuilt")
        self.assertNotIn("patch", [s["stage"] for s in rebuilt["stages"]])
        rows[1]["name"] = "Moved"
        def fail_patch(action, target, **kwargs):
            if json.loads((target/"request.json").read_bytes())["incremental"]:
                raise RuntimeError("simulated patch failure")
            return native(action, target, **kwargs)
        with patch("ifsee.store.native", side_effect=fail_patch):
            fallback = self.repo.ingest(meta, rows)
        self.assertEqual(fallback["mode"], "rebuilt")
        self.assertIn("retry", [s["stage"] for s in fallback["stages"]])
        self.assertTrue(self.repo.publish(first["id"]).is_file())

    def test_experimental_worker_failure_retries_fresh_cpu_copy_once(self):
        meta, rows = sample()
        attempts = []
        def fail_once(action, target, **kwargs):
            attempts.append(kwargs["cpu_only"])
            if len(attempts) == 1:
                (target/"model.rdb").mkdir()
                (target/"partial").write_bytes(b"discard")
                raise RuntimeError("simulated worker exit")
            self.assertFalse((target/"partial").exists())
            return native(action, target, **kwargs)
        with patch.dict(os.environ, IFSEE_IFC_BACKEND="cuda"), patch(
                "ifsee.store.native", side_effect=fail_once):
            result = self.repo.ingest(meta, rows)
        self.assertEqual(attempts, [False, True])
        self.assertIn("retry", [s["stage"] for s in result["stages"]])
        self.assertTrue(self.repo.publish(result["id"]).is_file())

    def test_catalog_corruption_and_truncated_verification_fail_closed(self):
        meta, rows = sample()
        item, shape = normalize(rows[0],meta["modelId"],set())
        self.assertEqual(normalize(rows[0],meta["modelId"],set(),encoded=True), (item, encode(shape)))
        key = ("geometry/"+item["shape"]).encode()
        self.repo.db[key] = zlib.compress(b'{}')
        with self.assertRaisesRegex(ValueError, "danneggiato"):
            self.repo.ingest(meta, rows)
        self.assertFalse(self.repo.ids)
        self.repo.db[key] = zlib.compress(encode(shape))
        def truncate(action,target,**kwargs):
            (target/"verify.ndjson").write_bytes(b'')
            return native(action, target, **kwargs)
        with patch("ifsee.store.native", side_effect=truncate):
            with self.assertRaisesRegex(RuntimeError, "incompleta"):
                self.repo.ingest(meta, rows)
        self.assertFalse(self.repo.summary()["active"])
        self.assertFalse(self.repo.ids)
        self.assertFalse(list(self.repo.stage.iterdir()))
        self.assertEqual(self.repo.ingest(meta,rows)["count"], 3)


if __name__ == "__main__":
    unittest.main()
