"""Compact local geometry and a streamed, revision-scoped viewer protocol.

IFM1 = tag, vertex count, triangle count and CRC-32 of the two arrays, followed
by XYZ triples of float64 metres then triples of zero-based uint32 indices.
IFP1 = tag and records (metadata length, mesh length, UTF-8 JSON, optional
IFM1). Only the first occurrence of a shape carries geometry. A final record
(0, element count) distinguishes a successful transfer from a truncated one.
All integers in the wire formats are little-endian uint32.
"""
from __future__ import annotations

from array import array
from functools import cache
import math
from struct import Struct
import sys
from zlib import crc32

from .capture import encode

_HEADER = Struct("<4sIII")
_RECORD = Struct("<II")
_MAX_META = 16 * 1024 * 1024


def _values(vertices, indices):
    if (len(vertices) < 9 or len(vertices) % 3 or not indices or len(indices) % 3
            or _HEADER.size + 8 * len(vertices) + 4 * len(indices) > 0xffffffff):
        raise ValueError("Dimensioni mesh non valide")
    count = len(vertices) // 3
    if (not all(type(c) in (int, float) and abs(c) <= 2.e9 and math.isfinite(c) for c in vertices)
            or not all(type(i) is int and 0 <= i < count for i in indices)):
        raise ValueError("Coordinate o indici mesh non validi")


def _little(values):
    if sys.byteorder != "little":
        values.byteswap()
    return memoryview(values).cast("B")


def pack(shape):
    """Encode normalized geometry without changing its precision or triangle order."""
    vertices, indices = shape["vertices"], shape["indices"]
    _values(vertices, indices)
    xyz = _little(array("d", vertices))
    faces = _little(array("I", indices))
    head = _HEADER.pack(b"IFM1", len(vertices)//3, len(indices)//3, crc32(faces, crc32(xyz)))
    return b"".join((head, xyz, faces))


def _parts(data):
    if not isinstance(data, (bytes, bytearray, memoryview)) or not _HEADER.size <= len(data) <= 0xffffffff:
        raise ValueError("Mesh binaria assente o incompleta")
    magic, points, faces, checksum = _HEADER.unpack_from(data)
    body = memoryview(data)[_HEADER.size:]
    if (magic != b"IFM1" or points < 3 or not faces or len(body) != 24*points+12*faces
            or crc32(body) != checksum):
        raise ValueError("Mesh binaria non valida o danneggiata")
    return body[:24*points], body[24*points:]


def _numbers(raw, code):
    if sys.byteorder == "little":
        return raw.cast(code).tolist()
    values = array(code)
    values.frombytes(raw)
    values.byteswap()
    return values.tolist()


@cache
def _validator():
    """Load the optional companion only in processes that unpack IFC geometry."""
    if sys.byteorder != "little":
        return None
    try:
        import ctypes as c
        from pathlib import Path
        name = "ifsee_mesh.dll" if sys.platform == "win32" else "ifsee_mesh.so"
        check = c.CDLL(str(Path(__file__).resolve().with_name(name))).ifsee_validate_ifm1
        check.argtypes = (c.c_char_p, c.c_size_t, c.c_size_t)
        check.restype = c.c_int
        return check
    except (ImportError, OSError, AttributeError):
        return None


def unpack(data):
    """Restore the canonical arrays used by the IFC writer and verification."""
    xyz, faces = _parts(data)
    # ctypes releases the GIL. Only immutable bytes are safe to pass directly.
    check = _validator() if type(data) is bytes else None
    if check is not None and check(data, len(data), len(xyz)//24) != 1:
        raise ValueError("Coordinate o indici mesh non validi")
    vertices, indices = _numbers(xyz, "d"), _numbers(faces, "I")
    if check is None:
        _values(vertices, indices)
    return {"vertices":vertices, "indices":indices}


def binary_preview(rows, load_mesh):
    """Stream in element order and retain only keys, never the full mesh dictionary."""
    yield b"IFP1"
    shapes, keys = set(), set()
    for item in rows:
        key, shape, origin = item["key"], item["shape"], item["origin"]
        if (not key or key in keys or not shape or len(origin) != 3
                or not all(type(v) in (float, int) and math.isfinite(v) for v in origin)):
            raise ValueError("Elemento di anteprima non valido")
        keys.add(key)
        meta = encode(item)
        if len(meta) > _MAX_META:
            raise ValueError("Metadati di anteprima troppo grandi")
        mesh = b""
        if shape not in shapes:
            mesh = load_mesh(shape)
            _parts(mesh)
            shapes.add(shape)
        yield _RECORD.pack(len(meta), len(mesh)) + meta
        if mesh:
            yield mesh
    yield _RECORD.pack(0, len(keys))
