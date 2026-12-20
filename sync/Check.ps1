#requires -Version 5.1
# Read-only inspection of this user's IFSee Sync bridge and capture log.
[CmdletBinding()]
param([switch]$OpenFolder)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'IFSee\Sync'
Write-Output 'IFSee Sync | Capture Fix2 | registration on disk'
foreach ($year in '2025','2026') {
    $file = Join-Path $env:APPDATA "Autodesk\Revit\Addins\$year\IFSee.Sync.addin"
    $target = Join-Path $root "bridge\$year\IFSee.Sync.dll"
    $binary = Join-Path $PSScriptRoot "bridge\release\$year\IFSee.Sync.dll"
    try {
        if (-not [IO.File]::Exists($file)) {
            Write-Output "Revit $year | no per-user IFSee Sync manifest"
            continue
        }
        $xml = [System.Xml.XmlDocument]::new()
        $xml.XmlResolver = $null
        $xml.Load([string]$file)
        $tag = '/RevitAddIns/AddIn'
        if ($xml.SelectNodes($tag).Count -ne 1 -or
            $xml.SelectSingleNode("$tag/AddInId").InnerText.Trim() -ne 'C66AA3EC-42C0-4225-8FC3-09443113BDD8' -or
            $xml.SelectSingleNode("$tag/FullClassName").InnerText.Trim() -ne 'IFSee.Sync.CaptureCommand' -or
            $xml.SelectSingleNode("$tag/Assembly").InnerText.Trim() -ne $target) {
            Write-Output "Revit $year | unexpected manifest. Review $file"
            continue
        }
        if (-not [IO.File]::Exists($target)) {
            Write-Output "Revit $year | missing registered DLL"
            continue
        }
        $ver = [Reflection.AssemblyName]::GetAssemblyName($target).Version
        $same = (Get-FileHash -Algorithm SHA256 -LiteralPath $target).Hash -eq (Get-FileHash -Algorithm SHA256 -LiteralPath $binary).Hash
        if ($same) {
            Write-Output "Revit $year | $ver | manifest OK | matches package"
        } else {
            Write-Output "Revit $year | $ver | registered DLL differs from package"
        }
    } catch {
        Write-Output "Revit $year | check failed | $($_.Exception.Message)"
    }
}
$dir = Join-Path $root 'diagnostics'
$latest = $null
if ([IO.Directory]::Exists($dir)) {
    $latest = Get-ChildItem -LiteralPath $dir -Filter 'capture-*.log' -File |
        Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
}
if ($null -eq $latest) {
    Write-Output 'No capture log found. Restart Revit after the update and run Add-Ins > External Tools > IFSee Sync.'
} else {
    Write-Output "Latest log | $($latest.FullName)"
    Get-Content -LiteralPath $latest.FullName -Encoding UTF8 | Where-Object {
        $_ -match '^\d{4}-\d{2}-\d{2}T\S+ (START|Revit |SUMMARY|FAILED|CANCELLED|QUEUED|OMITTED|OPTIONAL)'
    } | Select-Object -First 25
    if ($OpenFolder) { Start-Process -FilePath 'explorer.exe' -ArgumentList ('/select,"' + $latest.FullName + '"') }
}
