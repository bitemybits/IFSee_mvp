"""Loopback web interface, revision-scoped IFC retry and private disk inbox consumer."""
from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import re
import shutil
import time
from urllib.parse import urlsplit

from . import __version__
from .capture import encode
from .background import ready
from .quality import csv_report
from .store import APP

STATIC = {"/":"index.html","/thatopen/viewer.js":"thatopen/viewer.js",
          "/thatopen/licenses.txt":"thatopen/licenses.txt",**{"/"+p:p for p in
    ["index.html","viewer.css","screener.css","style.css","app.js","viewer.js","screener.js"]}}
HTTP_TYPES = {".txt":"text/plain", ".js":"text/javascript", ".html":"text/html", ".css":"text/css"}
READY = re.compile(r"([a-f0-9]{32})\.ready")
ENDPOINT = re.compile(r"/api/exports/([a-f0-9]{32})/(preview|preview\.bin|model\.ifc|quality|quality\.csv)")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def pending(root):
    jobs = []
    for part in root.glob("*.partial"):
        try:
            info = read_json(part/"header.json")
            elapsed = time.time()-datetime.fromisoformat(info["startedAt"]).timestamp()
            if elapsed > 0 and time.time()-part.stat().st_mtime < 12*3600:
                jobs.append(dict(name=info["name"], elapsed=round(elapsed,3), stage="capture", phase="Lettura Revit", done=0, total=None))
        except (OSError, KeyError, ValueError, TypeError):
            continue
    return jobs


class CapturedRows:
    """Fix2 records the count alongside the spool. Older captures use a bounded scan."""

    def __init__(self, folder):
        self.folder = folder
        self.path = folder/"elements.ndjson"

    def __len__(self):
        # Match the immutable queue ID, never a different model's most recent log.
        diagnostics = self.folder.parent.parent/"diagnostics"
        try:
            for path in diagnostics.glob("capture-*-"+self.folder.stem+".log"):
                with path.open("rb") as stream:
                    for line in stream:
                        match = re.search(rb"\bSUMMARY captured=(\d{1,12})\b", line)
                        if match:
                            return int(match[1])
        except OSError:
            pass  # Logging is optional. Count nonblank lines without parsing their geometry.
        with self.path.open("rb") as raw:
            if raw.read(3) != b"\xef\xbb\xbf":
                raw.seek(0)
            return sum(1 for line in raw if not line.isspace())

    def encoded_lines(self):
        with self.path.open("rb") as raw:
            if raw.read(3) != b"\xef\xbb\xbf":
                raw.seek(0)
            for line in raw:
                if not line.isspace():
                    yield line

    def __iter__(self):
        for line in self.encoded_lines():
            yield json.loads(line)


def ingest_next(repo, inbox):
    jobs = sorted((p for p in inbox.glob("*.ready") if READY.fullmatch(p.name) and
                   p.is_dir() and not p.is_symlink()), key=lambda p:p.stat().st_mtime_ns)
    if not jobs:
        return False
    incoming = jobs[0]
    name = incoming.stem
    try:
        meta = read_json(incoming/"meta.json")
        name = meta["name"]
        rows = CapturedRows(incoming)
        if "captureBytes" in meta and rows.path.stat().st_size != meta["captureBytes"]:
            raise ValueError("Dimensione del pacchetto Revit errata")
        record = repo.ingest(meta, rows, incoming.stem)
    except Exception as exc:
        logging.exception("Acquisizione sospesa: %s", incoming.stem)
        repo.failure(name, str(exc)[:360])
        incoming.rename(incoming.with_suffix(".failed"))
    else:
        # Only confirmed, durable catalogs can be referenced on the next capture.
        # A missed receipt costs one full capture, never the committed revision.
        if ("captureId" in meta and re.fullmatch("[a-f0-9]{64}", record["modelId"]) and
                repo._read("last/"+record["modelId"]) == incoming.stem):
            try:
                directory = repo.root/"capture-base"
                directory.mkdir(exist_ok=True)
                tmp = directory/(record["modelId"]+".tmp")
                tmp.write_text(incoming.stem, encoding="ascii")
                tmp.replace(tmp.with_suffix(".txt"))
            except OSError:
                logging.warning("Conferma acquisizione non disponibile", exc_info=True)
        # The same UUID is idempotent if the process exits before cleanup.
        shutil.rmtree(incoming)
    return True


def watch(repo, inbox, stop):
    inbox.mkdir(exist_ok=True,parents=True)
    while not stop.is_set():
        try:
            if not ingest_next(repo, inbox):
                stop.wait(0.55)
        except Exception:
            logging.exception("Errore durante il controllo della coda")
            stop.wait(2)


class Handler(BaseHTTPRequestHandler):
    server_version = "IFSee"
    sys_version = ""
    def log_message(self, fmt, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(120)
        self.sent = False

    def begin(self, mime, length=None, status=200, filename=None, compressed=False):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("Content-Security-Policy",
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'")
        if compressed:
            self.send_header("Content-Encoding","gzip")
        if length is not None:
            self.send_header("Content-Length",str(length))
        if filename:
            self.send_header("Content-Disposition",'attachment; filename="'+filename+'"')
        self.end_headers()
        self.sent = True

    def send(self, data, status=200, mime="application/json; charset=utf-8", name=None):
        body = data if isinstance(data, bytes) else encode(data)
        zip_it = len(body) > 1500 and "gzip" in self.headers.get("Accept-Encoding","") and not name
        if zip_it:
            body = gzip.compress(body, compresslevel=2)
        self.begin(mime, len(body), status, name, zip_it)
        self.wfile.write(body)

    def do_POST(self):
        # The web API has one narrowly scoped action. A cross-site form cannot
        # provide the custom header, and we do not grant cross-origin preflight.
        host = self.headers.get("Host")
        port = self.server.server_port
        if (host not in {f"127.0.0.1:{port}", f"localhost:{port}"} or
                self.headers.get("Origin") != "http://"+host or
                self.headers.get("Sec-Fetch-Site") == "cross-site" or
                self.headers.get("X-IFSee-Retry") != "1"):
            return self.send({"error":"Solo accesso locale"}, 403)
        match = re.fullmatch(r"/api/exports/([a-f0-9]{32})/retry", self.path)
        if not match:
            return self.send({"error":"Risorsa non trovata"}, 404)
        try:
            accepted = self.server.repo.retry(match[1])
        except KeyError:
            return self.send({"error":"Versione non trovata"}, 404)
        except Exception:
            logging.exception("Riavvio conversione")
            return self.send({"error":"Impossibile riavviare la conversione"}, 500)
        if not accepted:
            return self.send({"error":"Conversione già pronta o in corso"}, 409)
        return self.send({"ifcStatus":"queued"}, 202)

    def do_GET(self):
        port = self.server.server_port
        local = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in local or (
                self.headers.get("Origin") and self.headers["Origin"] != "http://"+self.headers["Host"]
            ) or self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self.send({"error":"Solo accesso locale"}, 403)
        try:
            self.route(urlsplit(self.path).path)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError):
            pass
        except KeyError:
            if not self.sent:
                self.send({"error":"Versione non trovata"},404)
        except Exception:
            logging.exception("Errore locale")
            if not self.sent:
                self.send({"error":"Operazione non riuscita. Controlla il registro locale di IFSee."},500)

    def route(self, path):
        repo = self.server.repo
        if path in STATIC:
            f = APP/"web"/STATIC[path]
            if not f.is_file():
                return self.send({"error":"Componente non installato"},404)
            return self.send(f.read_bytes(),mime=HTTP_TYPES[f.suffix]+"; charset=utf-8")
        if path == "/api/health":
            return self.send(dict(app="IFSee", ok=True, version=__version__))
        if path == "/api/exports":
            data = repo.summary()
            if self.server.inbox:
                data["active"].extend(pending(self.server.inbox))
            return self.send(data)
        match = ENDPOINT.fullmatch(path)
        if not match:
            return self.send({"error":"Risorsa non trovata"},404)
        uid, action = match.groups()
        rec = repo.get(uid)
        filename = "IFSee-"+uid[:8]+f'-V{rec["version"]:02d}'
        if action == "model.ifc":
            if not ready(rec):
                return self.send({"error":"Conversione IFC non completata","ifcStatus":rec.get("ifcStatus")},409)
            file = repo.publish(uid)
            with file.open("rb") as src:
                self.begin("application/octet-stream",file.stat().st_size,filename=filename+".ifc")
                shutil.copyfileobj(src,self.wfile,256*1024)
        elif action == "preview.bin":
            self.begin("application/octet-stream")
            # Stream one unique shape at a time without another in-memory model.
            for part in repo.preview_binary(uid):
                self.wfile.write(part)
        elif action == "quality":
            self.send(repo.quality(uid))
        elif action == "quality.csv":
            self.send(csv_report(repo.quality(uid)),mime="text/csv; charset=utf-8",name=filename+".csv")
        else:
            # Stream compressed geometry without materialising a second model on the server.
            compressed = "gzip" in self.headers.get("Accept-Encoding", "")
            self.begin("application/json; charset=utf-8", compressed=compressed)
            stream = gzip.GzipFile(fileobj=self.wfile,mode="wb",compresslevel=2) if compressed else nullcontext(self.wfile)
            with stream as body:
                body.write(b'{"elements":[')
                for i,row in enumerate(repo.preview(uid)):
                    if i:
                        body.write(b',')
                    body.write(encode(row))
                body.write(b']}')


class LocalServer(ThreadingHTTPServer):
    daemon_threads = False
    allow_reuse_address = False
    def __init__(self, port, repo=None, inbox=None):
        super().__init__(("127.0.0.1",port),Handler)
        self.repo = repo
        self.inbox = inbox
