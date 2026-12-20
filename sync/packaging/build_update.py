"""Build the small application-only Windows ZIP, using only the standard library."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT/"packaging"/"update"
NAME = "IFSee-Sync-0.4.1-preview.1-Windows-Update"


def build(destination):
    files = {}
    for directory, extensions in (("ifsee",{".py"}), ("web",{".html",".css",".js"})):
        for source in sorted((ROOT/directory).iterdir()):
            if source.is_file() and source.suffix in extensions:
                files[source.relative_to(ROOT).as_posix()] = source.read_bytes()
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
    print(build(parser.parse_args().output_dir))
