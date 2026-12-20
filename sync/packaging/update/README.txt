IFSee Sync 0.6.1 preview 1    |    Windows x64 experimental update
=================================================================

This offline update supports 0.6.0-preview.1, 0.5.0-preview.1,
0.4.1-preview.1 and 0.4.0-preview.1, including Capture Fix2.
It updates the local service, dashboard and C++ mesh libraries.
For each existing per-user IFSee Sync registration in Revit 2025/2026,
it updates the DLL and adds a separate ribbon manifest. The original
External Tools manifest, Python runtime, settings and history stay in place.

Installation
------------

1. Let captures, IFC conversions and downloads finish in Sync and Demo.
   Retry failed conversions. Keep the inbox and data folders intact.
2. Close Revit. Press Ctrl+C in both IFSee consoles and wait for each
   service to stop. Keep Revit, Sync and Demo closed during the update.
3. Extract the entire ZIP outside the installation, e.g. in Downloads.
   Run Update.cmd as the usual Windows user. Confirm each expected
   Revit year appears. Check.cmd can inspect registration on disk.
4. Press Win+R, open %LOCALAPPDATA%\IFSee\Sync\start.cmd and refresh
   the dashboard. Reopen Revit and look for IFSee under Add-Ins.
   Choose Sync for the standard path or Sync CUDA to request GPU
   conversion for eligible meshes. CUDA needs a compatible NVIDIA
   driver. CPU fallback is automatic. Revit capture still runs in Revit.

Select That Open below the WebUI model. The funnel filters levels and
properties. The header moon or sun changes the theme. Dettagli shows
how many meshes ran on CUDA, C++ or the standard CPU path. Reused
geometry can legitimately show zero for all three.

The That Open viewer bundle and license notices are included offline.
This is an unsigned preview. GPU speed has not been measured.
If a pending job blocks installation, restart the corresponding service
and let it finish. Preserve interrupted captures for diagnosis.

Rollback and recovery
---------------------

Repeat steps 1 and 2, then run Rollback.cmd from this package. If power
loss interrupted installation, keep Revit and Sync closed and run
Rollback.cmd before trying again.

The original app and add-in files are backed up together under
%LOCALAPPDATA%\IFSee\Sync\before-0.6.1-preview.1
Keep this backup and the Revit registrations intact. Rollback removes
the added ribbon manifests only if unchanged, restores the previous
app and DLLs and leaves model data and history in place. It saves the
outgoing installation in an after- folder. Restart only after success.
