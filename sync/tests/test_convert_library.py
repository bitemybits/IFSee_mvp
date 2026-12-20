"""Exercise the compiled IFC converter directly, including CUDA when opted in."""
import ctypes as c
import math
import os
from pathlib import Path
import struct
import sys
import unittest
from zlib import crc32


LIB = Path(__file__).resolve().parents[1] / "ifsee" / (
    "ifsee_convert.dll" if sys.platform == "win32" else "ifsee_convert.so")
INDICES = (0, 2, 1, 2, 0, 3) * 87  # Multiple blocks and a partial last block.


def mesh(x=2.e9, indices=INDICES):
    body = struct.pack(f"<12d{len(indices)}I", -2.e9, 0, 0, x, 0, 0, 0, 1, 0, 0, 0, 1, *indices)
    return struct.pack("<4sIII", b"IFM1", 4, len(indices)//3, crc32(body)) + body


@unittest.skipUnless(LIB.is_file(), "Optional IFC converter is not installed")
class ConvertLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = c.CDLL(str(LIB))
        cls.lib.ifsee_convert_ifm1.argtypes = (c.c_char_p, c.c_size_t, c.c_size_t,
                                              c.POINTER(c.c_uint32), c.c_size_t, c.c_int)
        cls.lib.ifsee_convert_ifm1.restype = c.c_int
        cls.lib.ifsee_cuda_close.argtypes = ()
        cls.lib.ifsee_cuda_close.restype = None
        cls.addClassCleanup(cls.lib.ifsee_cuda_close)

    def convert(self, data, gpu=False, points=4, count=len(INDICES)):
        out = (c.c_uint32 * len(INDICES))()
        rc = self.lib.ifsee_convert_ifm1(data, len(data), points, out, count, gpu)
        return rc, out[:]

    def test_cpu(self):
        self.assertEqual(self.convert(mesh()), (0, [i+1 for i in INDICES]))

    def test_invalid(self):
        for x in (math.nan, math.inf, -math.inf, 2.e9+1, -2.e9-1):
            self.assertEqual(self.convert(mesh(x))[0], -1)
        for bad in (4, 0xffffffff):
            self.assertEqual(self.convert(mesh(indices=INDICES[:-1]+(bad,)))[0], -1)
        for data in (b"", mesh()[:-1], mesh()+b"x"):
            self.assertEqual(self.convert(data)[0], -1)
        self.assertEqual(self.convert(mesh(), points=2**64-1)[0], -1)
        self.assertEqual(self.convert(mesh(), count=2**64-1)[0], -1)

    @unittest.skipUnless(os.getenv("IFSEE_IFC_BACKEND") == "cuda", "CUDA is opt-in")
    def test_cuda(self):
        data = mesh()
        result = self.convert(data, gpu=True)
        if result[0] in (-2, 100):
            self.skipTest(f"No CUDA driver or device ({result[0]})")
        self.assertEqual(result[0], 0)
        self.assertEqual(result, self.convert(data))
        self.assertEqual(self.convert(data, gpu=True), result)  # Reuse the context.
        self.assertEqual(self.convert(mesh(math.nan), gpu=True)[0], -1)
        self.assertEqual(self.convert(mesh(indices=INDICES[:-1]+(4,)), gpu=True)[0], -1)
