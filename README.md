# IFSee

## IFSee Sync 0.6.1-preview.1 · Sync CUDA and That Open

The experimental branch adds **Add-Ins → IFSee → Sync** and **Sync CUDA** to Revit 2025 and 2026. The standard button keeps the CPU workflow. The second requests CUDA for eligible meshes in one IFC job. Revit still performs the capture. **Dettagli** reports actual backend counts, including fallback or reuse. [Compare CPU, C++ and CUDA](sync/CUDA.md) before deciding which command to use. There is no measured NVIDIA speedup yet.

Use the selector below the WebUI model to switch from IFSee to **That Open**. Both viewers use local geometry and support dark and light modes, selection, isolation and section planes. The That Open viewer also filters by level, category, family, type, instance, IFC class and captured parameters. The original single-file demo linked below shows the baseline viewer. Use the [source build instructions](sync/README.md) for the latest offline viewer.

[Offline demo](demo/IFSee-Demo.html) · [Setup and upgrade](sync/README.md) · [Revit bridge](sync/bridge/README.md) · [Test guide](sync/TEST.md)

The first sync captures the open project and its loaded links. Wait for the revision to appear in the dashboard, then run IFSee Sync again in the same Revit session. The command reads the current inventory and parameters each time. For eligible unchanged elements it skips the Revit geometry call, tessellation and transfer of vertices. **Dettagli** shows how many meshes were reused and extracted.

The bridge tracks edits, undo and redo between saves. It checks element and type versions, linked placements and host dependencies. A missing acknowledgment, reopening the project or an uncertain change can trigger fresh extraction. The service checks each geometry reference against the exact committed capture. For the validation procedure, see [testing an unchanged capture](sync/bridge/README.md#acquisizione-incrementale).

Open the preview and **Screener** during background IFC4 conversion. Compatible data changes can be applied without writing new meshes. Changes in membership or incompatible properties can still require rebuilding the IFC. The dashboard shows conversion progress, category mappings, parameter coverage and light and dark themes.

The offline Windows update supports 0.4.0-preview.1, 0.4.1-preview.1, 0.5.0-preview.1 and 0.6.0-preview.1. It updates the local service and existing per-user Sync add-ins for Revit 2025 and 2026. The new C++ validator runs in the IFC worker. Live testing with a real RVT on Windows is still needed.

Save the demo HTML file and open it locally in a modern browser. The Italian dashboard includes three synthetic revisions of Padiglione Léman. Try a section cut, locate missing properties with **Screener**, or download a revision as IFC4 and its issues as CSV. The standalone demo uses recorded data. Run the [local service](sync/) to see live progress.

## Original Revit exporter and SQLite checker

**Export IFC4 from a saved Revit model, then check what landed in the file.** This Windows developer preview runs on one PC. It compares mapped Revit values with the exported IFC in SQLite and checks an optional IDS with IfcTester. It uses no account, database service or telemetry.

> The add-in targets the .NET 8 builds of Revit 2025.0–2025.4 and 2026.0–2026.4. Live Revit export and recovery need workstation testing. Use a disposable standalone project for the first run.

## Try the checker without Revit

From the repository root with Python 3.12, run these commands in a virtual environment.

```sh
python -m pip install -r requirements.txt
python -m checker.main examples/pass
python -m checker.main examples/fail
```

Each sample contains an actual IFC4 file, a synthetic Revit capture in `request.json` and a small IDS. Open the generated `report.json` in the sample folder. The failing sample intentionally exits with code 1.

| Sample | Property checks | IDS | Exit |
| --- | --- | --- | --- |
| pass | 5 matches, including 200 mm vs 0.2 m | Pass | 0 |
| fail | 1 match and 4 issues | D-103 and D-104 fail | 1 |
| Missing or damaged inputs | Incomplete | May be incomplete | 2 |

In the failing file, D-103 inherits **EI60** from the type but has its own **EI30**. The occurrence wins. W-204 has no mapped width, P-12 carries the serial number only on the type, and D-104 has a blank Revit value. The report keeps both property levels, the effective value, identifiers, revision, rules and SHA-256 hashes.

## Install and try the add-in

1. Close Revit. Run the Windows preview installer `IFSeeSetup.exe` built below. It registers a per-user manifest and installs the checker alongside the add-in. An installed workstation needs no Python installation.
2. Open a **saved local RVT** containing doors. Give the door types fire ratings and save. Cloud, linked and workshared projects are excluded. IFSee never saves or synchronizes the project.
3. Select **Add-Ins → IFSee → Export & Verify**. The default mapping checks the door type's built-in fire rating against `Pset_DoorCommon.FireRating`. A project with no mapped elements remains unverified.
4. When the native export finishes, **Working folder** opens the uncompressed IFC. Local checks run separately. **Issues only** filters the table. **Stop checks** cancels verification and leaves the IFC available.
5. After a pass, select **Approve & save pair** and choose a parent folder on a local drive. IFSee rechecks the active revision and settings, verifies both copies and renames the staging folder to a new revision-stamped directory containing `model.ifc` and `report.json`. Earlier deliveries are untouched.

Close the review window to run another export. **Settings** accepts a custom JSON profile and an optional local IDS. Start with [profile.json](profile.json). The example requests show additional length and serial number rules. Use a built-in parameter ID, a shared parameter GUID or `name:Exact parameter name`. Set `source` to `type` or `instance` and `assignment` to `type`, `instance` or `either`. Text comparison is exact. For lengths, specify `mm`, `cm` or `m` and an inclusive tolerance in the same unit.

### If setup 0.1.0 could not read the add-in manifest

If Revit reports a missing `__ASSEMBLY__`, close the warning and exit Revit. If the old setup is still open, cancel it and let it roll back. Close Revit, extract the new ZIP to a fresh folder and run **IFSeeSetup.exe**. Check that the wizard shows **0.1.1** or newer. Use the same Windows account as Revit. The installer updates IFSee’s own registration in place. Leave your other add-ins, settings and job folders intact. If setup fails, the latest IFSee setup log in `%TEMP%` contains the registration path and error.

## Get the Windows package

Open [Windows preview](https://github.com/bitemybits/IFSee_mvp/actions/workflows/windows.yml), select a successful run and download **IFSeeSetup-windows-x64** under Artifacts. Extract the ZIP before running setup. The workflow tests installation, repeat registration, the installed checker and uninstall using simulated Revit versions on Windows. It keeps builds for 14 days. Use **Run workflow** on `main` for a fresh package.

## Build on Windows x64

Install the .NET 8 SDK, Python 3.12 x64 on PATH and Inno Setup 6.3 or newer on the build machine. Open PowerShell in this repository. Choose **one** command for the Revit API assemblies available on that machine.

```powershell
.\packaging\build.ps1 -Years 2025
.\packaging\build.ps1 -Years 2026
.\packaging\build.ps1  # both releases
```

For a nonstandard Revit installation add `-RevitDir 'D:\Autodesk\Revit 2025'` to the single-year command. Use `-Python` or `-Iscc` to select specific executables. The build downloads Python dependencies in a temporary environment, compiles the add-in, freezes the checker, runs both examples against it and produces `artifacts\IFSeeSetup.exe`. The installer is unsigned. Revit API DLLs are compile-time references only.

## Scope and safeguards

- Full-model IFC4 Reference View export runs on Revit's main thread in a rolled-back transaction. The first export blocks editing. Verification runs in a separate process without generating meshes.
- A verified baseline can be reused within the same open document session. Reuse requires the same path, save counter, revision GUID, RVT SHA-256, Revit build, identified exporter and export configuration. A failed integrity check or unknown exporter forces full export. Revit expectations are recaptured and checks rerun even if only the IDS changes.
- Verification covers the mapped source elements and the requested applicable IDS. Matching is one-to-one by Revit export GUID. Missing objects and ambiguous mappings block approval. The checker screens STEP records and validates IFC attributes and cardinalities. Full EXPRESS rules, geometric equivalence and certification are outside this preview.
- Jobs remain under `%LOCALAPPDATA%\BIMTHISWAY\IFSee\jobs`. Each has a working IFC, request, optional IDS, SQLite index and report when complete. These may include sensitive project data and local paths. Delete old job folders manually after closing Revit. Keep approved pairs elsewhere.
- Background Revit workers, selective export/merge, remote processing and shared databases are deferred. No fresh-export speed improvement has been measured.

## Verify a build

```sh
python -m unittest discover -s tests -v
dotnet run --project tests/delivery -c Release
```

On a test workstation, export twice, confirm matching file hashes and inspect `mode` and `timings` in both reports. Change only the IDS, save a new revision during a check, stop the checker, try modifying the locked IFC and then edit the report before approval and try an unwritable destination. Confirm stale or damaged results never reach an approved folder. Reopen the pair in an independent IFC reader and compare the report's `sha256` with `Get-FileHash .\model.ifc -Algorithm SHA256`. Record the exact Revit and exporter builds before claiming compatibility.
