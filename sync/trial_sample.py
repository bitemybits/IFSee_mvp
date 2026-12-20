"""Read a bounded geometry sample from the running IFSee service, in memory only."""
from contextlib import closing, contextmanager
from http.client import HTTPConnection, HTTPException
import json
import re
from struct import Struct

from ifsee.accelerator import MIN_BYTES as _MIN_MESH
from ifsee.mesh import unpack

_MIB = 1024 * 1024
_SAMPLE = 16 * _MIB
_SCAN = 64 * _MIB
_RECORD = Struct("<II")


@contextmanager
def _get(path):
    # Direct loopback connection. HTTPConnection never follows redirects.
    with closing(HTTPConnection("127.0.0.1", 8741, timeout=15)) as conn:
        conn.request("GET", path)
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError
            yield response


def _read(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError
    return data


def _sample(stream):
    if _read(stream, 4) != b"IFP1":
        raise ValueError
    remaining, budget = _SCAN - 4, _SAMPLE
    seen = set()
    rows = 0
    while remaining >= _RECORD.size and budget >= _MIN_MESH and len(seen) < 32:
        meta, size = _RECORD.unpack(_read(stream, _RECORD.size))
        remaining -= _RECORD.size
        if not meta:
            if size != rows or (remaining and stream.read(1)):
                raise ValueError
            return
        if meta > 16 * _MIB:
            raise ValueError
        if meta + size > remaining:
            return
        remaining -= meta + size
        rows += 1
        take = _MIN_MESH <= size <= budget
        skip = meta if take else meta + size
        while skip:  # Discard metadata and ineligible geometry in bounded reads.
            chunk = min(skip, 65536)
            _read(stream, chunk)
            skip -= chunk
        if take:
            data = _read(stream, size)
            if data not in seen:
                unpack(data)  # Canonical IFM1 size, checksum, coordinate and index checks.
                seen.add(data)
                budget -= size
                yield data


def latest_meshes():
    """Yield unique IFM1 bytes. An empty sample means no eligible local geometry."""
    try:
        with _get("/api/exports") as response:
            raw = response.read(4 * _MIB + 1)
            if len(raw) > 4 * _MIB:
                raise ValueError
            exports = json.loads(raw)["exports"]
        if not isinstance(exports, list):
            raise ValueError
        for item in exports:  # Newest first.
            if not isinstance(item, dict):
                raise ValueError
            if item.get("binaryPreview") is True and not item.get("demo"):
                uid = item["id"]
                if not re.fullmatch("[a-f0-9]{32}", uid):
                    raise ValueError
                with _get(f"/api/exports/{uid}/preview.bin") as response:
                    yield from _sample(response)
                return
    except (OSError, HTTPException):
        raise RuntimeError("Cannot read IFSee on 127.0.0.1:8741. Start IFSee and retry.") from None
    except (KeyError, TypeError, ValueError, RecursionError):
        raise RuntimeError("Invalid or incomplete IFSee preview response.") from None
