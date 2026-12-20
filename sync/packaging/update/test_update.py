"""Exercise the updater against a temporary installation, never LOCALAPPDATA."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import update


def files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


def fixture(folder, version):
    names = set(update.REQUIRED)
    if version != update.PREVIOUS[0]:
        names.update({'ifsee/fields.py', 'ifsee/progress.py'})
    if version in (update.PREVIOUS[2], update.NEW):
        names.update({'ifsee/mesh.py', 'ifsee/mapping.py', 'ifsee/background.py'})
    if version == update.NEW:
        names.update([update.MESH, *update.BRIDGES.values()])
    for name in names:
        p = folder/name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f'# {name} {version}', encoding='utf-8')
    (folder/'ifsee/__init__.py').write_text(f'__version__ = "{version}"', encoding='utf-8')


class UpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/'Local App Data'/'IFSee'/'Sync'
        self.package = Path(tmp.name)/'Extracted'
        self.live = self.root/'app'
        self.backup = self.root/update.BACKUP/'app'
        self.roaming = Path(tmp.name)/"Roaming"
        self.payload = self.package/'payload'
        fixture(self.live, "0.4.0-preview.1")
        fixture(self.payload, update.NEW)
        (self.payload/'ifsee/additional.py').write_bytes(b'# new module')
        self.manifest()
        self.new_app = {k:v for k,v in files(self.payload).items() if not k.startswith("bridge/")}
        for name in ['app/profile.json', 'app/licenses/NOTICE', 'profile.json', 'start.cmd',
                     'inbox/abc.failed/meta.json', 'data/catalog.rocks/LOCK', 'runtime/python.exe',
                     'data/models/001/index.json', 'demo/data/demo', 'bridge/addin.dll']:
            p = self.root/name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(os.urandom(22))
        self.original = files(self.live)
        self.rest = self.untouched()
        self.proc = self.enterContext(patch.object(update.subprocess, "run"))
        self.proc.return_value.returncode = 0
        self.enterContext(patch.dict(os.environ, {'SystemRoot':tmp.name, 'APPDATA':str(self.roaming)}))

    def manifest(self):
        m = {k:hashlib.sha256(v).hexdigest() for k,v in files(self.payload).items()}
        (self.package/'manifest.json').write_text(json.dumps(m), encoding='utf-8')

    def untouched(self):
        return {k:v for k,v in files(self.root).items() if not k.startswith(('app', 'before-', 'after-', 'restored-', 'cancelled-'))}

    def apply(self, action='update'):
        update.apply(self.root, self.package, action)

    def register(self, year):
        path = self.root/update.BRIDGES[year]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"original"+year.encode())
        manifest = self.roaming/'Autodesk/Revit/Addins'/year/'IFSee.Sync.addin'
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(f"""<RevitAddIns><AddIn Type="Command">
            <AddInId>C66AA3EC-42C0-4225-8FC3-09443113BDD8</AddInId>
            <FullClassName>IFSee.Sync.CaptureCommand</FullClassName>
            <Assembly>{path}</Assembly></AddIn></RevitAddIns>""", encoding="utf8")
        return manifest

    def test_upgrade_050_registered_only(self):
        fixture(self.live, "0.5.0-preview.1")
        first = self.register('2025')
        self.register('2026').unlink()  # An unregistered DLL is outside the update.
        original = files(self.live)
        rest = self.untouched()
        reg = first.read_bytes()
        target = update.BRIDGES['2025']
        self.apply()
        self.assertEqual(files(self.live), original | self.new_app)
        self.assertEqual(self.untouched(), rest | {target:(self.payload/target).read_bytes()})
        self.assertEqual(first.read_bytes(),reg)
        self.apply('rollback')
        self.assertEqual(files(self.live), original)
        self.assertEqual(self.untouched(), rest)
        self.assertEqual(first.read_bytes(),reg)

    def test_reject_unexpected_registration(self):
        first = self.register('2025')
        first.write_text(first.read_text().replace("CaptureCommand", "OtherCommand"))
        before = files(self.root)
        with self.assertRaisesRegex(RuntimeError, "Unexpected IFSee Sync"):
            self.apply()
        self.assertEqual(before, files(self.root))

    def test_missing_or_corrupt_bridge(self):
        name = update.BRIDGES['2026']
        (self.payload/name).write_bytes(b"damaged")
        with self.assertRaisesRegex(RuntimeError, "Damaged update"):
            self.apply()
        (self.payload/name).unlink()
        self.manifest()
        with self.assertRaisesRegex(RuntimeError, "Incomplete update"):
            self.apply()
        self.assertEqual(files(self.live), self.original)

    def test_second_dll_locked_undoes_first_on_update_and_rollback(self):
        for year in update.BRIDGES:
            self.register(year)
        replace = Path.replace
        def locked(p, q):
            if p.parent.name == "2026":
                raise PermissionError("DLL locked")
            return replace(p,q)
        for action in ("update","rollback"):
            app, rest = files(self.live), self.untouched()
            with patch.object(Path,"replace",locked), self.assertRaises(PermissionError):
                self.apply(action)
            self.assertEqual(files(self.live),app)
            self.assertEqual(self.untouched(),rest)
            self.apply(action)
        self.assertEqual(files(self.live),self.original)

    def test_corrupt_backup_or_changed_registration_prevents_rollback(self):
        registration = self.register('2026')
        self.apply()
        original = registration.read_bytes()
        registration.unlink()
        with self.assertRaisesRegex(RuntimeError,"registrations have changed"):
            self.apply('rollback')
        registration.write_bytes(original)
        (self.backup.parent/update.BRIDGES["2026"]).write_bytes(b"corrupt")
        installed = files(self.root)
        with self.assertRaisesRegex(RuntimeError,"Damaged backup"):
            self.apply('rollback')
        self.assertEqual(files(self.root), installed)

    def test_rollback_after_interrupted_bridge_swap(self):
        for year in update.BRIDGES:
            self.register(year)
        rest = self.untouched()
        self.apply()
        self.live.rename(self.package.parent/"interrupted")
        (self.root/update.BRIDGES['2026']).write_bytes(rest[update.BRIDGES['2026']])
        self.apply('rollback')
        self.assertEqual(files(self.live), self.original)
        self.assertEqual(self.untouched(),rest)

    def test_install_rollback_and_reapply(self):
        self.apply()
        self.assertEqual(files(self.backup),self.original)
        self.assertEqual(files(self.live), self.original | self.new_app)
        self.assertEqual(self.untouched(), self.rest)
        with self.assertRaises(RuntimeError): self.apply()
        self.apply('rollback')
        self.assertEqual(files(self.live), self.original)
        self.assertEqual(self.untouched(), self.rest)
        self.apply()
        self.assertEqual(files(self.live), self.original | self.new_app)

    def test_busy_or_unknown_status(self):
        for code in (42,43,1,2):
            self.proc.return_value.returncode = code
            with self.assertRaises(RuntimeError): self.apply()
        self.assertEqual(files(self.live),self.original)
        self.assertFalse(self.backup.exists())

    def test_update_from_progress_release_preserves_earlier_backup(self):
        fixture(self.live, "0.4.1-preview.1")
        old_backup = self.root/"app-before-0.4.1-preview.1"
        fixture(old_backup, "0.4.0-preview.1")
        previous = files(self.live)
        oldest = files(old_backup)
        self.apply()
        self.assertEqual(files(self.backup), previous)
        self.assertEqual(files(self.live), previous | self.new_app)
        self.apply('rollback')
        self.assertEqual(files(self.live), previous)
        self.assertEqual(files(old_backup), oldest)
        self.assertEqual(self.untouched(), self.rest)

    def test_unsupported_release_is_left_untouched(self):
        fixture(self.live, "0.5.1-preview.1")
        original = files(self.live)
        with self.assertRaisesRegex(RuntimeError, "Expected Sync"):
            self.apply()
        self.assertEqual(files(self.live), original)
        self.assertFalse(self.backup.exists())

    def test_new_modules_are_required_even_with_consistent_manifest(self):
        for name in ("progress.py", "fields.py", "mesh.py", "mapping.py", "background.py", "ifsee_mesh.dll"):
            with self.subTest(module=name):
                module = self.payload/"ifsee"/name
                before = module.read_bytes()
                module.unlink()
                self.manifest()
                with self.assertRaisesRegex(RuntimeError, "Incomplete app"):
                    self.apply()
                module.write_bytes(before)
        self.assertEqual(files(self.live), self.original)
        self.assertFalse(self.backup.exists())

    def test_rollback_blocked_until_background_work_finishes(self):
        self.apply()
        installed = files(self.live)
        for directory in (self.root/"data", self.root/"demo"/"data"):
            marker = directory/"ifc-pending"
            marker.write_bytes(b"")
            with self.assertRaisesRegex(RuntimeError, "IFC conversions pending"):
                self.apply('rollback')
            self.assertTrue(marker.is_file())
            self.assertEqual(files(self.backup), self.original)
            self.assertEqual(files(self.live), installed)
            marker.unlink()
        self.apply('rollback')
        self.assertEqual(files(self.live), self.original)

    def test_conversion_starts_during_rollback_preflight(self):
        self.apply()
        installed = files(self.live)
        marker = self.root/"data"/"ifc-pending"
        self.proc.reset_mock()
        def new_job(*args, **kwargs):
            if self.proc.call_count == 2:
                marker.touch()
            return type('Result',(),{'returncode':0})()
        self.proc.side_effect = new_job
        with self.assertRaisesRegex(RuntimeError, "IFC conversions pending"):
            self.apply('rollback')
        self.assertEqual(files(self.live), installed)
        self.assertEqual(files(self.backup), self.original)
        self.assertTrue(marker.is_file())

    def test_pending_marker_protects_recovery_path(self):
        self.apply()
        self.live.rename(self.package.parent/"interrupted")
        marker = self.root/"data"/"ifc-pending"
        marker.touch()
        with self.assertRaisesRegex(RuntimeError, "IFC conversions pending"):
            self.apply('rollback')
        self.assertFalse(self.live.exists())
        self.assertTrue(marker.is_file())
        self.assertEqual(files(self.backup), self.original)

    def test_pending(self):
        for name in ('abc.ready', 'abc.partial'):
            p=self.root/'inbox'/name
            p.mkdir()
            with self.assertRaisesRegex(RuntimeError, 'Capture pending'): self.apply()
            p.rmdir()
        self.assertEqual(files(self.live),self.original)
        self.assertFalse(self.backup.exists())

    def test_new_capture_after_staging(self):
        def start_capture(*args, **kw):
            (self.root/'inbox/new.ready').mkdir()
            return type('Result',(),{'returncode':0})()
        self.proc.side_effect = start_capture
        with self.assertRaisesRegex(RuntimeError, 'Capture pending'): self.apply()
        self.assertEqual(files(self.live),self.original)
        self.assertFalse(self.backup.exists())

    def test_bad_package(self):
        p=self.payload/'ifsee/native.py'
        p.write_bytes(b'def bad file')
        with self.assertRaisesRegex(RuntimeError,'Damaged update file'): self.apply()
        self.manifest()
        with self.assertRaises(SyntaxError): self.apply()
        p.unlink()
        with self.assertRaisesRegex(RuntimeError,'Incomplete app'): self.apply()
        self.assertEqual(files(self.live),self.original)
        self.assertFalse(self.backup.exists())

    def test_recover_rename_failure(self):
        rename=Path.rename
        def fail_stage(p, q):
            if p.name=='app' and p.parent.name=='incoming':
                raise PermissionError('file locked')
            return rename(p,q)
        with patch.object(Path,'rename', fail_stage), self.assertRaises(PermissionError):
            self.apply()
        self.assertEqual(files(self.live),self.original)
        self.assertFalse(self.backup.exists())

    def test_recover_interruption(self):
        self.apply()
        self.live.rename(self.package.parent/"interrupted")
        self.apply('rollback')
        self.assertEqual(files(self.live),self.original)
        self.assertEqual(self.untouched(),self.rest)


if __name__=="__main__":
    unittest.main()
