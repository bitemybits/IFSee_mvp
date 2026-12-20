"""Durable IFC conversion. The catalog record is the queue and survives restarts."""
from collections import deque
import logging
from threading import Condition, Thread
from time import monotonic

from .progress import Job

# Estimates describe completed work, never elapsed wall time or a promised ETA.
# Recalculate from real element counts on each update. A failed patch starts
# a new full-build attempt with its own estimate.
WEIGHTS = {
    "prepare":(0,0), "preflight":(0,3), "copy":(3,3),
    "staging":(4,14), "worker":(14,14), "build_open":(14,14),
    "build":(15,72), "patch":(15,72), "index":(72,75),
    "reopen":(75,75), "verify":(76,99), "finalize":(99,99), "retry":(0,0)
}


class ConversionJob(Job):
    def __init__(self, record):
        super().__init__(record["name"] + f' · V{record["version"]:02d}')
        self.uid = record["id"]
        self.report("prepare", "Preparazione conversione IFC")

    def snapshot(self):
        s = super().snapshot()
        lo, hi = WEIGHTS.get(s["stage"], (0,0))
        fraction = s["done"]/s["total"] if s["total"] else 0
        s.update(revisionId=self.uid, overallPercent=min(99, int(lo+(hi-lo)*fraction)))
        return s


def ready(record):
    return record.get("ifcStatus", "ready") == "ready" and bool(record.get("snapshot"))


class Converter:
    """A single FIFO worker, separate from the serial capture intake."""

    def __init__(self, repo):
        self.repo = repo
        self.condition = Condition(repo.lock)
        self.queue = deque()
        self.outstanding = set()
        self.marker = repo.root/"ifc-pending"
        with self.condition:
            for uid in reversed(repo.ids):
                r = repo.get(uid)
                if ready(r):
                    continue
                self.outstanding.add(uid)
                if r["ifcStatus"] in ("queued", "building"):
                    if r["ifcStatus"] == "building":
                        r["ifcStatus"] = "queued"
                        repo._write(**{"export/"+uid:r})
                    self.queue.append(uid)
            if self.outstanding:
                self.marker.touch()
            else:
                self.marker.unlink(missing_ok=True)
        self.thread = Thread(target=self._run, name="IFSee-IFC")
        self.thread.start()

    def enqueue(self, uid):
        # Called under the repository lock after persisting the queued state.
        self.outstanding.add(uid)
        self.queue.append(uid)
        self.condition.notify()

    def retry(self, uid):
        with self.condition:
            record = self.repo.get(uid)
            if record.get("ifcStatus") != "failed" or self.repo._stop.is_set():
                return False
            record.update(ifcStatus="queued", ifcError=None, ifcBuildSeconds=None, ifcStages=[])
            self.marker.touch()
            self.repo._write(**{"export/"+uid:record})
            self.enqueue(uid)
            return True

    def close(self):
        with self.condition:
            self.repo._stop.set()
            self.condition.notify_all()
        self.thread.join()

    def _run(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.queue or self.repo._stop.is_set())
                if self.repo._stop.is_set():
                    return
                uid = self.queue[0]
            try:
                self._convert(uid)
            except Exception:
                # A catalog write failure must not silently discard this job or
                # allow a later revision to pass it. A restart replays it too.
                logging.exception("Impossibile aggiornare lo stato IFC di %s", uid)
                self.repo._stop.wait(5)
                continue
            with self.condition:
                self.queue.popleft()

    def _convert(self, uid):
        repo = self.repo
        with self.condition:
            record = repo.get(uid)
            if record["ifcStatus"] not in ("queued", "building"):
                return
            job = ConversionJob(record)
            record.update(ifcStatus="building", ifcError=None)
            repo._write(**{"export/"+uid:record})
            repo.active["conversion"] = job
        try:
            try:
                snapshot, mode, written, parent = repo.convert(record, job)
                job.report("finalize", "Conferma modello IFC")
                record.update(snapshot=snapshot, mode=mode, geometryWritten=written,
                              ifcBaseId=parent, ifcStatus="ready")
            except Exception as exc:
                logging.exception("Conversione IFC fallita per %s", uid)
                record.update(ifcStatus="failed", ifcError=str(exc)[:360] or type(exc).__name__)
            record.update(ifcBuildSeconds=round(monotonic()-job.start,3), ifcStages=job.timings())
            with self.condition:
                repo._write(**{"export/"+uid:record})
                if ready(record):
                    self.outstanding.discard(uid)
                    if not self.outstanding:
                        try:
                            self.marker.unlink(missing_ok=True)
                        except OSError:
                            logging.warning("Indicatore di coda da aggiornare al riavvio")
        finally:
            with self.condition:
                repo.active.pop("conversion", None)
