#requires -Version 5.1
# Read-only inspection of this user's IFSee Sync bridge and capture log.
[CmdletBinding()]
param([switch]$OpenFolder)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'IFSee\Sync'
Write-Output 'IFSee Sync | Capture 0.6.1 | registration on disk'
function Test-IFSeeEntry([string]$File, [string]$Type, [string]$Id, [string]$Class, [string]$Target) {
    if (-not [IO.File]::Exists($File)) { return $false }
    $xml = [System.Xml.XmlDocument]::new()
    $xml.XmlResolver = $null
    $xml.Load($File)
    $tag = '/RevitAddIns/AddIn'
    return ($xml.SelectNodes($tag).Count -eq 1 -and
            $xml.SelectSingleNode($tag).GetAttribute('Type') -ceq $Type -and
            $xml.SelectNodes("$tag/AddInId").Count -eq 1 -and
            $xml.SelectSingleNode("$tag/AddInId").InnerText.Trim() -eq $Id -and
            $xml.SelectNodes("$tag/FullClassName").Count -eq 1 -and
            $xml.SelectSingleNode("$tag/FullClassName").InnerText -ceq $Class -and
            $xml.SelectNodes("$tag/Assembly").Count -eq 1 -and
            $xml.SelectSingleNode("$tag/Assembly").InnerText -eq $Target)
}
foreach ($year in '2025','2026') {
    $file = Join-Path $env:APPDATA "Autodesk\Revit\Addins\$year\IFSee.Sync.addin"
    $target = Join-Path $root "bridge\$year\IFSee.Sync.dll"
    $binary = Join-Path $PSScriptRoot "bridge\release\$year\IFSee.Sync.dll"
    try {
        if (-not [IO.File]::Exists($file)) {
            Write-Output "Revit $year | no per-user IFSee Sync manifest"
            continue
        }
        if (-not (Test-IFSeeEntry $file 'Command' 'C66AA3EC-42C0-4225-8FC3-09443113BDD8' 'IFSee.Sync.CaptureCommand' $target)) {
            Write-Output "Revit $year | unexpected manifest. Review $file"
            continue
        }
        $ribbon = Join-Path (Split-Path -Parent $file) 'IFSee.Sync.Ribbon.addin'
        if (-not (Test-IFSeeEntry $ribbon 'Application' 'AE80E391-7911-4177-82A4-A4A9460C3B09' 'IFSee.Sync.Ribbon' $target)) {
            Write-Output "Revit $year | missing or unexpected ribbon manifest. Review $ribbon"
            continue
        }
        if (-not [IO.File]::Exists($target)) {
            Write-Output "Revit $year | missing registered DLL"
            continue
        }
        $ver = [Reflection.AssemblyName]::GetAssemblyName($target).Version
        if ($ver.ToString() -ne '0.6.1.1') {
            Write-Output "Revit $year | unexpected bridge version $ver"
            continue
        }
        if (-not [IO.File]::Exists($binary)) {
            $binary = Join-Path $PSScriptRoot "payload\bridge\$year\IFSee.Sync.dll"
        }
        $same = (Get-FileHash -Algorithm SHA256 -LiteralPath $target).Hash -eq (Get-FileHash -Algorithm SHA256 -LiteralPath $binary).Hash
        if ($same) {
            Write-Output "Revit $year | $ver | command and ribbon OK | matches package"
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
    Write-Output 'No capture log found. Restart Revit after the update and run Add-Ins > IFSee > Sync or Sync CUDA.'
} else {
    Write-Output "Latest log | $($latest.FullName)"
    Get-Content -LiteralPath $latest.FullName -Encoding UTF8 | Where-Object {
        $_ -match '^\d{4}-\d{2}-\d{2}T\S+ (START|Revit |SUMMARY|FAILED|CANCELLED|QUEUED|OMITTED|OPTIONAL)'
    } | Select-Object -First 25
    if ($OpenFolder) { Start-Process -FilePath 'explorer.exe' -ArgumentList ('/select,"' + $latest.FullName + '"') }
}
