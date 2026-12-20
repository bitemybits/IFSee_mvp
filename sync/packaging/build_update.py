"""Build the offline Windows service and Revit update, using only the standard library."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT/"packaging"/"update"
NAME = "IFSee-Sync-0.6.0-preview.1-Windows-Update"


def build(destination, bridge_dir, mesh_dll):
    files = {}
    for directory, extensions in (("ifsee",{".py"}), ("web",{".html",".css",".js"})):
        for source in sorted((ROOT/directory).iterdir()):
            if source.is_file() and source.suffix in extensions:
                files[source.relative_to(ROOT).as_posix()] = source.read_bytes()
    files["ifsee/ifsee_mesh.dll"] = mesh_dll.read_bytes()
    for year in ("2025", "2026"):
        files[f"bridge/{year}/IFSee.Sync.dll"] = (bridge_dir/year/"IFSee.Sync.dll").read_bytes()
    for name, data in files.items():
        if name.endswith(".dll"):
            offset = int.from_bytes(data[60:64], "little")
            if data[:2] != b"MZ" or data[offset:offset+6] != b"PE\0\0\x64\x86":
                raise ValueError(f"Missing Windows x64 binary for {name}")
    manifest = {k: hashlib.sha256(data).hexdigest() for k,data in files.items()}
    destination.mkdir(parents=True,exist_ok=True)
    final = destination/(NAME+".zip")
    with tempfile.TemporaryDirectory(dir=destination) as temp:
        tmp = Path(temp)/final.name
        with ZipFile(tmp, "w", ZIP_DEFLATED, compresslevel=9) as archive:
            for f in ["Update.cmd","Rollback.cmd","update.py","README.txt"]:
                data = (TOOLS/f).read_bytes()
                if f.endswith((".txt",".cmd")):
                    data = data.replace(b"\r\n",b"\n").replace(b"\n",b"\r\n")
                archive.writestr(NAME+"/"+f, data)
            for path, data in files.items():
                archive.writestr(NAME+"/payload/"+path, data)
            archive.writestr(NAME+"/manifest.json", json.dumps(manifest, indent=2)+"\n")
        with ZipFile(tmp) as check:
            if check.testzip() is not None:
                raise ValueError("Archive verification failed")
        tmp.replace(final)
    return final


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT/"artifacts")
    parser.add_argument("--bridge-dir", type=Path, required=True, help="Parent of 2025 and 2026 builds")
    parser.add_argument("--mesh-dll", type=Path, required=True, help="Windows x64 ifsee_mesh.dll")
    args = parser.parse_args()
    print(build(args.output_dir, args.bridge_dir, args.mesh_dll))
