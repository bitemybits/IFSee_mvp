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
NAME = "IFSee-Sync-0.6.1-preview.1-Windows-Update"


def build(destination, bridge_dir, mesh_dll, convert_dll, viewer_dir):
    files = {}
    for directory, extensions in (("ifsee",{".py"}), ("web",{".html",".css",".js"})):
        for source in sorted((ROOT/directory).iterdir()):
            if source.is_file() and source.suffix in extensions:
                files[source.relative_to(ROOT).as_posix()] = source.read_bytes()
    files["ifsee/ifsee_mesh.dll"] = mesh_dll.read_bytes()
    files["ifsee/ifsee_convert.dll"] = convert_dll.read_bytes()
    files["bridge/IFSee.Sync.Ribbon.addin"] = (ROOT/"bridge"/"IFSee.Sync.Ribbon.addin").read_bytes()
    for source in sorted(viewer_dir.iterdir()):
        if source.is_file() and source.suffix in {".js", ".mjs", ".wasm", ".txt"}:
            files["web/thatopen/" + source.name] = source.read_bytes()
    if not files.get("web/thatopen/viewer.js") or not any(
            k.startswith("web/thatopen/") and k.endswith(".txt") and v for k,v in files.items()):
        raise ValueError("Supply viewer.js and the offline viewer license notices in --viewer-dir")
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
            for f in ["Update.cmd","Rollback.cmd","update.py","README.txt","Check.cmd","Check.ps1"]:
                data = ((ROOT if f.startswith("Check.") else TOOLS)/f).read_bytes()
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
    parser.add_argument("--convert-dll", type=Path, required=True, help="Windows x64 ifsee_convert.dll")
    parser.add_argument("--viewer-dir", type=Path, required=True, help="Offline viewer.js and license notices")
    args = parser.parse_args()
    print(build(args.output_dir, args.bridge_dir, args.mesh_dll, args.convert_dll, args.viewer_dir))
