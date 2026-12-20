"""Install preflight. Only use the fresh staging area, never real project data."""
from __future__ import annotations

import gc
import importlib.util
from pathlib import Path
import sys
import tempfile

import ifcopenshell as ifc
import ifcopenshell.validate
from rocksdict import Options, Rdict

from ifsee.native import VERSION, new_store


def check_runtime(stage: Path) -> None:
    if ifc.version != VERSION or not importlib.util.find_spec('ifsee.__main__'):
        raise RuntimeError('Versione di IfcOpenShell errata o pacchetto IFSee incompleto')
    with tempfile.TemporaryDirectory(prefix='probe-', dir=stage) as temp:
        root = Path(temp)
        db = Rdict(str(root / 'index'), Options(raw_mode=True))
        try:
            db[b'probe'] = b'IFSee'
            if db.get(b'probe') != b'IFSee':
                raise RuntimeError('Lettura RocksDB fallita')
        finally:
            db.close()
        dbpath = root / 'sample.rdb'
        model = new_store(dbpath)
        model.create_entity('IfcCartesianPoint', (1.0, 2.0, 3.0))
        del model
        gc.collect()
        model = ifc.open(dbpath, readonly=True)
        model.write(root / 'sample.ifc')
        del model
        gc.collect()
        exported = ifc.open(root / 'sample.ifc', readonly=True)
        if tuple(exported.by_type('IfcCartesianPoint')[0].Coordinates) != (1.0, 2.0, 3.0):
            raise RuntimeError('Lettura coordinate IFC fallita')
        del exported
        gc.collect()
    print('RocksDB, creazione nativa IFC4, riapertura e scrittura STEP OK')


if __name__ == '__main__':
    check_runtime(Path(sys.argv[1]))
