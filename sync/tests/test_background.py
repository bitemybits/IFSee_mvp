"""Real background IFC worker, persistent queue and loopback API. No Revit required."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import http.client
import json
from pathlib import Path
import struct
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch

import ifcopenshell as ifc
from ifcopenshell import geom

from ifsee.capture import encode, gid, normalize, timestamp
from ifsee.server import CapturedRows, LocalServer
from ifsee.store import Repository, native


def sample():
    meta = dict(format=1, modelId="background", name="Edificio", revision="A", startedAt=timestamp(),
                workshared=False, warnings=[], links=[], captureSeconds=0.75)
    rows = [dict(uid=k, key=k, source="", name="Muro " + k, type="T", level="P0", ifcClass="IfcWall",
                 properties={"LoadBearing":False, "FireRating":"EI30", "Reference":k},
                 vertices=[0,0,0,length,0,0,0,1,0], indices=[0,1,2])
            for k, length in (("A", 2), ("B", 3))]
    return meta, rows


@contextmanager
def hold_build():
    """Pause immediately before conversion so the test can inspect a real pending revision."""
    entered, release = Event(), Event()
    calls = []

    def gated(action, target, *args, **kwargs):
        if action == "build":
            calls.append(target)
            entered.set()
            if not release.wait(45):
                raise RuntimeError("Timed out waiting for test to release IFC conversion")
        return native(action, target, *args, **kwargs)

    with patch("ifsee.store.native", side_effect=gated):
        try:
            yield entered, release, calls
        finally:
            release.set()


@contextmanager
def api(repo):
    with LocalServer(0, repo) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()

        def request(path, method="GET", **headers):
            headers.setdefault("Origin", f"http://127.0.0.1:{server.server_port}")
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=15)
            try:
                conn.request(method, path, headers=headers)
                result = conn.getresponse()
                return result.status, result.read()
            finally:
                conn.close()

        try:
            yield request
        finally:
            server.shutdown()
            thread.join()


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"data"
        self.repo = Repository(self.root, background=True)
        self.addCleanup(self.close_repo)

    def close_repo(self):
        if self.repo is not None:
            self.repo.close()

    def spool(self, rows):
        folder = self.root.parent/"inbox"/("a"*32+".ready")
        folder.mkdir(parents=True, exist_ok=True)
        capture = CapturedRows(folder)
        capture.path.write_bytes(b"\xef\xbb\xbf" + b"".join(encode(row)+b"\r\n" for row in rows))
        return capture

    def wait_for(self, uid, expected="ready"):
        deadline = time.monotonic() + 45
        while True:
            record = self.repo.get(uid)
            if record["ifcStatus"] == expected:
                return record
            if record["ifcStatus"] in ("ready", "failed") or time.monotonic() >= deadline:
                self.fail(f"{uid}: wanted {expected}, got {record['ifcStatus']} {record.get('ifcError')}")
            time.sleep(0.025)

    def test_visible_before_conversion_and_identical_capture_reuses_result(self):
        meta, rows = sample()
        with hold_build() as (entered, release, calls), api(self.repo) as request:
            first = self.repo.ingest(meta, rows)
            self.assertTrue(entered.wait(15))
            uid = first["id"]
            url = "/api/exports/" + uid + "/"
            self.assertEqual(self.repo.get(uid)["ifcStatus"], "building")
            dashboard = json.loads(request("/api/exports")[1])
            self.assertEqual(dashboard["exports"][0]["id"], uid)
            active = next(job for job in dashboard["active"] if job.get("revisionId") == uid)
            self.assertIn(active["overallPercent"], range(100))
            self.assertEqual(len(json.loads(request(url+"preview")[1])["elements"]), 2)
            status, binary = request(url+"preview.bin")
            self.assertEqual(status, 200)
            self.assertTrue(binary.startswith(b"IFP1"))
            self.assertEqual(struct.unpack("<II", binary[-8:]), (0,2))
            self.assertEqual(json.loads(request(url+"quality")[1])["failed"], 0)
            self.assertEqual(request(url+"model.ifc")[0], 409)
            second = self.repo.ingest(dict(meta, revision="B"), rows)
            self.assertNotEqual(uid, second["id"])
            self.assertEqual(second["unchanged"], 2)
            self.assertFalse(list(self.root.rglob("*.ifc")))
            self.assertEqual(request("/api/exports/"+second["id"]+"/model.ifc")[0], 409)
            release.set()
            first = self.wait_for(uid)
            second = self.wait_for(second["id"])
            self.assertEqual(first["snapshot"], second["snapshot"])
            self.assertEqual(second["geometryWritten"], 0)
            self.assertEqual(len(calls), 1)
            third = self.wait_for(self.repo.ingest(meta, rows)["id"])
            self.assertEqual(third["snapshot"], first["snapshot"])
            self.assertEqual(len(calls), 1)

    def test_metadata_move_and_geometry_are_independent_and_history_is_immutable(self):
        meta, rows = sample()

        def sync():
            return self.wait_for(self.repo.ingest(meta, rows)["id"])

        first = sync()
        rows[0]["properties"]["FireRating"] = "EI60"
        props = sync()
        rows[0]["vertices"] = [5,0,0,7,0,0,5,1,0]
        moved = sync()
        rows[0]["vertices"][3] = 9
        reshaped = sync()
        for record, changes in ((props,(1,0,0,0)), (moved,(0,1,0,0)), (reshaped,(0,0,1,1))):
            self.assertEqual(record["mode"], "incremental")
            self.assertEqual(tuple(record[k] for k in
                                   ("dataChanged","placementChanged","geometryChanged","geometryWritten")),
                             changes)
        settings = geom.settings()
        settings.set("use-world-coords", True)
        # Publish the original last. It cannot pass by serving an earlier STEP cache.
        for record, rating, start, end in ((reshaped,"EI60",5,9), (moved,"EI60",5,7),
                                           (props,"EI60",0,2), (first,"EI30",0,2)):
            model = ifc.open(self.repo.publish(record["id"]))
            wall = model.by_guid(gid(meta["modelId"], "product", "A"))
            values = {p.Name:p.NominalValue.wrappedValue for rel in wall.IsDefinedBy
                      for p in rel.RelatingPropertyDefinition.HasProperties}
            self.assertEqual(values["FireRating"], rating)
            shape = geom.create_shape(settings, wall)
            x = shape.geometry.verts[0::3]
            self.assertAlmostEqual(min(x), start)
            self.assertAlmostEqual(max(x), end)

    def test_spool_reuses_exact_lines_and_patches_only_changed_properties(self):
        meta, rows = sample()
        first = self.wait_for(self.repo.ingest(meta, self.spool(rows))["id"])
        self.assertEqual(first["cachedRows"], 0)
        # The cache must survive a service restart and a different capture order.
        self.repo.close()
        self.repo = Repository(self.root, background=True)
        rows[0]["properties"]["FireRating"] = "EI60"
        with patch("ifsee.store.normalize", wraps=normalize) as convert:
            second = self.repo.ingest(meta, self.spool(reversed(rows)))
            convert.assert_called_once()
            self.assertEqual(convert.call_args.args[0]["key"], "A")
        second = self.wait_for(second["id"])
        self.assertEqual(second["cachedRows"], 1)
        self.assertEqual(second["mode"], "incremental")
        self.assertEqual(second["dataChanged"], 1)
        self.assertEqual(second["geometryChanged"], 0)
        self.assertEqual(second["geometryWritten"], 0)
        self.assertEqual({e["key"]:e["properties"]["FireRating"]
                          for e in self.repo.preview(second["id"])}, {"A":"EI60", "B":"EI30"})
        with patch("ifsee.store.normalize", side_effect=AssertionError("reparsed exact row")):
            third = self.repo.ingest(meta, self.spool(rows))
        third = self.wait_for(third["id"])
        self.assertEqual(third["cachedRows"], 2)
        self.assertEqual(third["snapshot"], second["snapshot"])

    def test_cached_spool_row_still_requires_loaded_link(self):
        meta, rows = sample()
        meta["links"] = [dict(key="link1", name="Annex", loaded=True)]
        rows[1].update(key="link1/B", source="link1")
        spool = self.spool(rows)
        first = self.wait_for(self.repo.ingest(meta, spool)["id"])
        meta["links"][0]["loaded"] = False
        with patch("ifsee.store.normalize", side_effect=AssertionError("reparsed exact row")):
            with self.assertRaisesRegex(ValueError, "collegamento"):
                self.repo.ingest(meta, spool)
        self.assertEqual([e["id"] for e in self.repo.summary()["exports"]], [first["id"]])
        self.assertEqual(len(list(self.repo.preview(first["id"]))), 2)

    def test_failure_preserves_preview_and_retry_is_guarded(self):
        meta, rows = sample()
        prior = self.wait_for(self.repo.ingest(meta, rows[:1])["id"])
        with patch("ifsee.store.native", side_effect=RuntimeError("test conversion error")):
            uid = self.repo.ingest(meta, rows)["id"]
            failed = self.wait_for(uid, "failed")
        self.assertTrue(failed["ifcError"])
        self.assertTrue((self.root/"ifc-pending").is_file())
        self.assertEqual(len(list(self.repo.preview(uid))), 2)
        self.assertTrue(self.repo.publish(prior["id"]).is_file())
        url = "/api/exports/" + uid + "/"
        headers = {"X-IFSee-Retry":"1"}
        with hold_build() as (entered, release, calls), api(self.repo) as request:
            self.assertEqual(request(url+"model.ifc")[0], 409)
            self.assertEqual(request(url+"retry","POST")[0], 403)
            self.assertEqual(request(url+"retry","POST",Origin="https://other.invalid",**headers)[0], 403)
            self.assertEqual(self.repo.get(uid)["ifcStatus"], "failed")
            self.assertEqual(request(url+"retry","POST",**headers)[0], 202)
            self.assertTrue(entered.wait(15))
            self.assertEqual(request(url+"retry","POST",**headers)[0], 409)
            release.set()
            self.wait_for(uid)
            self.assertEqual(request(url+"retry","POST",**headers)[0], 409)
            status, data = request(url+"model.ifc")
            self.assertEqual(status, 200)
            self.assertTrue(data.startswith(b"ISO-10303-21;"))
            self.assertEqual(len(calls), 1)
        self.assertEqual(len(self.repo.summary()["exports"]), 2)
        self.assertFalse((self.root/"ifc-pending").exists())

    def test_shutdown_finishes_active_build_and_restart_processes_durable_queue(self):
        meta, rows = sample()
        with ThreadPoolExecutor(max_workers=1) as pool, hold_build() as (entered, release, calls):
            first = self.repo.ingest(meta, rows)
            self.assertTrue(entered.wait(15))
            rows[0]["properties"]["FireRating"] = "EI60"
            second = self.repo.ingest(meta, rows)
            self.assertEqual(self.repo.get(second["id"])["ifcStatus"], "queued")
            repo, self.repo = self.repo, None
            closing = pool.submit(repo.close)
            self.assertTrue(repo._stop.wait(15))
            release.set()
            closing.result(timeout=45)
            self.assertEqual(len(calls), 1)
            self.assertTrue((self.root/"ifc-pending").is_file())
        self.repo = Repository(self.root, background=True)
        self.assertEqual(self.repo.get(first["id"])["ifcStatus"], "ready")
        recovered = self.wait_for(second["id"])
        self.assertEqual(recovered["geometryWritten"], 0)
        self.assertEqual(recovered["dataChanged"], 1)
        self.assertEqual(len(self.repo.summary()["exports"]), 2)


if __name__ == "__main__":
    unittest.main()
