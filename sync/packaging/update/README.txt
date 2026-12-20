IFSee Sync 0.5.0 preview 1    |    Windows x64 offline update
===========================================================

Use this update with Sync 0.4.0-preview.1 or 0.4.1-preview.1, including
Capture Fix2. It replaces the local service and web interface. The Revit
add-in, runtime, settings, captures and revision history stay in place.

Installation
------------

1. Let current captures, syncs and IFC downloads finish. Confirm that
   the current revision appears in Cronologia. Leave the inbox intact.
2. In each IFSee Sync or Demo console, press Ctrl+C once and wait for
   shutdown. Closing a browser tab leaves the service running. If the
   console is minimized, restore it from the taskbar. Keep IFSee idle
   until the update completes.
3. Extract the entire ZIP into a separate folder, e.g. Downloads.
   Run Update.cmd under the usual Windows account. The updater uses
   the existing private Python runtime and needs no internet access.
4. After the success message, press Win+R and open
   %LOCALAPPDATA%\IFSee\Sync\start.cmd
   Refresh the dashboard. On the next sync, open the preview or run
   the Screener while the background worker prepares the IFC. Download
   becomes available once the worker has verified that revision.

If a pending capture blocks the update, start Sync and let it finish.
If an interrupted capture remains, keep its files for diagnosis.
If the updater reports a damaged file, extract a fresh copy of the ZIP.

Rollback
--------

Before reverting, check every revision in Sync and Demo. Wait for IFC
conversion to finish. Retry failed conversions in the dashboard. The
previous service cannot complete pending conversions. Rollback stops
if Sync or Demo still has an ifc-pending marker. Leave these markers
in place and restart the corresponding 0.5 service to finish the work.

Repeat steps 1 and 2. Run Rollback.cmd from this package, then restart
Sync. The updater keeps the original application folder at
%LOCALAPPDATA%\IFSee\Sync\app-before-0.5.0-preview.1
until rollback. This backup covers the application only. Restoring it
leaves project data and subsequent revisions in place.
