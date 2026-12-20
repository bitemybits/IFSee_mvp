# IFSee Sync · Capture Fix2

> Historical instructions for the original 0.4.0 package only. For the current bridge use the [Sync installation guide](README.md) and [incremental capture instructions](bridge/README.md#acquisizione-incrementale).

This update is for an existing IFSee Sync 0.4.0-preview.1 installation on Windows x64 with Revit 2025 or 2026. It replaces the per-user Revit bridge and its manifest. The local service stays on 0.4.0-preview.1. Your database, queue, settings and separate IFSee ribbon commands stay in place.

If you cloned the repository, [build the DLL for each installed Revit version](README.md#installazione-dai-sorgenti-github) before running the scripts below. Work from the `sync` directory. The zip instructions apply to the prebuilt repair package.

## Test a capture

1. Close every Revit window. Extract the entire ZIP to a new local folder.
2. Double-click **Ripara.cmd** as the same Windows user who runs Revit. Wait for registration to finish. Leave the local server running if a console opens.
3. Open a disposable sample project in Revit. Choose **Add-Ins → External Tools → IFSee Sync**. In Italian use **Moduli aggiuntivi → Strumenti esterni → IFSee Sync**.
4. If a dialog lists capture omissions, choose **Cancel** for the first diagnostic run. The log survives cancellation. Only accept an incomplete version for a deliberate test. Omitted objects could look like deletions in version comparisons.
5. Run **Check.cmd** from the extracted folder. It compares each registered per-user DLL with the package and selects the newest log in Explorer. Check the time on the log. A year without an installed copy of Revit can be ignored.

For a successful run, confirm a new export in the dashboard at http://127.0.0.1:8741/ and inspect warnings and linked model counts. QUEUED means the bridge handed the snapshot to the local service. Database import and IFC generation are separate steps. Closed worksets and unloaded links still limit coverage.

## Diagnostics

Each capture attempts to create one file under `%LOCALAPPDATA%\IFSee\Sync\diagnostics`. The first 16 omission traces and 16 optional metadata errors are retained per run, alongside any fatal exception. A path like host/27/43 identifies the chain of Revit link instance IDs. Look up the reported element in that source document. The log records no mesh payload. Exception text can include local paths or project details. Review it before sharing. No log is sent automatically.

For help with local Codex, open this extracted folder there and ask it to read CODEX.md and diagnose the latest capture. The package includes the matching bridge source and simulated tests. Keep the ZIP for reference. To restore the earlier bridge, close Revit and run Ripara.cmd from the earlier Fix1 package.

## Verification and limits

A simulated missing material color reproduced a null reference in Fix1. Fix2 guards missing optional metadata, retries invalid solid tessellation per face, and logs individual capture failures. An unexpected skipped element or failed link resolution requires approval before a nonempty snapshot can be queued. A model with zero usable geometry fails.

Both builds compiled using Revit 2025 and 2026 API reference assemblies. On Linux, 37 simulated .NET assertions, seven local pipeline tests with RocksDB and IfcOpenShell, and a PowerShell registration test in an isolated profile passed. Live confirmation in Revit on Windows is still pending.
