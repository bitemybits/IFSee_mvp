"""Package just the optional IFC comparison and two Windows x64 libraries."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
NAME = "IFSee-CUDA-Trial-0.6.0-Windows-x64"


def build(dll_dir, output):
    files = ["Compare.cmd", "Compare-Latest.cmd", "compare_cuda.py", "trial_sample.py", "CUDA.md"]
    files += [f"ifsee/{name}.py" for name in
              ("__init__", "accelerator", "capture", "mesh", "fields", "mapping", "native")]
    entries = {name:(ROOT/name).read_bytes() for name in files}
    for lib in ("ifsee_mesh.dll", "ifsee_convert.dll"):
        data = (dll_dir/lib).read_bytes()
        pos = int.from_bytes(data[60:64], "little")
        if data[:2] != b"MZ" or data[pos:pos+6] != b"PE\0\0\x64\x86":
            raise ValueError(f"Expected Windows x64 binary for {lib}")
        entries["ifsee/"+lib] = data
    output.mkdir(parents=True, exist_ok=True)
    path = output/(NAME+".zip")
    with ZipFile(path, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in entries.items():
            if name.endswith(".cmd"):
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            archive.writestr(NAME+"/"+name, data)
    with ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError("Archive verification failed")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dll-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=ROOT/"artifacts")
    args = parser.parse_args()
    print(build(args.dll_dir, args.output_dir))
