# Incremental IFC experiment — NOT a production exporter

## Findings (Autodesk open-source exporter, inspected 2026-12-17)

The options are string keys passed through Revit's `IFCExportOptions.AddOption`.
They are implementation details, not a stable public element-level export contract.

| Source ref | SingleElement | ElementsForExport | SingleElementGeometry |
| --- | --- | --- | --- |
| [Release_19.x.x](https://github.com/Autodesk/revit-ifc/blob/Release_19.x.x/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs) | yes | yes | absent |
| [Release_20.x.x](https://github.com/Autodesk/revit-ifc/blob/Release_20.x.x/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs#L253) | yes | yes | absent |
| [Release-21.x.x](https://github.com/Autodesk/revit-ifc/blob/Release-21.x.x/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs) | yes | yes | absent |
| [Release_22.x.x](https://github.com/Autodesk/revit-ifc/blob/Release_22.x.x/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs#L285) | yes | yes | absent |
| [Release_23.x.x](https://github.com/Autodesk/revit-ifc/blob/Release_23.x.x/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs#L342) | yes | yes | absent |
| [Release_24.x.x](https://github.com/Autodesk/revit-ifc/blob/Release_24.x.x/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs#L342) | yes | yes | absent |
| [Release_25.x.x](https://github.com/Autodesk/revit-ifc/blob/Release_25.x.x/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs#L375) | yes | yes | yes |
| [IFC_v25.4.4](https://github.com/Autodesk/revit-ifc/blob/IFC_v25.4.4/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs) | yes | yes | yes |
| [Release_26.x.x](https://github.com/Autodesk/revit-ifc/blob/Release_26.x.x/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs#L378) | yes | yes | yes |
| [IFC_v26.4.0](https://github.com/Autodesk/revit-ifc/blob/IFC_v26.4.0/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs) | yes | yes | yes |
| [Release_27.x.x](https://github.com/Autodesk/revit-ifc/blob/Release_27.x.x/Source/Revit.IFC.Export/Utility/ExportOptionsCache.cs#L458) | yes | yes | yes |

Branch snapshots are not proof of support in every intermediate or in-box binary.
Confirmed source blobs for release 25/26: d094b13d3927744ef8a1dec72a40d3c82fce7433 /
c52339be8d09de543e48dd7b8f983b1ed7d8f119; tag blobs:
feb214e4df1e70f3780d6b99d27bba2ff1339d71 /
417b4b7c617f9456c8b5c89dfd3649165e3a4124.

Usage (illustrative):

```cs
options.AddOption("SingleElement", "12345");
options.AddOption("ElementsForExport", "12345;67890");
options.AddOption("SingleElementGeometry", "12345");
```

Use one option per export. SingleElement has priority over SingleElementGeometry,
which has priority over ElementsForExport. The list parser splits on semicolons;
no trailing separator. Older branches use integer parsing; modern branches use
ElementId.TryParse. IFSee 2025/26 must use long ElementId.Value rather than IntegerValue.

In [25.x filtering](https://github.com/Autodesk/revit-ifc/blob/Release_25.x.x/Source/Revit.IFC.Export/Utility/ElementFilteringUtil.cs#L56)
and [26.x filtering](https://github.com/Autodesk/revit-ifc/blob/Release_26.x.x/Source/Revit.IFC.Export/Utility/ElementFilteringUtil.cs#L56),
the ID set seeds the collector and nonspatial element selection, before remaining
export logic. This can override view-based collection, so do not assume the
intersection of a view's visibility and the requested IDs. Export still creates
project context and potentially other dependent entities. Empty lists must never
be passed: the normal collector can be used instead.

[25.x exporter](https://github.com/Autodesk/revit-ifc/blob/Release_25.x.x/Source/Revit.IFC.Export/Exporter/Exporter.cs#L907)
and [26.x exporter](https://github.com/Autodesk/revit-ifc/blob/Release_26.x.x/Source/Revit.IFC.Export/Exporter/Exporter.cs#L1023)
route geometry-only mode through the proxy exporter and skip normal building/level
and other setup. This is a debugging option, not appropriate for a faithful
semantic IFC merge. The POC uses only ElementsForExport. SingleElement can be
probed separately with the same saved model; neither alternative has been executed
inside Revit here.

## Existing IFSee (base 3a64a0123c74d525d9b19e98c1ac5b0307dc5f16)

* Native.Identify binds saved document path/version/save count/hash/build/exporter.
* Native.Export performs full IFC4 Reference View export in a rolled-back Revit transaction.
* ExportCommand only reuses the same verified revision in the same open document.
* Python checker compares mapped data in SQLite and checks IDS. This does not
  establish geometric equivalence or completeness.
* Current product preview targets Revit 2025/2026, saved standalone models only;
  links, worksharing and cloud models remain excluded.

The experiment adds a separate ribbon command and uses the existing revision/GUID
logic. It does not change the normal export/cache/check/delivery path, settings,
production job folders or installer registration. The normal GUID helper's
accessibility is widened so the probe uses exactly the same mapping.

## Run locally on a Windows Revit workstation

1. Check out this experimental branch, use the repository's existing build
   instructions on a workstation with Revit 2025 or 2026. Use a disposable
   standalone RVT with at least two independent exportable objects. Do NOT install
   over a production IFSee instance; use a test workstation/VM.
2. Save, select one simple freestanding object, click **Experimental IFC Probe**.
   It exports selected IDs using the Autodesk option, then separately exports the
   full model as an oracle. Both exports block the Revit main thread. Copy the
   reported experiment folder path (under local IFSee data/experiments).
3. Change only that object's direct geometry (no move, type, host, material,
   style, placement or relationship change); save and select again. Run the probe.
   Keep both folders. Each contains delta.ifc, full.ifc and a hash-bound probe.json.
4. In a Python 3.12 environment at the repository root:

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s experiments/incremental -v
python experiments/incremental/merge.py "C:\path\before" "C:\path\after" "C:\path\candidate.ifc"
```

The standalone research CLI refuses to write an existing path, and only publishes
a candidate after a strict comparison to the full fresh export and an IFC
round-trip. It does not call IFSee approval or return a verified delivery.
If rejected (exit 2), retain the untouched full reference. Exit 0 means the
particular structural comparator matched, not an IFC certification.

## Merge scope and limits

* Matches selected existing IfcElements by the Revit export GUID; validates exact
  target coverage in the delta and requires a strict subset of the full oracle.
  Schema, project context, units, model/exporter identity and hash bindings are checked.
* Replaces direct private product geometry and selected simple instance attributes.
  Placement is required unchanged. Transfers representation contexts by exact
  structural matching rather than importing duplicate coordinate contexts.
  Preserves original relationships and non-target data.
* Unsupported situations (e.g. added/deleted/class-changed elements, mapped or
  shared geometry, styled-item inverses, opening/feature elements, MEP, placement
  changes) fail closed; any hidden changes elsewhere must match the fresh oracle.
  Complex Revit exports are expected to fail this deliberately limited gate.
* Fingerprints recursively hash the IFC forward graph independently of STEP entity
  IDs and compare a multiset of every entity, including relations, contexts,
  property sets and geometry. This is strict structural equality, not mathematical
  geometry equivalence or proof of graph isomorphism. Ordering, file-wide generated
  IDs, timestamps stored in entities, duplicated-but-equivalent nodes, and routine
  exporter nondeterminism may cause rejection. Cyclic graphs are unsupported.
* Source metadata in the header comes from the current delta. No oracle geometry
  is used to build the candidate. The oracle is still mandatory, so this POC
  is not a speed improvement in end-to-end delivery.
* Manual selection is NOT dependency discovery. A selected element can affect
  hosts, joins, boundaries, types or other objects. Full comparison is the safety net.
* The probe times native exports plus transaction overhead; sequential runs can
  be biased by cache warming. Compare multiple repetitions with alternate order
  on disposable models before making speed claims. Merge timing includes loading,
  comparison, write and round-trip. No native timings have been measured yet.

## Next experiment

1. Run the probe with 2, 100, 1,000 and 10,000 element disposable models in both
   supported Revit releases and record exact exporter assembly/build.
2. Probe SingleElement independently and verify class/GUID coverage; use
   SingleElementGeometry only to diagnose isolated geometry, never to merge it.
3. Compare full/full exports first to quantify nondeterminism; develop a canonical
   comparison with explicit semantics for inverse relationships, shared definitions,
   coordinates, properties, quantities and geometry before widening merge scope.
4. Develop persistent element change/dependency closure (including deletion,
   type changes, host relationships, global settings and view membership);
   unknown dependencies or change-log gaps force full export.
5. Only after regression evidence consider an incremental mode without an oracle
   on every run, with periodic full-export audits. Production defaults stay full.

## Test status

Offline tests use synthetic IFC4 files with real extruded geometry, containment and
project contexts; no test calls Revit. The existing Python checker tests and the
experimental suite run with pinned IfcOpenShell 0.8.4. Windows/Revit execution
and C# compilation must be verified separately.
