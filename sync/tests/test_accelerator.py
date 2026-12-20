"""The experiment must never change the default or trust partial output."""
from contextlib import closing
import ctypes as c
import os
from tempfile import TemporaryFile
import unittest
from unittest.mock import patch

from ifsee.accelerator import MeshConverter
from ifsee.capture import digest
from ifsee.mesh import pack
from ifsee.native import MeshInputs, faces

SHAPE = dict(vertices=[0.,0.,0., 1.,0.,0., 0.,1.,0.], indices=[0,2,1])
MESH = pack(SHAPE)


class AcceleratorTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, IFSEE_IFC_BACKEND="cuda", IFSEE_CUDA_MIN_BYTES="0")
        env.start()
        self.addCleanup(env.stop)
        lib = patch("ifsee.accelerator._library")
        self.load = lib.start()
        self.addCleanup(lib.stop)

    def test_no_library_on_cpu_small_or_empty(self):
        for backend, minimum in (("cuda", "10000"), ("cpu", "0"), ("unknown", "0")):
            with patch.dict(os.environ, IFSEE_IFC_BACKEND=backend, IFSEE_CUDA_MIN_BYTES=minimum):
                with closing(MeshConverter()) as converter:
                    self.assertEqual(converter.prepare(MESH), (SHAPE, None))
        MeshConverter().close()
        self.load.assert_not_called()

    def test_missing_companion_disables_once(self):
        self.load.side_effect = OSError()
        with closing(MeshConverter()) as converter:
            for _ in range(2):
                self.assertEqual(converter.prepare(MESH), (SHAPE, None))
            self.assertEqual(converter.stats["cpu"], 2)
            self.assertTrue(converter.stats["fallback"])
        self.load.assert_called_once()

    def test_partial_result_overwritten_and_no_gpu_retry(self):
        calls = []
        def convert(data, length, points, address, count, gpu):
            calls.append(gpu)
            out = (c.c_uint32 * count).from_address(address)
            out[:] = (99,99,99) if gpu else (1,3,2)
            return 792 if gpu else 0
        self.load.return_value.ifsee_convert_ifm1.side_effect = convert
        with closing(MeshConverter()) as converter:
            for _ in range(2):
                shape, indices = converter.prepare(MESH)
                self.assertEqual((shape, list(indices)), (SHAPE, [1,3,2]))
            self.assertEqual(calls, [True, False, False])
            self.assertEqual(converter.stats["cpp"], 2)
            self.assertEqual(converter.stats["cuda"], 0)
        self.load.return_value.ifsee_cuda_close.assert_called_once()

    def test_invalid_mesh_rejected_without_fallback(self):
        convert = self.load.return_value.ifsee_convert_ifm1
        convert.return_value = -1
        with closing(MeshConverter()) as converter:
            with self.assertRaises(ValueError):
                converter.prepare(MESH[:-1]+b"X")
            convert.assert_not_called()
            with self.assertRaises(ValueError):
                converter.prepare(MESH)
            convert.assert_called_once()

    def test_shared_geometry_converted_once_after_source_check(self):
        def convert(data, length, points, address, count, gpu):
            (c.c_uint32 * count).from_address(address)[:] = (1,3,2)
            return 0
        self.load.return_value.ifsee_convert_ifm1.side_effect = convert
        with TemporaryFile() as file:
            file.write(MESH)
            file.flush()
            meshes = MeshInputs(file)
            with closing(meshes.converter) as converter:
                key = digest(SHAPE)
                row = dict(item=dict(shape=key), meshRef=key, meshOffset=0, meshLength=len(MESH))
                self.assertEqual(faces(meshes.load(row)), [(1,3,2)])
                self.assertIsNone(meshes.load(row, reused=True))
                self.assertEqual(converter.stats["cuda"], 1)
                with self.assertRaisesRegex(ValueError, "Impronta"):
                    meshes.load(dict(row, item=dict(shape="bad"), meshRef="bad"))
