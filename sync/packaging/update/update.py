"""Offline application-only update. Never open a project or a live database."""
from __future__ import annotations

import ast
import hashlib
from itertools import chain
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

PREVIOUS = ("0.4.0-preview.1", "0.4.1-preview.1")
NEW = "0.5.0-preview.1"
BACKUP = "app-before-" + NEW
MODULES = "__init__ __main__ capture demo native quality server store".split()
WEB = "index.html app.js style.css screener.js screener.css viewer.js viewer.css".split()
REQUIRED = {"ifsee/" + f + ".py" for f in MODULES} | {"web/" + f for f in WEB}


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def check_idle(root):
    for inbox in [root/"inbox", root/"demo"/"inbox"]:
        if inbox.exists() and any(p.suffix.lower() in {".partial", ".ready"} for p in inbox.iterdir()):
            raise RuntimeError(f"Capture pending in {inbox}. Wait for Sync to finish. Keep the queue intact.")

    # Query processes by executable path, without relying on the default port.
    # Our own interpreter must be visible or this check has not worked.
    ps = Path(os.environ["SystemRoot"])/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
    command = r"""
$ErrorActionPreference = "Stop"
$self = Get-Process -Id ([int]$env:IFSEE_UPDATE_PID)
if (-not $self.Path) { exit 2 }
$dir = [IO.Path]::GetDirectoryName($self.Path) + '\'
$other = @(Get-Process | Where-Object {
    $_.Id -ne $self.Id -and $_.ProcessName -in 'python','pythonw' -and
    $_.Path -and $_.Path.StartsWith($dir, [StringComparison]::OrdinalIgnoreCase)
})
if ($other.Count) { exit 42 }
exit 0
"""
    proc = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", command],
                          env=dict(os.environ, IFSEE_UPDATE_PID=str(os.getpid())), timeout=30)
    require(proc.returncode != 42, "IFSee is running. Finish all work and stop Sync and Demo with Ctrl+C.")
    require(proc.returncode == 0, "Could not confirm that IFSee is idle. Check Windows PowerShell.")


def check_rollback(root):
    # A 0.4 worker cannot resume a 0.5 job or publish an unverified snapshot.
    # Only Sync removes this marker. Propagate I/O errors and leave all data intact.
    for directory in (root/"data", root/"demo"/"data"):
        marker = directory/"ifc-pending"
        try:
            marker.lstat()
        except FileNotFoundError:
            continue
        raise RuntimeError(
            f"IFC conversions pending in {directory}. Start Sync or Demo 0.5, "
            "retry failed conversions and wait for all revisions to be ready before rollback.")


def check_folder(folder, *accepted):
    require(folder.is_dir(), f"Missing folder {folder}")
    for p in chain([folder], folder.rglob("*")):
        require(not p.is_symlink() and not p.is_junction(), f"Unexpected linked path {p}")
    require(all((folder/f).is_file() for f in REQUIRED), f"Incomplete app in {folder}")
    tree = ast.parse((folder/"ifsee"/"__init__.py").read_bytes())
    versions = [ast.literal_eval(line.value) for line in tree.body
                if isinstance(line, ast.Assign) and any(isinstance(k, ast.Name) and
                k.id == "__version__" for k in line.targets)]
    require(len(versions) == 1 and versions[0] in accepted,
            f"Expected Sync {' or '.join(accepted)} in {folder}")
    version = versions[0]
    if version in (PREVIOUS[1], NEW):
        require(all((folder/"ifsee"/f).is_file() for f in ("fields.py", "progress.py")),
                f"Incomplete app in {folder}")
    if version == NEW:
        require(all((folder/"ifsee"/f).is_file() for f in ("mesh.py", "mapping.py", "background.py")),
                f"Incomplete app in {folder}")
    return version


def stage_app(live, package, stage):
    payload = package/"payload"
    check_folder(payload, NEW)
    manifest = json.loads((package/"manifest.json").read_text(encoding="utf-8-sig"))
    paths = {p.relative_to(payload).as_posix(): p for p in payload.rglob("*") if p.is_file()}
    require(isinstance(manifest, dict) and paths.keys() == manifest.keys(), "Incomplete update package.")
    shutil.copytree(live, stage, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name, src in paths.items():
        require((src.parent == payload/"ifsee" and src.suffix == ".py") or
                (src.parent == payload/"web" and src.suffix in {".css", ".js", ".html"}),
                f"Unexpected package file {name}")
        dest = stage/name
        shutil.copyfile(src, dest)
        data = dest.read_bytes()
        require(data and hashlib.sha256(data).hexdigest() == manifest[name], f"Damaged update file {name}")
        if src.suffix == ".py":
            compile(data, name, "exec")
    check_folder(stage, NEW)


def swap(live, incoming, save_as):
    require(not save_as.exists(), f"A backup already exists at {save_as}. Keep it for rollback.")
    live.rename(save_as)
    try:
        incoming.rename(live)
    except BaseException:
        if not live.exists():
            save_as.rename(live)
        raise


def apply(root, package, action):
    live, backup = root/"app", root/BACKUP
    check_idle(root)
    if action == "rollback":
        previous = check_folder(backup, *PREVIOUS)
        check_rollback(root)
        if live.exists():
            check_folder(live, NEW)
            saved = root/("app-after-" + NEW + "-" + uuid.uuid4().hex)
            check_idle(root)
            check_rollback(root)
            swap(live, backup, saved)
            print(f"Saved updated application in {saved}")
        else:
            # Recover from an interruption between the two directory renames.
            check_idle(root)
            check_rollback(root)
            backup.rename(live)
        print(f"Restored IFSee Sync {previous}")
    elif action == "update":
        check_folder(live, *PREVIOUS)
        with tempfile.TemporaryDirectory(dir=root, prefix="update-") as tmp:
            stage = Path(tmp)/"app"
            stage_app(live, package, stage)
            check_idle(root)
            swap(live, stage, backup)
        print(f"Installed IFSee Sync {NEW}. Original application in {backup}")
    else:
        raise ValueError("Use Update.cmd or Rollback.cmd.")
    print(f"To start the dashboard, open {root/'start.cmd'}")


def main():
    require(os.name == "nt" and sys.version_info[:2] == (3, 12),
            "Use IFSee's private Windows Python 3.12 via Update.cmd or Rollback.cmd.")
    import msvcrt
    root = Path(os.environ["LOCALAPPDATA"])/"IFSee"/"Sync"
    require(Path(sys.executable).samefile(root/"runtime"/"python.exe") and (root/"start.cmd").is_file(),
            "Missing IFSee Sync installation for this account.")
    package = Path(__file__).resolve().parent
    require(not package.is_relative_to(root.resolve()), "Extract the update outside the IFSee Sync folder.")
    # The main installer opens this same file with FileShare.None. Closing the
    # handle also releases the non-blocking byte lock between two updaters.
    with (root/".install.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        apply(root, package, sys.argv[1])


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"IFSee update stopped. {exc}", file=sys.stderr)
        sys.exit(1)
