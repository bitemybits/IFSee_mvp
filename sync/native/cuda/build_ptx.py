"""Build the embedded CUDA kernel with NVIDIA NVRTC 11.8, without a GPU."""
import argparse
import ctypes as c
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("output", type=Path, help="Build directory")
parser.add_argument("--nvrtc", required=True, type=Path, help="Path to the NVRTC shared library")
args = parser.parse_args()
lib = c.CDLL(str(args.nvrtc.resolve()))
program = c.c_void_p()


def check(status):
    if status:
        lib.nvrtcGetErrorString.restype = c.c_char_p
        raise RuntimeError(lib.nvrtcGetErrorString(status).decode())


def read(size_fn, data_fn):
    n = c.c_size_t()
    check(size_fn(program, c.byref(n)))
    data = c.create_string_buffer(n.value)
    check(data_fn(program, data))
    return data.value.decode("ascii")


source = Path(__file__).with_name("convert.cu").read_bytes()
check(lib.nvrtcCreateProgram(c.byref(program), source, b"convert.cu", 0, None, None))
try:
    options = (c.c_char_p * 2)(b"--gpu-architecture=compute_60", b"--std=c++14")
    if lib.nvrtcCompileProgram(program, len(options), options):
        raise SystemExit(read(lib.nvrtcGetProgramLogSize, lib.nvrtcGetProgramLog))
    kernel = read(lib.nvrtcGetPTXSize, lib.nvrtcGetPTX)
finally:
    check(lib.nvrtcDestroyProgram(c.byref(program)))

if ".address_size 64" not in kernel or ".entry ifsee_convert(" not in kernel:
    raise SystemExit("Unexpected CUDA kernel or pointer width")
args.output.mkdir(parents=True, exist_ok=True)
(args.output / "convert.ptx").write_bytes(kernel.encode("ascii"))
(args.output / "convert_ptx.h").write_bytes(
    ('static const char kPtx[] = R"ptx(' + kernel + ')ptx";\n').encode("ascii"))
