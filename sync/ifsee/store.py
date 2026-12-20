"""Durable local history and a private per-model IFC snapshot for each distinct revision."""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zlib

from rocksdict import Options, Rdict, WriteBatch, WriteOptions
from .capture import encode, header, normalize, public, timestamp
from .fields import props, value_type
from .progress import Job
from .quality import Screen, profile, DEFAULT

APP = Path(__file__).resolve().parent.parent


def native(action, target, *args, job):
    # Drain a single pipe so native diagnostics can never fill a second buffer.
    # The native process still has exclusive access to the writable staging model.
    args = [sys.executable, "-B", "-m", "ifsee.native", action, str(target), *map(str, args)]
    reason = ""
    with subprocess.Popen(args, cwd=APP, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=dict(os.environ, IFSEE_PROGRESS="1"),
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as worker:
        for line in worker.stdout:
            if not job.child_message(line) and line.strip():
                reason = line.decode("utf-8", "replace").strip()[:250]
    if worker.returncode:
        raise RuntimeError("IfcOpenShell · " + (reason or f"codice {worker.returncode}"))


class BlobBatch:
    """Only immutable content. Manifest and version commits remain separate and synchronous."""

    MAX_KEYS = 512
    MAX_BYTES = 4 * 1024 * 1024

    def __init__(self, db):
        self.db = db
        self.batch = WriteBatch(raw_mode=True)
        self.pending = set()

    def add(self, key, payload):
        key = key.encode()
        if key in self.pending or key in self.db:
            return
        compressed = zlib.compress(payload, 2)
        if self.batch.size_in_bytes() + len(compressed) > self.MAX_BYTES:
            self.flush()
        self.batch.put(key, compressed)
        self.pending.add(key)
        if len(self.pending) >= self.MAX_KEYS or self.batch.size_in_bytes() >= self.MAX_BYTES:
            self.flush()

    def flush(self):
        if self.pending:
            self.db.write(self.batch)
            self.batch = WriteBatch(raw_mode=True)
            self.pending.clear()


def structure(item):
    """Match the native adapter's patch restrictions without opening a writable model."""
    return (item["ifcClass"], item["level"], item.get("color"),
            {(group, key): value_type(v) for group, values in props(item)
             for key, v in values.items()})


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Repository:
    """One local writer. Version visibility is controlled by a single RocksDB WriteBatch."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.models = self.root / "models"
        self.models.mkdir(parents=True, exist_ok=True)
        self.files = self.root / "files"
        self.files.mkdir(exist_ok=True)
        self.db = Rdict(str(self.root/"catalog.rocks"), Options(raw_mode=True))
        self.sync_write = WriteOptions()
        self.sync_write.sync = True
        self.lock = threading.RLock()
        self.writer = threading.Lock()
        self.publisher = threading.Lock()
        self.active = {}
        self.rules = self.root.parent / "profile.json"
        self.ids = self._read("history", [])
        self.errors = self._read("errors", [])
        # This directory is private to the catalog owner, and never contains committed data.
        self.stage = self.root/"staging"
        if self.stage.is_dir():
            shutil.rmtree(self.stage)
        self.stage.mkdir()

    def _read(self, key, default=None):
        data = self.db.get(key.encode())
        return json.loads(zlib.decompress(data)) if data is not None else default

    def _write(self, **entries):
        batch = WriteBatch(raw_mode=True)
        for name, entry in entries.items():
            batch.put(name.encode(), zlib.compress(encode(entry), 2))
        self.db.write(batch, self.sync_write)

    def _content(self, prefix, digest):
        raw = self.db.get((prefix + digest).encode())
        if raw is None:
            raise ValueError("Contenuto mancante nel catalogo")
        data = zlib.decompress(raw)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Contenuto danneggiato nel catalogo")
        return data

    def summary(self):
        with self.lock:
            return {"exports":[self.get(uid) for uid in self.ids],
                    "active":[job.snapshot() for job in self.active.values()], "errors":self.errors.copy()}

    def failure(self, name, message):
        with self.lock:
            errors = [dict(name=name, message=message, createdAt=timestamp()), *self.errors][:15]
            self._write(errors=errors)
            self.errors = errors

    def get(self, uid):
        result = self._read("export/"+uid)
        if result is None:
            raise KeyError(uid)
        return result

    def quality(self, uid):
        self.get(uid)
        return self._read("quality/"+uid)

    def _rows(self, refs):
        for key, ref in refs.items():
            item = self._read("item/"+ref)
            if item is None or item["key"] != key:
                raise ValueError("Indice danneggiato")
            yield item

    def preview(self, uid):
        self.get(uid)
        refs = self._read("manifest/"+uid)
        for item in self._rows(refs):
            yield public(item, self._read("geometry/"+item["shape"]))

    def _patch_plan(self, refs, old, job):
        # Only compare changed metadata. Avoid a potentially large copy when a
        # property type, set, class, level or colour already requires a rebuild.
        changed = [k for k, ref in refs.items() if old[k] != ref]
        job.report("preflight", "Controllo modifiche", total=len(changed))
        mesh_changes = set()
        for i, key in enumerate(changed):
            item = json.loads(self._content("item/", refs[key]))
            job.before(i, item)
            previous = self._read("item/"+old[key])
            if (previous is None or previous.get("key") != key or item["key"] != key
                    or structure(previous) != structure(item)):
                job.report("preflight", "Ricostruzione necessaria", i+1, len(changed))
                return None
            if item["shape"] != previous["shape"]:
                mesh_changes.add(key)
        job.finish_pass(len(changed))
        return mesh_changes

    def _stage_rows(self, out, refs, old, patch, mesh_changes, job):
        job.report("staging", "Preparazione dati IFC", total=len(refs))
        count = 0
        with (out/"patch.ndjson").open("wb") as changes, (out/"verify.ndjson").open("wb") as check:
            for i, (key, ref) in enumerate(refs.items()):
                # The catalog already holds canonical JSON. Reuse those bytes rather
                # than materialising and formatting millions of floats a second time.
                encoded = self._content("item/", ref)
                row = json.loads(encoded)
                if row["key"] != key:
                    raise ValueError("Indice danneggiato")
                job.before(i, row)
                check.write(encoded + b"\n")
                if patch and ref == old[key]:
                    continue
                changes.write(b'{"item":' + encoded)
                if not patch or key in mesh_changes:
                    changes.write(b',"mesh":')
                    changes.write(self._content("geometry/", row["shape"]))
                changes.write(b'}\n')
                count += 1
        job.finish_pass(len(refs))
        return count

    def _sync_model(self, meta, refs, old, prev, uid, levels, job):
        mode = "full"
        mesh_changes = None
        if prev and prev["name"] == meta["name"]:
            if refs == old:
                return prev["snapshot"], "reused"
            if old.keys() == refs.keys():
                mesh_changes = self._patch_plan(refs, old, job)
                mode = "incremental" if mesh_changes is not None else "rebuilt"
        out = self.stage/uid
        # The released native engine has unstable removal and inline-value IDs across
        # reopens. A membership change always rebuilds from the deduplicated catalog.
        while True:
            patch = mode == "incremental"
            out.mkdir()
            try:
                if patch:
                    job.report("copy", "Copia della versione precedente")
                    former = self.models/prev["snapshot"]
                    shutil.copytree(former/"model.rdb", out/"model.rdb")
                    shutil.copyfile(former/"index.json", out/"index.json")
                count = self._stage_rows(out, refs, old, patch, mesh_changes, job)
                (out/"request.json").write_bytes(encode(dict(
                    modelId=meta["modelId"], name=meta["name"], levels=sorted(levels),
                    incremental=patch, total=len(refs), patchCount=count)))
                job.report("worker", "Avvio di IfcOpenShell")
                try:
                    native("build", out, job=job)
                except RuntimeError as ex:
                    if not patch:
                        raise
                    logging.warning("Ricostruzione della copia di lavoro: %s", ex)
                    job.report("retry", "Ricostruzione di sicurezza")
                    mode = "rebuilt"
                    continue
                for name in ("patch.ndjson", "request.json", "verify.ndjson"):
                    (out/name).unlink()
                final = self.models/uid
                if final.exists():
                    # Retry after a crash between rename and the catalog commit.
                    if self._read("export/"+uid):
                        raise RuntimeError("Versione già pubblicata")
                    shutil.rmtree(final)
                out.rename(final)
                return uid, mode
            finally:
                if out.exists():
                    shutil.rmtree(out)

    def ingest(self, meta, elements, uid=None):
        uid = uid or uuid.uuid4().hex
        if not isinstance(uid,str) or len(uid)!=32 or uuid.UUID(hex=uid).hex!=uid:
            raise ValueError("ID di acquisizione non valido")
        with self.writer:
            if self._read("export/"+uid):
                return self.get(uid)
            links = header(meta)
            job = Job(meta["name"], meta["captureSeconds"])
            job.report("count", "Conteggio elementi")
            with self.lock:
                self.active["ingest"] = job
            try:
                checks = Screen(profile(self.rules if self.rules.is_file() else DEFAULT))
                model_id = meta["modelId"]
                latest = self._read("last/"+model_id)
                prev = self.get(latest) if latest else None
                before = self._read("manifest/"+latest) if latest else {}
                refs = {}
                levels = set()
                identities = set()
                total = len(elements) if hasattr(elements, "__len__") else None
                job.report("catalog", "Geometrie e proprietà in RocksDB", total=total)
                blobs = BlobBatch(self.db)
                for i, raw in enumerate(elements):
                    job.before(i, raw)
                    item, shape = normalize(raw, model_id, links, encoded=True)
                    key = item["key"]
                    occurrence = (item["source"], item["uid"])
                    if key in refs or occurrence in identities:
                        raise ValueError("Chiave Revit duplicata: "+key)
                    identities.add(occurrence)
                    levels.add(item["level"])
                    checks.inspect(item)
                    data = encode(item)
                    refs[key] = hashlib.sha256(data).hexdigest()
                    blobs.add("geometry/"+item["shape"], shape)
                    blobs.add("item/"+refs[key], data)
                    del raw, shape
                blobs.flush()
                job.finish_pass(len(refs))
                if not refs:
                    raise ValueError("Nessuna geometria da esportare")
                added = len(refs.keys()-before.keys())
                removed = len(before.keys()-refs.keys())
                unchanged = sum(before.get(k)==v for k,v in refs.items())
                snapshot, mode = self._sync_model(meta, refs, before, prev, uid, levels, job)
                job.report("commit", "Salvataggio della versione")
                version = prev["version"]+1 if prev else 1
                warnings = list(meta["warnings"])
                missing = sum(not l["loaded"] for l in meta["links"])
                if missing:
                    warnings.append(f"{missing} collegamenti assenti. Tutti i controlli riguardano solo gli elementi acquisiti.")
                if not checks.summary()["total"]:
                    warnings.append("Nessuna regola applicabile agli elementi acquisiti.")
                summary = {k:meta[k] for k in ("modelId","name","workshared","revision","startedAt",
                                                "links","captureSeconds","identityKind","revitVersion",
                                                "modified","detached") if k in meta}
                summary.update(unsaved=bool(meta.get("modified")), id=uid, version=version, count=len(refs), snapshot=snapshot, mode=mode,
                               createdAt=timestamp(), warnings=warnings, added=added, removed=removed,
                               unchanged=unchanged, modified=len(refs)-added-unchanged, demo=bool(meta.get("demo")),
                               quality=checks.summary(), ifcSeconds=None, ifcBytes=None)
                self._write(**{"manifest/"+uid:refs, "quality/"+uid:checks.report()})
                with self.lock:
                    ids = [uid, *self.ids]
                    elapsed = time.monotonic()-job.start
                    summary.update(stages=job.timings(), dbSeconds=round(elapsed,3), seconds=round(elapsed+meta["captureSeconds"],3))
                    self._write(**{"export/"+uid:summary, "last/"+model_id:uid, "history":ids})
                    self.ids = ids
                return summary
            finally:
                with self.lock:
                    self.active.pop("ingest", None)

    def publish(self, uid):
        with self.publisher:
            record = self.get(uid)
            file = self.files/(uid+".ifc")
            if file.is_file() and record.get("sha256")==sha(file):
                return file
            job = Job(record["name"])
            job.report("publish", "Pubblicazione IFC")
            with self.lock:
                self.active["publish"] = job
            tmp = self.stage/(uid+"-publishing.ifc")
            try:
                native("publish", self.models/record["snapshot"], tmp, job=job)
                job.report("publish_commit", "Salvataggio file IFC")
                record.update(sha256=sha(tmp), ifcBytes=tmp.stat().st_size,
                              ifcSeconds=round(time.monotonic()-job.start,3))
                os.replace(tmp,file)
                self._write(**{"export/"+uid:record})
                return file
            finally:
                tmp.unlink(missing_ok=True)
                with self.lock:
                    self.active.pop("publish",None)

    def close(self):
        self.db.close()
