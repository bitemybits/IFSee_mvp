"""Exercise the optional read-only benchmark with synthetic local responses."""
import io
import json
import struct
import unittest
from unittest.mock import call, patch
from zlib import crc32

from ifsee.mesh import binary_preview, pack
import trial_sample as trial


def response(data, status=200):
    body = io.BytesIO(data)
    body.status = status
    return body


def mesh(x=1, repeats=22000):
    return pack(dict(vertices=[0, 0, 0, x, 0, 0, 0, 1, 0], indices=[0, 1, 2] * repeats))


def preview(*meshes):
    rows = [dict(key=str(i), shape=str(i), origin=[0, 0, 0]) for i in range(len(meshes))]
    return b"".join(binary_preview(rows, lambda key: meshes[int(key)]))


class TrialSampleTests(unittest.TestCase):
    def setUp(self):
        conn = patch.object(trial, "HTTPConnection")
        self.factory = conn.start()
        self.addCleanup(conn.stop)
        self.conn = self.factory.return_value
        self.record = dict(id="a"*32, binaryPreview=True)

    def run_sample(self, *responses):
        self.conn.getresponse.side_effect = responses
        return list(trial.latest_meshes())

    def test_latest_unique_large_meshes(self):
        exports = [{}, dict(self.record, demo=True), self.record, dict(self.record, id="b"*32)]
        a, b = mesh(), mesh(2)
        data = preview(mesh(repeats=1), a, a, b)
        self.assertEqual(self.run_sample(response(json.dumps(dict(exports=exports)).encode()),
                                         response(data)), [a, b])
        self.assertEqual(self.factory.call_args_list, [call("127.0.0.1", 8741, timeout=15)] * 2)
        self.assertEqual(self.conn.request.call_args_list, [
            call("GET", "/api/exports"), call("GET", "/api/exports/"+"a"*32+"/preview.bin")])

    def test_caps_and_empty_sample(self):
        self.assertEqual(self.run_sample(response(b'{"exports":[]}')), [])
        a, b = mesh(), mesh(2)
        with patch.object(trial, "_SAMPLE", len(a)):
            self.assertEqual(list(trial._sample(io.BytesIO(preview(a, b)))), [a])
        with patch.object(trial, "_SCAN", 128):
            stream = io.BytesIO(preview(a))
            self.assertEqual(list(trial._sample(stream)), [])
            self.assertLessEqual(stream.tell(), 128)
        with patch.object(trial, "_MIN_MESH", 1):
            many = [mesh(i, 1) for i in range(1, 35)]
            self.assertEqual(list(trial._sample(io.BytesIO(preview(*many)))), many[:32])

    def test_bad_responses_do_not_expose_details_or_redirect(self):
        bad_id = json.dumps(dict(exports=[dict(self.record, id="/private")])).encode()
        for value in [response(b"private", 302), response(bad_id), OSError("private")]:
            with self.assertRaises(RuntimeError) as error:
                self.run_sample(value)
            self.assertNotIn("private", str(error.exception))
        self.assertEqual(self.conn.request.call_args_list, [call("GET", "/api/exports")] * 3)

    def test_truncation_and_invalid_geometry(self):
        data = bytearray(mesh())
        valid = preview(data)
        struct.pack_into("<I", data, len(data)-4, 3)  # Invalid vertex with a valid CRC.
        struct.pack_into("<I", data, 12, crc32(data[16:]))
        summary = json.dumps(dict(exports=[self.record])).encode()
        for bad in [b"", valid[:-10], valid[:-1], valid+b"x", preview(data)]:
            with self.assertRaises(RuntimeError):
                self.run_sample(response(summary), response(bad))
