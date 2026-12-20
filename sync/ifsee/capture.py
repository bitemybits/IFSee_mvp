"""Validate a complete, read-only Revit inventory. Coordinates are host metres."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone

# IFC base64 alphabet, with the first character limited to 0..3.
_ALPHABET = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/",
                          "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$")


def gid(*parts):
    token = uuid.uuid5(uuid.NAMESPACE_URL, encode(["IFSee4", *parts]).decode())
    return base64.b64encode(b"\0\0" + token.bytes).decode()[2:].translate(_ALPHABET)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode()


def digest(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def string(s, maxlen=4096, required=False):
    if not isinstance(s, str) or "\0" in s or len(s) > maxlen or (required and not s.strip()):
        raise ValueError("Testo mancante o troppo lungo nel pacchetto Revit")
    return s


def header(meta):
    if type(meta.get("format")) is not int or meta["format"] not in (1, 2) or type(meta.get("workshared")) is not bool:
        raise ValueError("Formato acquisizione sconosciuto")
    if "ifcBackend" in meta and meta["ifcBackend"] != "cuda":
        raise ValueError("Backend IFC non valido")
    for field in ("modelId", "name", "startedAt"):
        string(meta[field], required=True)
    string(meta["revision"])
    if datetime.fromisoformat(meta["startedAt"].replace("Z", "+00:00")).tzinfo is None:
        raise ValueError("Orario senza fuso")
    if not math.isfinite(meta["captureSeconds"]) or meta["captureSeconds"] < 0:
        raise ValueError("Tempo non valido")
    if not isinstance(meta["links"], list) or not isinstance(meta["warnings"], list):
        raise ValueError("Metadati mancanti")
    links = set()
    for link in meta["links"]:
        key = string(link["key"], required=True)
        string(link["name"])
        if key in links or type(link["loaded"]) is not bool:
            raise ValueError("Collegamento duplicato o privo di stato")
        links.add(key)
    for w in meta["warnings"]:
        string(w, 16384)
    return {l["key"] for l in meta["links"] if l["loaded"]}


def normalize(raw, model, links, *, encoded=False, previous=None):
    row = {k: string(raw[k], required=k in ("uid", "key", "ifcClass"))
           for k in ("key", "uid", "source", "name", "type", "level", "ifcClass")}
    if row["source"] and row["source"] not in links:
        raise ValueError("Geometria senza collegamento caricato")
    if not re.fullmatch("Ifc[A-Za-z0-9]+", row["ifcClass"]):
        raise ValueError("Classe IFC non valida")
    row["guid"] = gid(model, "product", row["key"])
    if raw.get("hostKey"):
        row["hostKey"] = string(raw["hostKey"])
    props = {}
    for k, v in raw["properties"].items():
        string(k, 255, True)
        if v is None:
            continue
        if isinstance(v, str):
            string(v, 65535)
        elif type(v) not in (int, float, bool) or not math.isfinite(v):
            raise ValueError("Proprietà non scalare " + k)
        props[k] = v
    row["properties"] = props
    if re.fullmatch("#[a-fA-F0-9]{6}", raw.get("color") or ""):
        row["color"] = raw["color"]
    if "reuse" in raw:
        if (raw["reuse"] is not True or previous is None or
                any(k in raw for k in ("vertices", "indices", "origin", "shape")) or
                any(row[k] != previous[k] for k in ("key", "uid", "source", "guid", "ifcClass"))):
            raise ValueError("Riferimento geometrico non valido")
        row.update(origin=previous["origin"], shape=previous["shape"])
        return row, None
    verts = raw["vertices"]
    faces = raw["indices"]
    if (not isinstance(verts, list) or not isinstance(faces, list) or
            len(verts) < 9 or len(verts) % 3 or not faces or len(faces) % 3 or
            not all(type(c) in (float, int) and math.isfinite(c) and abs(c) < 1.e9 for c in verts) or
            not all(type(i) is int and 0 <= i < len(verts)//3 for i in faces)):
        raise ValueError("Mesh non valida per " + row["key"])
    # A common deterministic local frame keeps translations separate from shape storage.
    origin = [float(min(verts[i::3])) for i in range(3)]
    row["origin"] = origin
    shape = dict(vertices=[round(v - origin[i % 3], 9) for i, v in enumerate(verts)], indices=faces)
    # The hash and the compressed catalog value must use identical canonical bytes.
    payload = encode(shape)
    row["shape"] = hashlib.sha256(payload).hexdigest()
    return row, payload if encoded else shape


def public(row, shape):
    out = row.copy()
    origin = out.pop("origin")
    out.pop("shape")
    out["vertices"] = [round(v+origin[i % 3], 9) for i, v in enumerate(shape["vertices"])]
    out["indices"] = shape["indices"]
    return out
