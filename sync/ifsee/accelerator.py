"""Opt-in CoordIndex conversion. A single serial IFC build owns the driver."""
from array import array
import os
from pathlib import Path
import sys
import time

from .mesh import _numbers, _parts, unpack

MIN_BYTES = 256 * 1024


def _library():
    import ctypes as c
    if sys.byteorder != "little" or array("I").itemsize != 4:
        raise OSError("Unsupported packed index format")
    name = "ifsee_convert.dll" if sys.platform == "win32" else "ifsee_convert.so"
    lib = c.CDLL(str(Path(__file__).resolve().with_name(name)))
    lib.ifsee_convert_ifm1.argtypes = (c.c_char_p, c.c_size_t, c.c_size_t,
                                       c.c_void_p, c.c_size_t, c.c_int)
    lib.ifsee_convert_ifm1.restype = c.c_int
    lib.ifsee_cuda_close.argtypes = ()
    lib.ifsee_cuda_close.restype = None
    return lib


class MeshConverter:
    def __init__(self):
        mode = os.environ.get("IFSEE_IFC_BACKEND", "cpu")
        self.mode = mode if mode in ("cpp", "cuda") else "cpu"
        self.lib = None
        self.minimum = MIN_BYTES
        if self.mode != "cpu":
            try:
                self.minimum = max(0, int(os.environ.get("IFSEE_CUDA_MIN_BYTES", MIN_BYTES)))
            except ValueError:
                pass
        self.stats = dict(requested=self.mode, cpu=0, cpp=0, cuda=0, fallback=None,
                          nativeSeconds=0.0, minBytes=self.minimum)

    def close(self):
        if self.lib is not None:
            self.lib.ifsee_cuda_close()
            self.lib = None

    def prepare(self, data):
        """Retain zero-based data for the source hash, alongside optional IFC indices."""
        if self.mode != "cpu" and type(data) is bytes and len(data) >= self.minimum:
            if self.lib is None:
                try:
                    self.lib = _library()
                except (ImportError, OSError, AttributeError):
                    self.stats["fallback"] = "Conversion library unavailable"
                    self.mode = "cpu"
            if self.lib is not None:
                xyz, faces = _parts(data)  # Header, lengths and CRC before any native access.
                out = array("I", [0]) * (len(faces) // 4)
                args = data, len(data), len(xyz) // 24, *out.buffer_info()
                start = time.perf_counter()
                rc = self.lib.ifsee_convert_ifm1(*args, self.mode == "cuda")
                if self.mode == "cuda" and rc not in (0, -1):
                    # Overwrite the entire output. Never reuse a partial GPU result.
                    self.stats["fallback"] = "CUDA driver unavailable" if rc == -2 else f"CUDA error {rc}"
                    self.mode = "cpp"
                    rc = self.lib.ifsee_convert_ifm1(*args, False)
                self.stats["nativeSeconds"] += time.perf_counter() - start
                if rc:
                    raise ValueError("Coordinate o indici mesh non validi")
                self.stats[self.mode] += 1
                return dict(vertices=_numbers(xyz, "d"), indices=_numbers(faces, "I")), out
        self.stats["cpu"] += 1
        return unpack(data), None
