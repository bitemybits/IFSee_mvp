IFSee Sync 0.4.1 preview 1    |    Windows x64 offline update
==========================================================

For an existing 0.4.0-preview.1 installation, including Capture Fix2.
This update replaces the local service and web interface. It keeps the
Revit add-in, runtime, settings, captured jobs and revision history.

1. Wait for all captures, syncs and IFC downloads to finish. Check that
   the current revision appears in Cronologia. Leave the inbox intact.
2. In each IFSee Sync or Demo console, press Ctrl+C once and wait for
   shutdown. Closing a browser tab leaves the service running. If the
   console is minimized, restore it from the taskbar. Keep IFSee idle
   until the update completes.
3. Extract the entire ZIP into a separate folder, e.g. Downloads.
   Run Update.cmd under the usual Windows account. No admin rights,
   extra software or internet access are needed.
4. After the success message, press Win+R and open
   %LOCALAPPDATA%\IFSee\Sync\start.cmd
   Refresh the dashboard. The next sync will display live progress.

If a pending job blocks the update, start Sync and let it finish first.
If an interrupted capture remains, keep its files for diagnosis.
If the update reports a damaged file, extract a fresh copy of the ZIP.

To undo the update, follow steps 1 and 2, then run Rollback.cmd and
restart Sync. The original application folder is kept at
%LOCALAPPDATA%\IFSee\Sync\app-before-0.4.1-preview.1
until rollback. This backup covers the application only. Restoring it
leaves project data and subsequent revisions in place.
