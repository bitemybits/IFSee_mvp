"""Per-capture backend selection, durable requests and verified worker counts."""
from contextlib import closing
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from ifsee.capture import encode, header, timestamp
from ifsee.progress import Job
from ifsee.store import Repository, native


def sample():
    meta = dict(format=1, modelId="test", name="Test", revision="A", startedAt=timestamp(),
                workshared=False, warnings=[], links=[], captureSeconds=1)
    row = dict(uid="A", key="A", source="", name="Wall", type="T", level="L0", ifcClass="IfcWall",
               properties={"FireRating":"EI30"}, vertices=[0,0,0,2,0,0,0,1,0], indices=[0,1,2])
    return meta, [row]


class CudaJobs(unittest.TestCase):
    def test_capture_backend_is_explicit(self):
        meta, _ = sample()
        for version in (1, 2):
            header(dict(meta, format=version))
            header(dict(meta, format=version, ifcBackend="cuda"))
        for value in (None, True, "cuda ", "cpp", "cpu", []):
            with self.assertRaisesRegex(ValueError, "Backend IFC"):
                header(dict(meta, ifcBackend=value))

    @patch.dict(os.environ, IFSEE_IFC_BACKEND="cpp", IFSEE_IFC_REPORT="0")
    @patch("ifsee.store.subprocess.Popen")
    def test_child_only_override_and_validated_report(self, popen):
        child = popen.return_value.__enter__.return_value
        child.returncode = 0
        for backend, retry, mode in [(None, False, "cpp"), ("cuda", False, "cuda"), ("cuda", True, "cpu")]:
            stats = dict(requested=mode, cpu=0, cpp=0, cuda=0, fallback=None, verifySeconds=0.5)
            stats[mode] = 1
            line = b"IFSEE_BACKEND " + encode(stats)
            child.stdout = [line]
            self.assertEqual(native("build", ".", job=Job("Test"), backend=backend, cpu_only=retry), stats)
            env = popen.call_args.kwargs["env"]
            self.assertEqual((env["IFSEE_IFC_BACKEND"], env["IFSEE_IFC_REPORT"]), (mode, "1"))
        self.assertEqual(os.environ["IFSEE_IFC_BACKEND"], "cpp")
        self.assertEqual(os.environ["IFSEE_IFC_REPORT"], "0")
        for lines in ([], [line, line], [b"IFSEE_BACKEND {}"]):
            child.stdout = lines
            with self.assertRaises(RuntimeError):
                native("build", ".", job=Job("Test"), cpu_only=True)
        child.stdout = [line]
        with self.assertRaises(RuntimeError):
            native("build", ".", job=Job("Test"), backend="cuda")
        child.returncode = 1
        with self.assertRaises(RuntimeError):
            native("build", ".", job=Job("Test"), cpu_only=True)

    @patch.dict(os.environ, IFSEE_IFC_BACKEND="cpu", IFSEE_CUDA_MIN_BYTES="262144")
    def test_queue_recovery_and_zero_work(self):
        meta, rows = sample()
        cuda = dict(meta, ifcBackend="cuda")
        with tempfile.TemporaryDirectory() as root:
            with closing(Repository(root, background=True)) as repo, patch.object(repo.converter, "enqueue"):
                first = repo.ingest(cuda, rows)
                self.assertEqual(first["ifcBackend"], "cuda")
                self.assertNotIn("ifcBackendStats", first)
                same = repo.ingest(cuda, rows)
                rows[0]["properties"]["FireRating"] = "EI60"
                edited = repo.ingest(cuda, rows)
                rows[0]["vertices"][3] = 4
                regular = repo.ingest(meta, rows)
            with closing(Repository(root, background=True)) as repo:
                deadline = time.monotonic()+45
                while (repo.get(regular["id"])["ifcStatus"] in ("queued", "building")
                       and time.monotonic() < deadline):
                    time.sleep(.025)
                for revision, mode, count in [(first,"cuda",1), (same,"cuda",0), (edited,"cuda",0), (regular,"cpu",1)]:
                    record = repo.get(revision["id"])
                    self.assertEqual(record["ifcStatus"], "ready", record.get("ifcError"))
                    self.assertEqual(record.get("ifcBackend", "cpu"), mode)
                    stats = record["ifcBackendStats"]
                    self.assertEqual((stats["requested"], stats["cpu"], stats["cpp"], stats["cuda"]),
                                     (mode, count, 0, 0))
                self.assertEqual(repo.get(same["id"])["mode"], "reused")
                self.assertEqual(repo.get(edited["id"])["mode"], "incremental")
                self.assertNotIn("ifcBackend", repo.get(regular["id"]))

    @patch.dict(os.environ, IFSEE_IFC_BACKEND="cpu")
    def test_failed_explicit_job_retries_only_on_fresh_cpu_copy(self):
        meta, rows = sample()
        attempts = []

        def simulate(action, target, **kwargs):
            attempts.append((kwargs["backend"], kwargs["cpu_only"]))
            if len(attempts) == 1:
                (target/"partial").touch()
                raise RuntimeError("simulated verification error")
            self.assertFalse((target/"partial").exists())
            return native(action, target, **kwargs)

        with tempfile.TemporaryDirectory() as root, closing(Repository(root)) as repo:
            with patch("ifsee.store.native", side_effect=simulate):
                record = repo.ingest(dict(meta, ifcBackend="cuda"), rows)
            self.assertEqual(attempts, [("cuda", False), ("cuda", True)])
            self.assertEqual(record["ifcBackend"], "cuda")
            stats = repo.get(record["id"])["ifcBackendStats"]
            self.assertEqual((stats["requested"], stats["cpu"], stats["cuda"]), ("cpu", 1, 0))
            self.assertIn("retry", [s["stage"] for s in record["stages"]])
