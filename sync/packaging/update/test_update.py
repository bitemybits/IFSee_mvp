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
    names = update.REQUIRED | ({'ifsee/fields.py', 'ifsee/progress.py'} if version == update.NEW else set())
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
        self.backup = self.root/update.BACKUP
        self.payload = self.package/'payload'
        fixture(self.live, update.OLD)
        fixture(self.payload, update.NEW)
        (self.payload/'ifsee/additional.py').write_bytes(b'# new module')
        self.manifest()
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
        self.enterContext(patch.dict(os.environ, {'SystemRoot':tmp.name}))

    def manifest(self):
        m = {k:hashlib.sha256(v).hexdigest() for k,v in files(self.payload).items()}
        (self.package/'manifest.json').write_text(json.dumps(m), encoding='utf-8')

    def untouched(self):
        return {k:v for k,v in files(self.root).items() if not k.startswith('app')}

    def apply(self, action='update'):
        update.apply(self.root, self.package, action)

    def test_install_rollback_and_reapply(self):
        self.apply()
        self.assertEqual(files(self.backup),self.original)
        self.assertEqual(files(self.live), self.original | files(self.payload))
        self.assertEqual(self.untouched(), self.rest)
        with self.assertRaises(RuntimeError): self.apply()
        self.apply('rollback')
        self.assertEqual(files(self.live), self.original)
        self.assertEqual(self.untouched(), self.rest)
        self.apply()
        self.assertEqual(files(self.live), self.original | files(self.payload))

    def test_busy_or_unknown_status(self):
        for code in (42,1,2):
            self.proc.return_value.returncode = code
            with self.assertRaises(RuntimeError): self.apply()
        self.assertEqual(files(self.live),self.original)
        self.assertFalse(self.backup.exists())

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
            if p.name=='app' and p.parent.name.startswith('update-'):
                raise PermissionError('file locked')
            return rename(p,q)
        with patch.object(Path,'rename', fail_stage), self.assertRaises(PermissionError):
            self.apply()
        self.assertEqual(files(self.live),self.original)
        self.assertFalse(self.backup.exists())

    def test_recover_interruption(self):
        self.live.rename(self.backup)
        self.apply('rollback')
        self.assertEqual(files(self.live),self.original)
        self.assertEqual(self.untouched(),self.rest)


if __name__=="__main__":
    unittest.main()
