#requires -Version 5.1
# Simulate a partial install under an isolated profile. No real Revit registration.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$saved = @($env:LOCALAPPDATA,$env:APPDATA,$env:ProgramW6432)
$testRoot = [IO.Path]::Combine([IO.Path]::GetTempPath(),('Sync & ' + [char]0xe9 + '-' + [guid]::NewGuid().ToString('N')))
$base = Split-Path -Parent $PSScriptRoot
$repair = Join-Path $base 'Ripara.ps1'
try {
    $env:APPDATA = Join-Path $testRoot 'Roaming'
    $env:LOCALAPPDATA = Join-Path $testRoot 'Local'
    $env:ProgramW6432 = Join-Path $testRoot 'Program Files'
    $root = Join-Path $env:LOCALAPPDATA 'IFSee\Sync'
    foreach ($name in 'data','inbox','runtime','app\ifsee') {
        [void][IO.Directory]::CreateDirectory((Join-Path $root $name))
    }
    foreach ($name in 'data\sentinel','inbox\sentinel','profile.json','start.cmd','runtime\python.exe','app\ifsee\__main__.py') {
        [IO.File]::WriteAllText((Join-Path $root $name),'keep')
    }
    Copy-Item -LiteralPath (Join-Path $base 'ifsee\__init__.py') -Destination (Join-Path $root 'app\ifsee')
    foreach ($year in '2025','2026') {
        $rev = Join-Path $env:ProgramW6432 "Autodesk\Revit $year"
        [void][IO.Directory]::CreateDirectory($rev)
        [IO.File]::WriteAllText((Join-Path $rev 'Revit.exe'),'test')
    }
    & $repair
    & $repair
    foreach ($year in '2025','2026') {
        $path = Join-Path $env:APPDATA "Autodesk\Revit\Addins\$year\IFSee.Sync.addin"
        $doc = [xml]::new()
        $doc.Load([string]$path)
        $actual = $doc.SelectSingleNode('/RevitAddIns/AddIn/Assembly').InnerText
        $expected = Join-Path $root "bridge\$year\IFSee.Sync.dll"
        if ($actual -cne $expected -or -not [IO.File]::Exists($actual)) { throw 'Wrong assembly path' }
        $companion = Join-Path (Split-Path -Parent $path) 'IFSee.Sync.Ribbon.addin'
        $doc.Load([string]$companion)
        $entry = $doc.SelectSingleNode('/RevitAddIns/AddIn')
        if ($entry.GetAttribute('Type') -cne 'Application' -or
            $entry.SelectSingleNode('AddInId').InnerText -ne 'AE80E391-7911-4177-82A4-A4A9460C3B09' -or
            $entry.SelectSingleNode('FullClassName').InnerText -cne 'IFSee.Sync.Ribbon' -or
            $entry.SelectSingleNode('Assembly').InnerText -cne $expected) { throw 'Wrong ribbon registration' }
        $source = Join-Path $base "bridge\release\$year\IFSee.Sync.dll"
        if ((Get-FileHash -LiteralPath $source).Hash -ne (Get-FileHash -LiteralPath $actual).Hash) { throw 'DLL mismatch' }
    }
    foreach ($name in 'data\sentinel','inbox\sentinel','profile.json','start.cmd','runtime\python.exe','app\ifsee\__main__.py') {
        if ([IO.File]::ReadAllText((Join-Path $root $name)) -cne 'keep') { throw "Unexpected change to $name" }
    }
    $inspect = Join-Path $base 'Check.ps1'
    $findings = (& $inspect) -join [Environment]::NewLine
    if ([regex]::Matches($findings,'matches package').Count -ne 2 -or $findings -notmatch 'No capture log') {
        throw "Readback failed $findings"
    }
    $dir = Join-Path $root 'diagnostics'
    [void][IO.Directory]::CreateDirectory($dir)
    [IO.File]::WriteAllText((Join-Path $dir 'capture-sample.log'),'2026-12-20T20:00:00Z FAILED | read geometry | host/7 | element 47831')
    $findings = (& $inspect) -join [Environment]::NewLine
    if ($findings -notmatch 'element 47831' -or $findings -notmatch 'capture-sample.log') {throw $findings}
    Write-Output 'OK: diagnostic reader, both DLLs and issue context.'
    $bad = '<RevitAddIns><AddIn><AddInId>OTHER</AddInId></AddIn></RevitAddIns>'
    $command = [IO.File]::ReadAllText($path)
    $savedRibbon = [IO.File]::ReadAllText($companion)
    [IO.File]::WriteAllText($companion,$bad)
    $findings = (& $inspect) -join [Environment]::NewLine
    if ($findings -notmatch 'unexpected ribbon manifest') { throw $findings }
    $blocked = $false
    try { & $repair -Years 2026 } catch {
        if ($_.Exception.Message -notmatch 'altro comando') { throw }
        $blocked = $true
    }
    if (-not $blocked -or [IO.File]::ReadAllText($companion) -cne $bad -or
        [IO.File]::ReadAllText($path) -cne $command) { throw 'Ribbon conflict mishandled' }
    [IO.File]::WriteAllText($companion,$savedRibbon)
    [IO.File]::WriteAllText($path,$bad)
    $blocked = $false
    try { & $repair -Years 2026 } catch {
        if ($_.Exception.Message -notmatch 'altro comando') { throw }
        $blocked = $true
    }
    if (-not $blocked -or [IO.File]::ReadAllText($path) -cne $bad) { throw 'Conflict mishandled' }
    Write-Host 'OK: auto-detection, reinstall, both DLLs, command and ribbon XML readback, data preservation and conflict guard.'
} finally {
    $env:LOCALAPPDATA = $saved[0]
    $env:APPDATA = $saved[1]
    $env:ProgramW6432 = $saved[2]
    if ([IO.Directory]::Exists($testRoot)) { [IO.Directory]::Delete($testRoot,$true) }
}
