#requires -Version 5.1
[CmdletBinding()]
param([ValidateSet('2025', '2026')][string[]]$Years)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (Get-Process -Name Revit -ErrorAction SilentlyContinue) {
    throw 'Chiudi tutte le sessioni di Revit e riprova.'
}
$root = Join-Path $env:LOCALAPPDATA 'IFSee\Sync'
foreach ($name in 'runtime\python.exe','app\ifsee\__main__.py','app\ifsee\__init__.py','start.cmd') {
    if (-not (Test-Path -LiteralPath (Join-Path $root $name) -PathType Leaf)) {
        throw 'Installazione IFSee incompleta. Usa Install.cmd nel pacchetto completo aggiornato Fix1.'
    }
}
$version = [IO.File]::ReadAllText([string](Join-Path $root 'app\ifsee\__init__.py'))
if (-not $version.Contains('0.4.0-preview.1')) {
    throw 'La riparazione si applica solo alla versione IFSee Sync 0.4.0-preview.1.'
}
if (-not $Years) {
    $Years = @(foreach ($y in '2025','2026') {
        $exe = Join-Path $env:ProgramW6432 "Autodesk\Revit $y\Revit.exe"
        $key = "HKLM:\SOFTWARE\Autodesk\Revit\Autodesk Revit $y"
        if ((Test-Path -LiteralPath $exe -PathType Leaf) -or (Test-Path -LiteralPath $key)) { $y }
    })
}
if (-not $Years) {
    throw 'Revit non rilevato. Da PowerShell nella cartella della riparazione esegui .\Ripara.ps1 -Years 2025 oppure .\Ripara.ps1 -Years 2026.'
}
$bridge = Join-Path $PSScriptRoot 'bridge\Install.ps1'
$guard = [IO.File]::Open((Join-Path $root '.install.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
try {
    foreach ($year in $Years) {
        & $bridge -Year $year
    }
} finally {
    $guard.Dispose()
}
Write-Host 'IFSee Sync Capture Fix2 | Registrazione completata. Ora puoi riaprire Revit e scegliere Moduli aggiuntivi > Strumenti esterni > IFSee Sync.'
