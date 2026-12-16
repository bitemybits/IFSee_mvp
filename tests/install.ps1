# Exercise the exact release binary only on a disposable GitHub-hosted Windows VM.
$ErrorActionPreference = 'Stop'
if ($env:IFSEE_CI_RUNNER -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows') {
    throw 'This test requires a disposable GitHub-hosted Windows runner.'
}

$setup = (Resolve-Path 'artifacts\IFSeeSetup.exe').Path
$install = "$env:LOCALAPPDATA\Programs\BIMTHISWAY\IFSee"
$addins = "$env:APPDATA\Autodesk\Revit\Addins"
$versions = '2025', '2026'
if (Test-Path -LiteralPath $install) { throw "Unexpected existing installation: $install" }
foreach ($year in $versions) {
    if ((Test-Path "$addins\$year\IFSee.addin") -or (Test-Path "$env:ProgramW6432\Autodesk\Revit $year")) {
        throw "Expected a clean runner without Revit $year or IFSee."
    }
}

function Invoke-Setup([string]$Executable, [string]$Label) {
    $log = "$env:RUNNER_TEMP\ifsee-$Label.log"
    $proc = Start-Process -FilePath $Executable -Wait -PassThru -ArgumentList @(
        '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$log`""
    )
    if (Test-Path $log) {
        Select-String -LiteralPath $log -Pattern 'Detected supported Revit|Preparing registration|IFSee[.]addin|IFSee[.]dll' |
            ForEach-Object { Write-Host $_.Line }
    }
    if ($proc.ExitCode -ne 0) {
        if (Test-Path $log) { Get-Content -LiteralPath $log -Tail 35 }
        throw "$Label failed with exit code $($proc.ExitCode)"
    }
}

foreach ($year in $versions) {
    # Setup reads only the PE version resource. These stand-ins are never launched.
    $dir = New-Item -Type Directory -Path "$env:ProgramW6432\Autodesk\Revit $year" -Force
    Copy-Item "$env:RUNNER_TEMP\refs\Revit $year\RevitAPI.dll" "$dir\Revit.exe"
    if ($year -eq '2026') {
        # Reproduce 0.1.0 leaving the literal __ASSEMBLY__ in Revit's live manifest.
        foreach ($target in $versions) {
            New-Item -Type Directory -Path "$addins\$target" -Force | Out-Null
            Copy-Item 'packaging\IFSee.addin' "$addins\$target\IFSee.addin" -Force
        }
        Write-Host 'Seeded both registrations with the broken 0.1.0 template.'
    }
    Invoke-Setup $setup "install-$year"
    foreach ($target in $versions) {
        $file = "$addins\$target\IFSee.addin"
        $dll = "$install\$target\IFSee.dll"
        if ($target -gt $year) {
            if ((Test-Path $file) -or (Test-Path $dll)) { throw "Registered absent version $target" }
            continue
        }
        $manifest = [xml]::new()
        $manifest.Load($file)
        $entry = $manifest.RevitAddIns.AddIn
        if ($entry.Assembly -ne $dll -or $entry.FullClassName -ne 'IFSee.App' -or
            $entry.Type -ne 'Application' -or !(Test-Path -LiteralPath $dll -PathType Leaf)) {
            Write-Host "Expected $dll (exists: $(Test-Path -LiteralPath $dll))"
            Write-Host $manifest.OuterXml
            throw "Invalid registration in $file"
        }
        Write-Host "Verified Revit $target registration: $file -> $dll"
    }
}

& "$install\checker\IFSeeChecker.exe" (Resolve-Path 'examples\pass').Path
if ($LASTEXITCODE -ne 0) { throw 'Installed checker failed' }
Invoke-Setup "$install\unins000.exe" 'uninstall'
foreach ($year in $versions) {
    if ((Test-Path "$addins\$year\IFSee.addin") -or (Test-Path "$install\$year\IFSee.dll")) {
        throw "Incomplete uninstall for $year"
    }
}
Write-Host 'PASS: clean install, repair of both placeholder manifests, installed checker, uninstall.'
