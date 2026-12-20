"""Durable local history and a private per-model IFC snapshot for each distinct revision."""
from __future__ import annotations

from collections import Counter, OrderedDict
import hashlib
import json
import logging
import os
import re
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
from .background import Converter, ready
from .mesh import pack, binary_preview
from .mapping import map_class
from .fields import props, value_type
from .progress import Job
from .quality import Screen, MappingAudit, profile, DEFAULT

APP = Path(__file__).resolve().parent.parent


def _backend(requested):
    mode = requested or os.environ.get("IFSEE_IFC_BACKEND")
    return mode if mode in ("cuda", "cpp") else "cpu"


def native(action, target, *args, job, cpu_only=False, backend=None):
    # Drain a single pipe so native diagnostics can never fill a second buffer.
    # The native process still has exclusive access to the writable staging model.
    args = [sys.executable, "-B", "-m", "ifsee.native", action, str(target), *map(str, args)]
    reason = ""
    env = dict(os.environ, IFSEE_PROGRESS="1")
    report = None
    if action == "build":
        env.update(IFSEE_IFC_BACKEND="cpu" if cpu_only else _backend(backend), IFSEE_IFC_REPORT="1")
    with subprocess.Popen(args, cwd=APP, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=env,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as worker:
        for line in worker.stdout:
            if line.startswith(b"IFSEE_BACKEND "):
                report = line[14:] if report is None and len(line) <= 8192 else b""
            elif not job.child_message(line) and line.strip():
                reason = line.decode("utf-8", "replace").strip()[:250]
    if worker.returncode:
        raise RuntimeError("IfcOpenShell · " + (reason or f"codice {worker.returncode}"))
    if action == "build":
        # The worker reports only after reopening and verifying the whole model.
        try:
            stats = json.loads(report)
            if (stats["requested"] == env["IFSEE_IFC_BACKEND"] and
                    all(type(stats[k]) is int and stats[k] >= 0 for k in ("cpu", "cpp", "cuda")) and
                    (stats["fallback"] is None or isinstance(stats["fallback"], str))):
                logging.info("IFSEE_BACKEND %s", encode(stats).decode())
                return stats
        except (ValueError, TypeError, KeyError, RecursionError):
            pass
        raise RuntimeError("Rapporto del backend IFC mancante o non valido")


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
            {(group, key): value_type(v, group, key, item) for group, values in props(item)
             for key, v in values.items()})


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Repository:
    """One local writer. Version visibility is controlled by a single RocksDB WriteBatch."""

    def __init__(self, root, *, background=False):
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
        self._stop = threading.Event()
        self.mesh_lock = threading.Lock()
        self.decoders = [threading.Lock() for _ in range(32)]
        self.buffers = OrderedDict()
        self.buffer_bytes = 0
        # The live service opts in. Standalone tools can still wait for one
        # verified snapshot or fail without exposing a partial revision.
        self.background = background
        self.converter = Converter(self) if background else None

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
            item = json.loads(self._content("item/", ref))
            if item["key"] != key:
                raise ValueError("Indice danneggiato")
            yield item

    def preview(self, uid):
        self.get(uid)
        refs = self._read("manifest/"+uid)
        for item in self._rows(refs):
            yield public(item, json.loads(self._content("geometry/", item["shape"])))

    def _mesh(self, key):
        # Serialize cache misses for the same shape while unrelated shapes can load.
        with self.decoders[hash(key) % len(self.decoders)]:
            return self._mesh_buffer(key)

    def _mesh_buffer(self, key):
        # Binary buffers are derived from one backward-compatible source of truth.
        # A bounded cache avoids decoding the same shape for preview + conversion.
        with self.mesh_lock:
            if key in self.buffers:
                self.buffers.move_to_end(key)
                return self.buffers[key]
        payload = pack(json.loads(self._content("geometry/", key)))
        limit = 96 * 1024 * 1024
        if len(payload) <= limit:
            with self.mesh_lock:
                if key not in self.buffers:
                    while self.buffer_bytes + len(payload) > limit:
                        self.buffer_bytes -= len(self.buffers.popitem(last=False)[1])
                    self.buffers[key] = payload
                    self.buffer_bytes += len(payload)
        return payload

    def preview_binary(self, uid):
        self.get(uid)
        return binary_preview(self._rows(self._read("manifest/"+uid)), self._mesh)

    def retry(self, uid):
        return self.background and self.converter.retry(uid)

    def _patch_plan(self, refs, old, job):
        # Only compare changed metadata. Avoid a potentially large copy when a
        # property type, set, class, level or colour already requires a rebuild.
        changed = [k for k, ref in refs.items() if old[k] != ref]
        job.report("preflight", "Controllo modifiche", total=len(changed))
        mesh_changes = set()
        for i, key in enumerate(changed):
            item = json.loads(self._content("item/", refs[key]))
            job.before(i, item)
            previous = json.loads(self._content("item/", old[key]))
            new_schema = structure(item)
            old_schema = structure(previous)
            if (previous.get("key") != key or item["key"] != key
                    or old_schema[:3] != new_schema[:3]
                    or not old_schema[3].items() <= new_schema[3].items()):
                job.report("preflight", "Ricostruzione necessaria", i+1, len(changed))
                return None
            if item["shape"] != previous["shape"]:
                mesh_changes.add(key)
        job.finish_pass(len(changed))
        return mesh_changes

    def _stage_rows(self, out, refs, old, patch, mesh_changes, job, repeats):
        job.report("staging", "Preparazione dati IFC", total=len(refs))
        count = 0
        offsets = {}
        with ((out/"patch.ndjson").open("wb") as changes,
              (out/"verify.ndjson").open("wb") as check,
              (out/"meshes.bin").open("wb") as meshes):
            for i, (key, ref) in enumerate(refs.items()):
                encoded = self._content("item/", ref)
                row = json.loads(encoded)
                if row["key"] != key:
                    raise ValueError("Indice danneggiato")
                job.before(i, row)
                check.write(encoded + b"\n")
                if patch and ref == old[key]:
                    continue
                entry = {"item":row}
                if not patch or key in mesh_changes:
                    shape = row["shape"]
                    if shape not in offsets:
                        data = self._mesh(shape)
                        offsets[shape] = (meshes.tell(), len(data))
                        meshes.write(data)
                        del data
                    offset, length = offsets[shape]
                    entry.update(meshRef=shape, meshOffset=offset, meshLength=length,
                                 shared=not patch and (shape, row.get("color")) in repeats)
                changes.write(encode(entry)+b"\n")
                count += 1
        job.finish_pass(len(refs))
        return count, len(offsets)

    def convert(self, record, job):
        # Re-evaluate the actual previous verified base at execution time. The
        # preceding revision may still have been queued at capture time.
        uid = record["id"]
        refs = self._read("manifest/"+uid)
        if len(refs) != record["count"]:
            raise ValueError("Manifesto di versione incompleto")
        previous = record.get("previousId")
        prev = None
        version = record["version"]
        while previous:
            candidate = self.get(previous)
            if candidate["modelId"] != record["modelId"] or candidate["version"] >= version:
                raise ValueError("Cronologia del modello non valida")
            if ready(candidate) and self._snapshot_exists(candidate):
                prev = candidate
                break
            version = candidate["version"]
            previous = candidate.get("previousId")
        old = self._read("manifest/"+prev["id"]) if prev else {}
        info = self._read("plan/"+uid)
        repeats = {tuple(pair) for pair in info["repeats"]}
        snapshot, mode, written, stats = self._sync_model(
            record, refs, old, prev, uid, info["levels"], job, repeats)
        record["indexHash"] = ((prev or {}).get("indexHash") if mode == "reused" else None) or sha(
            self.models/snapshot/"index.json")
        record["ifcBackendStats"] = stats
        return snapshot, mode, written, prev["id"] if prev else None

    def _snapshot_exists(self, record):
        folder = self.models/record["snapshot"]
        try:
            current = (folder/"model.rdb"/"CURRENT").read_text(encoding="ascii").strip()
            index = folder/"index.json"
            return bool(re.fullmatch(r"MANIFEST-[0-9]+", current) and
                        (folder/"model.rdb"/current).stat().st_size and index.stat().st_size and
                        ("indexHash" not in record or sha(index) == record["indexHash"]))
        except (OSError, UnicodeError):
            return False

    def _sync_model(self, meta, refs, old, prev, uid, levels, job, repeats):
        backend = _backend(meta.get("ifcBackend"))
        mode = "full"
        mesh_changes = None
        if prev and prev["name"] == meta["name"]:
            if refs == old:
                return prev["snapshot"], "reused", 0, dict(requested=backend, cpu=0, cpp=0, cuda=0, fallback=None)
            if old.keys() == refs.keys():
                mesh_changes = self._patch_plan(refs, old, job)
                mode = "incremental" if mesh_changes is not None else "rebuilt"
        out = self.stage/uid
        cpu_only = False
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
                count, written = self._stage_rows(out, refs, old, patch, mesh_changes, job, repeats)
                (out/"request.json").write_bytes(encode(dict(
                    modelId=meta["modelId"], name=meta["name"], levels=sorted(levels),
                    incremental=patch, total=len(refs), patchCount=count)))
                job.report("worker", "Avvio di IfcOpenShell")
                try:
                    stats = native("build", out, job=job, cpu_only=cpu_only, backend=backend)
                except RuntimeError as ex:
                    if written and not cpu_only and backend in ("cuda", "cpp"):
                        # Discard the entire staging copy, including a failed integrity check.
                        logging.warning("Conversione sperimentale fallita: %s", ex)
                        job.report("retry", "Nuovo tentativo su CPU")
                        cpu_only = True
                        continue
                    if not patch:
                        raise
                    logging.warning("Ricostruzione della copia di lavoro: %s", ex)
                    job.report("retry", "Ricostruzione di sicurezza")
                    mode = "rebuilt"
                    continue
                for name in ("patch.ndjson", "request.json", "verify.ndjson", "meshes.bin"):
                    (out/name).unlink()
                final = self.models/uid
                if final.exists():
                    # Retry after a crash between rename and the catalog commit.
                    existing = self._read("export/"+uid)
                    if existing and ready(existing):
                        raise RuntimeError("Versione già pubblicata")
                    shutil.rmtree(final)
                out.rename(final)
                return uid, mode, written, stats
            finally:
                if out.exists():
                    shutil.rmtree(out)

    def _capture_base(self, meta, uid):
        delta = meta["format"] == 2
        if delta or any(k in meta for k in ("captureId", "captureBase", "captureCount", "captureBytes", "captureReused")):
            if (meta.get("captureId") != uid or
                    any(type(meta.get(k)) is not int or meta[k] < 0
                        for k in ("captureCount", "captureBytes", "captureReused")) or
                    delta != (meta["captureReused"] > 0) or delta != ("captureBase" in meta)):
                raise ValueError("Metadati di acquisizione incoerenti")
        if not delta:
            return {}
        base = meta["captureBase"]
        if not isinstance(base, str) or not re.fullmatch("[0-9a-f]{32}", base):
            raise ValueError("ID della versione di base non valido")
        source = self._read("export/"+base)
        if not source or source["modelId"] != meta["modelId"]:
            raise ValueError("Base di acquisizione assente o incompatibile. Ripetere IFSee Sync.")
        return self._read("manifest/"+base)

    def _incoming(self, elements, model_id, links, old_lines, blobs, lines, base):
        # A line fingerprint is valid only for this model and capture/mapper
        # version. Never infer equality from a family/type name or a revision ID.
        spooled = hasattr(elements, "encoded_lines")
        for raw in elements.encoded_lines() if spooled else elements:
            token = hashlib.sha256(raw).hexdigest() if spooled else None
            ref = old_lines.get(token)
            if ref:
                item = json.loads(self._content("item/", ref))
                if item["source"] and item["source"] not in links:
                    raise ValueError("Geometria senza collegamento caricato")
                if ("geometry/"+item["shape"]).encode() in self.db:
                    lines[token] = ref
                    yield item, ref, True, False
                    continue
            if spooled:
                raw = json.loads(raw)
            cls, reason = map_class(raw)
            previous = None
            if "reuse" in raw:
                # Compact lines are only meaningful relative to their exact base.
                # They must never enter the byte-identical full row cache.
                token = None
                if raw.get("key") not in base:
                    raise ValueError("Elemento assente dalla versione di base")
                previous = json.loads(self._content("item/", base[raw["key"]]))
                if ("geometry/"+previous["shape"]).encode() not in self.db:
                    raise ValueError("Geometria di base assente. Ripetere IFSee Sync.")
            item, shape = normalize(dict(raw, ifcClass=cls), model_id, links,
                                    encoded=True, previous=previous)
            item.update(mappingVersion=2, mappingReason=reason)
            data = encode(item)
            ref = hashlib.sha256(data).hexdigest()
            if shape is not None:
                blobs.add("geometry/"+item["shape"], shape)
            blobs.add("item/"+ref, data)
            if token:
                lines[token] = ref
            yield item, ref, False, shape is None

    def ingest(self, meta, elements, uid=None):
        uid = uid or uuid.uuid4().hex
        if not isinstance(uid,str) or len(uid)!=32 or uuid.UUID(hex=uid).hex!=uid:
            raise ValueError("ID di acquisizione non valido")
        with self.writer:
            links = header(meta)
            existing = self._read("export/"+uid)
            if existing:
                if existing["modelId"] != meta["modelId"] or meta.get("captureId", uid) != uid:
                    raise ValueError("ID di acquisizione duplicato per un altro modello")
                return existing
            base = self._capture_base(meta, uid)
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
                old_lines = self._read("lines-v2/"+latest, {}) if latest else {}
                lines = {}
                copies, audit = Counter(), MappingAudit()
                cached = inherited = geometry = placement = metadata = 0
                total = meta.get("captureCount")
                if total is None and hasattr(elements, "__len__"):
                    total = len(elements)
                job.report("catalog", "Geometrie e proprietà in RocksDB", total=total)
                blobs = BlobBatch(self.db)
                incoming = self._incoming(elements, model_id, links, old_lines, blobs, lines, base)
                try:
                    for i, (item, ref, reused, compact) in enumerate(incoming):
                        job.before(i, item)
                        cached += int(reused)
                        inherited += int(compact)
                        key = item["key"]
                        occurrence = (item["source"], item["uid"])
                        if key in refs or occurrence in identities:
                            raise ValueError("Chiave Revit duplicata: "+key)
                        identities.add(occurrence)
                        levels.add(item["level"])
                        checks.inspect(item)
                        audit.inspect(item)
                        refs[key] = ref
                        copies[item["shape"],item.get("color")] += 1
                        if key in before and before[key] != ref:
                            prior = json.loads(self._content("item/", before[key]))
                            geometry += int(prior["shape"] != item["shape"])
                            placement += int(prior["origin"] != item["origin"])
                            excluded = {"shape","origin","mappingVersion","mappingReason"}
                            metadata += int(any(prior.get(f) != item.get(f) or type(prior.get(f)) != type(item.get(f))
                                                for f in (prior.keys() | item.keys()) - excluded)
                                            or encode(prior["properties"]) != encode(item["properties"]))
                finally:
                    incoming.close()
                if (total is not None and len(refs) != total) or inherited != meta.get("captureReused", 0):
                    raise ValueError("Inventario di acquisizione incompleto o conteggio errato")
                blobs.flush()
                job.finish_pass(len(refs))
                if not refs:
                    raise ValueError("Nessuna geometria da esportare")
                added = len(refs.keys()-before.keys())
                removed = len(before.keys()-refs.keys())
                unchanged = sum(before.get(k)==v for k,v in refs.items())
                repeats = [pair for pair,n in copies.items() if n > 1]
                if self.background:
                    snapshot, mode, written = None, None, None
                else:
                    snapshot, mode, written, stats = self._sync_model(meta, refs, before, prev, uid, levels, job, set())
                job.report("commit", "Salvataggio della versione")
                version = prev["version"]+1 if prev else 1
                warnings = list(meta["warnings"])
                missing = sum(not l["loaded"] for l in meta["links"])
                if missing:
                    warnings.append(f"{missing} collegamenti assenti. Tutti i controlli riguardano solo gli elementi acquisiti.")
                if not checks.summary()["total"]:
                    warnings.append("Nessuna regola applicabile agli elementi acquisiti.")
                summary = {k:meta[k] for k in ("modelId","name","workshared","revision","startedAt",
                                                "links","captureSeconds","identityKind","revitVersion","ifcBackend",
                                                "modified","detached","captureReused","captureBytes","captureBase") if k in meta}
                summary.update(unsaved=bool(meta.get("modified")), id=uid, version=version, count=len(refs), snapshot=snapshot, mode=mode,
                               createdAt=timestamp(), warnings=warnings, added=added, removed=removed,
                               unchanged=unchanged, modified=len(refs)-added-unchanged, demo=bool(meta.get("demo")),
                               quality=checks.summary(), ifcSeconds=None, ifcBytes=None)
                summary.update(geometryChanged=geometry, placementChanged=placement, dataChanged=metadata,
                               geometryWritten=written, cachedRows=cached, mappingReview=audit.review)
                if self.background:
                    summary.update(previousId=latest, ifcStatus="queued", ifcBuildSeconds=None,
                                   ifcStages=[], ifcError=None, binaryPreview=True)
                else:
                    summary["ifcBackendStats"] = stats
                report = checks.report()
                report["mapping"] = audit.report()
                self._write(**{"manifest/"+uid:refs, "quality/"+uid:report,
                               "lines-v2/"+uid:lines, "plan/"+uid:dict(levels=sorted(levels), repeats=repeats)})
                with self.lock:
                    ids = [uid, *self.ids]
                    elapsed = time.monotonic()-job.start
                    summary.update(stages=job.timings(), dbSeconds=round(elapsed,3), seconds=round(elapsed+meta["captureSeconds"],3))
                    if self.background:
                        self.converter.marker.touch()
                    self._write(**{"export/"+uid:summary, "last/"+model_id:uid, "history":ids})
                    self.ids = ids
                    if self.background:
                        self.converter.enqueue(uid)
                return summary
            finally:
                with self.lock:
                    self.active.pop("ingest", None)

    def publish(self, uid):
        with self.publisher:
            record = self.get(uid)
            if not ready(record):
                raise RuntimeError("Conversione IFC non completata")
            # Identical revisions share one immutable verified IFC and STEP file.
            snap = record["snapshot"]
            file = self.files/(snap+".ifc")
            cached = self._read("step/"+snap) or self.get(snap)
            if file.is_file() and cached.get("sha256")==sha(file):
                if not record.get("sha256"):
                    record.update(sha256=cached["sha256"], ifcBytes=file.stat().st_size,
                                  ifcSeconds=0., stepReused=True)
                    self._write(**{"export/"+uid:record})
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
                self._write(**{"export/"+uid:record, "step/"+snap:dict(sha256=record["sha256"])})
                return file
            finally:
                tmp.unlink(missing_ok=True)
                with self.lock:
                    self.active.pop("publish",None)

    def close(self):
        if self.converter:
            self.converter.close()
        self.db.close()
