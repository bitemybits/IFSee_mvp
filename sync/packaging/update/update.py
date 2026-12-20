"""Offline app and registered Revit bridge update. Never open a project or a live database."""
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
from xml.etree import ElementTree

PREVIOUS = ("0.4.0-preview.1", "0.4.1-preview.1", "0.5.0-preview.1", "0.6.0-preview.1")
NEW = "0.6.1-preview.1"
BACKUP = "before-" + NEW
BRIDGES = {year: f"bridge/{year}/IFSee.Sync.dll" for year in ("2025", "2026")}
MESH = "ifsee/ifsee_mesh.dll"
CONVERT = "ifsee/ifsee_convert.dll"
RIBBON = "bridge/IFSee.Sync.Ribbon.addin"
VIEWER = "web/thatopen"
RIBBON_ID = "AE80E391-7911-4177-82A4-A4A9460C3B09"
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
$all = Get-Process
if ($all | Where-Object { $_.ProcessName -eq 'Revit' }) { exit 43 }
$other = @($all | Where-Object {
    $_.Id -ne $self.Id -and $_.ProcessName -in 'python','pythonw' -and
    $_.Path -and $_.Path.StartsWith($dir, [StringComparison]::OrdinalIgnoreCase)
})
if ($other.Count) { exit 42 }
exit 0
"""
    proc = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", command],
                          env=dict(os.environ, IFSEE_UPDATE_PID=str(os.getpid())), timeout=30)
    require(proc.returncode != 43, "Close all Revit sessions before updating or rolling back.")
    require(proc.returncode != 42, "IFSee is running. Finish all work and stop Sync and Demo with Ctrl+C.")
    require(proc.returncode == 0, "Could not confirm that IFSee is idle. Check Windows PowerShell.")


def check_conversions(root):
    # A 0.4 worker cannot resume a 0.5 job or publish an unverified snapshot.
    # Only Sync removes this marker. Propagate I/O errors and leave all data intact.
    for directory in (root/"data", root/"demo"/"data"):
        marker = directory/"ifc-pending"
        try:
            marker.lstat()
        except FileNotFoundError:
            continue
        raise RuntimeError(
            f"IFC conversions pending in {directory}. Start Sync or Demo, "
            "retry failed conversions and wait for all revisions to be ready before updating or rolling back.")


def check_folder(folder, *accepted, recovering_live=False):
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
    if version != PREVIOUS[0]:
        require(all((folder/"ifsee"/f).is_file() for f in ("fields.py", "progress.py")),
                f"Incomplete app in {folder}")
    if version in (*PREVIOUS[2:], NEW):
        require(all((folder/"ifsee"/f).is_file() for f in ("mesh.py", "mapping.py", "background.py")),
                f"Incomplete app in {folder}")
    if version == NEW:
        require((folder/"ifsee/accelerator.py").is_file(), "Incomplete app. Missing IFC converter.")
        # Only the outgoing app may have lost optional assets to quarantine.
        if not recovering_live:
            require((folder/MESH).is_file() and (folder/CONVERT).is_file(),
                    "Incomplete app. Missing native mesh libraries.")
            require((folder/VIEWER/"viewer.js").is_file() and any((folder/VIEWER).glob("*.txt")),
                    "Incomplete app. Missing offline viewer or license notices.")
    return version


def addins(year):
    return Path(os.environ["APPDATA"])/"Autodesk"/"Revit"/"Addins"/year


def entry(manifest, kind, guid, cls):
    document = ElementTree.parse(manifest)
    entries = document.findall("AddIn")
    require(document.getroot().tag == "RevitAddIns" and len(entries) == 1
            and entries[0].get("Type") == kind
            and all(len(entries[0].findall(k)) == 1 for k in ("AddInId", "FullClassName", "Assembly"))
            and entries[0].findtext("AddInId", "").strip().upper() == guid
            and entries[0].findtext("FullClassName") == "IFSee.Sync." + cls,
            f"Unexpected IFSee Sync manifest {manifest}")
    return document


def registered(root):
    # Never create a registration or write to a path supplied by a manifest.
    enabled = []
    for year, name in BRIDGES.items():
        manifest = addins(year)/"IFSee.Sync.addin"
        if not manifest.exists():
            continue
        command = entry(manifest, "Command", "C66AA3EC-42C0-4225-8FC3-09443113BDD8", "CaptureCommand")
        target = root/name
        require(Path(command.findtext("AddIn/Assembly", "").strip()) == target
                and target.is_file() and target.resolve() == root.resolve()/name,
                f"Unexpected IFSee Sync registration for Revit {year}. Check {manifest}")
        enabled.append(name)
    return enabled


def same_ribbon(actual, expected):
    # Ripara can reserialize the XML with a different declaration, BOM or
    # indentation. Keep every node, attribute, value and the original order.
    def canonical(data):
        return ElementTree.canonicalize(data, strip_text=True, with_comments=True)
    try:
        return b"<!DOCTYPE" not in actual.replace(b"\x00", b"") and canonical(actual) == canonical(expected)
    except (ElementTree.ParseError, ValueError, LookupError):
        return False


def ribbon_changes(root, stage, bridges, rollback):
    # The companion is new in 0.6.1. Never take over another registration.
    doc = entry(stage/RIBBON, "Application", RIBBON_ID, "Ribbon")
    changes = []
    for name in bridges:
        year = Path(name).parent.name
        target = addins(year)/Path(RIBBON).name
        doc.find("AddIn/Assembly").text = str(root/name)
        data = ElementTree.tostring(doc.getroot(), encoding="utf-8", xml_declaration=True)
        require(not target.is_symlink() and not target.is_junction(), f"Linked manifest {target}")
        if rollback:
            if target.exists():
                actual = target.read_bytes()
                require(same_ribbon(actual, data), f"Ribbon registration changed. Review {target}")
                # Preserve the exact bytes for the final race check and undo.
                changes.append((target, actual, None))
        else:
            require(not target.exists(), f"Existing ribbon registration. Review {target}")
            changes.append((target, None, data))
    return changes


def ribbon_write(target, old, new):
    if new is None:
        require(not target.is_symlink() and target.read_bytes() == old,
                f"Ribbon registration changed. Review {target}")
        target.unlink()
        return
    # APPDATA may be on another volume. Publish from the same directory.
    tmp = target.with_suffix("." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_bytes(new)
        if os.name == "nt":
            tmp.rename(target)  # Windows rename fails if the target already exists.
        else:
            os.link(tmp, target)  # Same no-overwrite guarantee in portable tests.
    finally:
        tmp.unlink(missing_ok=True)


def stage_app(live, package, stage, bridges):
    payload = package/"payload"
    check_folder(payload, NEW)
    manifest = json.loads((package/"manifest.json").read_text(encoding="utf-8-sig"))
    paths = {p.relative_to(payload).as_posix(): p for p in payload.rglob("*") if p.is_file()}
    require(isinstance(manifest, dict) and paths.keys() == manifest.keys()
            and {RIBBON, *BRIDGES.values()} <= paths.keys(), "Incomplete update package.")
    shutil.copytree(live, stage/"app", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name, src in paths.items():
        bridge = name in BRIDGES.values()
        require(bridge or name in (RIBBON, MESH, CONVERT) or
                (src.parent == payload/VIEWER and src.suffix in {".js", ".mjs", ".wasm", ".txt"}) or
                (src.parent == payload/"ifsee" and src.suffix == ".py") or
                (src.parent == payload/"web" and src.suffix in {".css", ".js", ".html"}),
                f"Unexpected package file {name}")
        data = src.read_bytes()
        require(data and hashlib.sha256(data).hexdigest() == manifest[name], f"Damaged update file {name}")
        if src.suffix == ".py":
            compile(data, name, "exec")
        if bridge and name not in bridges:
            continue
        dest = stage/name if bridge or name == RIBBON else stage/"app"/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    check_folder(stage/"app", NEW)


def hashes(directory):
    return {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in directory.rglob("*") if p.is_file()}


def archive(root, target, tmp, bridges):
    require(not target.exists(), f"A backup already exists at {target}. Keep it for rollback.")
    saved = tmp/"saved"
    shutil.copytree(root/"app", saved/"app")
    (saved/"bridge").mkdir()
    shutil.copy2(tmp/"incoming"/RIBBON, saved/RIBBON)
    for name in bridges:
        (saved/name).parent.mkdir(parents=True)
        shutil.copy2(root/name, saved/name)
    (saved/"manifest.json").write_text(json.dumps(hashes(saved)), encoding="utf-8")
    saved.rename(target)


def restore(backup, stage, bridges):
    version = check_folder(backup/"app", *PREVIOUS)
    expected = json.loads((backup/"manifest.json").read_text(encoding="utf-8"))
    actual = hashes(backup)
    actual.pop("manifest.json")
    require(actual == expected, "Damaged backup. No files were replaced.")
    require({k for k in actual if k != RIBBON and not k.startswith("app/")} == set(bridges),
            "Revit registrations have changed since the update. Check the installed add-ins.")
    shutil.copytree(backup, stage)
    return version


def activate(root, stage, saved, bridges, ribbons):
    # The app directory is the commit point. A process interruption leaves the
    # complete pre-update backup available even between two DLL replacements.
    live, old = root/"app", stage.parent/"old"
    changed, undo = [], []
    if live.exists():
        live.rename(old)
    try:
        for name in bridges:
            (stage/name).replace(root/name)
            changed.append(name)
        for path, previous, new in ribbons:
            ribbon_write(path, previous, new)
            undo.append((path, new, previous))
        (stage/"app").rename(live)
    except BaseException:
        for change in reversed(undo):
            ribbon_write(*change)
        if old.exists():
            for name in changed:
                shutil.copy2(saved/name, stage/name)
                (stage/name).replace(root/name)
            old.rename(live)
        raise


def apply(root, package, action):
    require(action in ("update", "rollback"), "Use Update.cmd or Rollback.cmd.")
    live, backup = root/"app", root/BACKUP
    check_idle(root)
    check_conversions(root)
    bridges = registered(root)
    with tempfile.TemporaryDirectory(dir=root, prefix="update-") as tmp:
        stage = Path(tmp)/"incoming"
        if action == "update":
            check_folder(live, *PREVIOUS)
            stage_app(live, package, stage, bridges)
            saved, version = backup, NEW
        else:
            version = restore(backup, stage, bridges)
            if live.exists():
                check_folder(live, NEW, version, recovering_live=True)
            saved = root/("after-" + NEW + "-" + uuid.uuid4().hex)
        check_idle(root)
        check_conversions(root)
        require(registered(root) == bridges, "Registration changed during update.")
        ribbons = ribbon_changes(root, stage, bridges, action == "rollback")
        if live.exists():
            archive(root, saved, Path(tmp), bridges)
        try:
            activate(root, stage, saved, bridges, ribbons)
        except BaseException:
            if action == "update" and live.exists() and not (Path(tmp)/"old").exists():
                backup.rename(root/("cancelled-" + NEW + "-" + uuid.uuid4().hex))
            raise
        if action == "rollback":
            backup.rename(root/("restored-" + NEW + "-" + uuid.uuid4().hex))
    years = ", ".join(name.split("/")[1] for name in bridges) or "none registered"
    print(f"Installed IFSee Sync {version}. Revit versions updated: {years}.")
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
