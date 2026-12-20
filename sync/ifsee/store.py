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
from .capture import digest, encode, header, normalize, public, timestamp
from .quality import Screen, profile, DEFAULT

APP = Path(__file__).resolve().parent.parent


def native(action, target, *args):
    # Confine the native adapter to a separate process. The read-only server never
    # opens a writable native IFC DB, even when an external conversion fails.
    result = subprocess.run(
        [sys.executable, "-m", "ifsee.native", action, str(target), *map(str,args)],
        cwd=APP, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip().splitlines()
        reason = (detail[-1][:250] if detail else f"codice {result.returncode}")
        raise RuntimeError("IfcOpenShell · " + reason)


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

    def _blob(self, key, data):
        k = key.encode()
        if k not in self.db:
            self.db[k] = zlib.compress(encode(data), 2)

    def summary(self):
        with self.lock:
            return {"exports":[self.get(uid) for uid in self.ids],
                    "active":[dict(name=n, phase=p, elapsed=round(time.monotonic()-t,3))
                              for n,p,t in self.active.values()], "errors":self.errors.copy()}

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

    def _sync_model(self, meta, refs, old, prev, uid, levels):
        mode = "full"
        if prev and prev["name"] == meta["name"]:
            if refs == old:
                return prev["snapshot"], "reused"
            if old.keys() == refs.keys():
                mode = "incremental"
        out = self.stage/uid
        # The released native engine has unstable removal and inline-value IDs across
        # reopens. A membership change always rebuilds from the deduplicated catalog.
        while True:
            patch = mode == "incremental"
            out.mkdir()
            try:
                if patch:
                    former = self.models/prev["snapshot"]
                    shutil.copytree(former/"model.rdb", out/"model.rdb")
                    shutil.copyfile(former/"index.json", out/"index.json")
                (out/"request.json").write_bytes(encode(dict(modelId=meta["modelId"], name=meta["name"],
                                                        levels=sorted(levels),incremental=patch)))
                with (out/"patch.ndjson").open("wb") as changes, (out/"verify.ndjson").open("wb") as check:
                    for row in self._rows(refs):
                        check.write(encode(row)+b"\n")
                        key = row["key"]
                        if not patch or refs[key] != old.get(key):
                            changes.write(encode(dict(item=row, mesh=self._read("geometry/"+row["shape"])))+b"\n")
                try:
                    native("build", out)
                except RuntimeError as ex:
                    if not patch:
                        raise
                    logging.warning("Ricostruzione della copia di lavoro: %s", ex)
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
            start = time.monotonic()
            links = header(meta)
            with self.lock:
                self.active["ingest"] = (meta["name"], "Revit → RocksDB", start - meta["captureSeconds"])
            try:
                checks = Screen(profile(self.rules if self.rules.is_file() else DEFAULT))
                model_id = meta["modelId"]
                latest = self._read("last/"+model_id)
                prev = self.get(latest) if latest else None
                before = self._read("manifest/"+latest) if latest else {}
                refs = {}
                levels = set()
                identities = set()
                for raw in elements:
                    item, shape = normalize(raw, model_id, links)
                    key = item["key"]
                    occurrence = (item["source"], item["uid"])
                    if key in refs or occurrence in identities:
                        raise ValueError("Chiave Revit duplicata: "+key)
                    identities.add(occurrence)
                    levels.add(item["level"])
                    checks.inspect(item)
                    refs[key] = digest(item)
                    self._blob("geometry/"+item["shape"], shape)
                    self._blob("item/"+refs[key], item)
                if not refs:
                    raise ValueError("Nessuna geometria da esportare")
                added = len(refs.keys()-before.keys())
                removed = len(before.keys()-refs.keys())
                unchanged = sum(before.get(k)==v for k,v in refs.items())
                snapshot, mode = self._sync_model(meta, refs, before, prev, uid, levels)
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
                    elapsed = time.monotonic()-start
                    summary.update(dbSeconds=round(elapsed,3), seconds=round(elapsed+meta["captureSeconds"],3))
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
            start = time.monotonic()
            with self.lock:
                self.active["publish"]=(record["name"],"Pubblicazione IFC",start)
            tmp = self.stage/(uid+"-publishing.ifc")
            try:
                native("publish", self.models/record["snapshot"], tmp)
                record.update(sha256=sha(tmp), ifcBytes=tmp.stat().st_size,
                              ifcSeconds=round(time.monotonic()-start,3))
                os.replace(tmp,file)
                self._write(**{"export/"+uid:record})
                return file
            finally:
                tmp.unlink(missing_ok=True)
                with self.lock:
                    self.active.pop("publish",None)

    def close(self):
        self.db.close()
