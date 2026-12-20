IFSee Sync 0.6.0 preview 1    |    Windows x64 offline update
===========================================================

Supports Sync 0.4.0-preview.1, 0.4.1-preview.1 and 0.5.0-preview.1,
including Capture Fix2. Updates the local service, dashboard, C++ mesh
library and existing per-user IFSee Sync add-ins for Revit 2025/2026.
No new registrations are created. The Python runtime, settings, captures,
revision history and Revit projects remain in place.

Installation
------------

1. Allow all captures, conversions and downloads to finish in Sync and
   Demo. Retry failed conversions. Leave the inbox and data untouched.
2. Close Revit. Press Ctrl+C in both IFSee consoles and wait for each
   service to stop. Keep Revit, Sync and Demo closed during the update.
3. Extract the entire ZIP outside the installation, e.g. in Downloads.
   Run Update.cmd as the usual Windows user. Confirm the status lists
   each Revit year where you use IFSee Sync.
4. Press Win+R, open %LOCALAPPDATA%\IFSee\Sync\start.cmd and refresh
   the dashboard. Reopen Revit and run IFSee Sync. Allow a complete
   capture to establish the first reference for later synchronizations.

If an unfinished job blocks the update, restart the corresponding service
and let it finish. Keep interrupted captures for diagnosis.

Rollback and recovery
---------------------

Repeat steps 1 and 2, then run Rollback.cmd from this package. If a power
loss interrupted installation, keep Revit and Sync closed and run
Rollback.cmd before trying again.

The original app and add-in files are backed up together under
%LOCALAPPDATA%\IFSee\Sync\before-0.6.0-preview.1
Keep that folder and the Revit registrations intact for rollback. Rollback
leaves model data and history in place and saves the outgoing installation
in an after- folder. Restart Sync and Revit only after success.
