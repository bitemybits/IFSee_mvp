# Runtime Windows

Il pacchetto offline contiene l'archivio ufficiale di CPython per Windows x64 e le wheel originali. I file e gli indirizzi di origine con impronte SHA-256 sono elencati in `win-runtime-lock.json`. L'installazione estrae le librerie separatamente dal codice IFSee. Le librerie native rimangono sostituibili. Prima di cambiare versione, ripetere le prove di scrittura e lettura IFC con una copia dei dati.

- [Python 3.12.10](https://www.python.org/downloads/release/python-31210/), con licenza in `runtime/LICENSE.txt`.
- [IfcOpenShell](https://github.com/IfcOpenShell/IfcOpenShell/tree/b5e509b223e1ab2c7eb4641211ea05209a2dfa3e) 0.9.0.post1, build b5e509b. Copyright Thomas Krijnen e collaboratori. Licenza LGPL-3.0-or-later. [Codice sorgente della build](https://github.com/IfcOpenShell/IfcOpenShell/archive/b5e509b223e1ab2c7eb4641211ea05209a2dfa3e.zip).
- [RocksDict](https://pypi.org/project/rocksdict/0.3.29/) 0.3.29, copyright Congyu, licenza MIT. Usa [RocksDB](https://github.com/facebook/rocksdb), copyright Meta Platforms e collaboratori.
- Gli avvisi di NumPy, Shapely, isodate, Lark, pyparsing, python-dateutil, typing-extensions e tzdata sono inclusi nelle rispettive wheel ed estratti in `runtime/Lib/site-packages`.

I testi delle licenze GNU LGPL versione 3, GNU GPL versione 3 e Apache 2.0 si trovano nella sottocartella `licenses`. Il componente Revit usa le API dell'installazione Revit locale. Il pacchetto non include RevitAPI.dll o RevitAPIUI.dll.
