#requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('2025','2026')]
    [string] $Year,
    [switch] $Rebuild,
    [string] $RevitDir
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$binary = Join-Path $PSScriptRoot "release\$Year\IFSee.Sync.dll"
if ($Rebuild) {
    if (-not $RevitDir) { $RevitDir = Join-Path $env:ProgramFiles "Autodesk\Revit $Year" }
    foreach ($assembly in @('RevitAPI.dll','RevitAPIUI.dll')) {
        $ref = Join-Path $RevitDir $assembly
        if (-not (Test-Path -LiteralPath $ref -PathType Leaf)) { throw "Missing reference $ref" }
        $major = [Reflection.AssemblyName]::GetAssemblyName($ref).Version.Major
        if ($major -ne ([int] $Year - 2000)) { throw "$ref is not a reference for Revit $Year." }
    }
    & dotnet build (Join-Path $PSScriptRoot 'IFSee.Sync.csproj') -c Release "-p:RevitYear=$Year" "-p:RevitDir=$RevitDir"
    if ($LASTEXITCODE -ne 0) { throw 'Bridge compilation failed.' }
    $binary = Join-Path $PSScriptRoot "bin\Release\$Year\IFSee.Sync.dll"
}
if (-not (Test-Path -LiteralPath $binary -PathType Leaf)) {
    throw "Missing $binary. Use the complete release package or -Rebuild with the .NET 8 SDK."
}
$identity = [Reflection.AssemblyName]::GetAssemblyName($binary)
if ($identity.Name -ne 'IFSee.Sync' -or $identity.Version.ToString() -ne '0.6.1.1') {
    throw "Unexpected bridge assembly in $binary. Rebuild both Sync commands before installing."
}

function Read-IFSeeManifest([string]$Path, $Spec, [string]$Expected = '') {
    $doc = [System.Xml.XmlDocument]::new()
    $doc.XmlResolver = $null
    $doc.Load($Path)
    $nodes = $doc.SelectNodes('/RevitAddIns/AddIn')
    if ($nodes.Count -ne 1 -or $nodes.Item(0).GetAttribute('Type') -cne $Spec.Type -or
        $doc.SelectNodes('/RevitAddIns/AddIn/AddInId').Count -ne 1 -or
        $doc.SelectSingleNode('/RevitAddIns/AddIn/AddInId').InnerText.Trim() -ne $Spec.Id -or
        $doc.SelectNodes('/RevitAddIns/AddIn/FullClassName').Count -ne 1 -or
        $doc.SelectSingleNode('/RevitAddIns/AddIn/FullClassName').InnerText -cne $Spec.Class) {
        throw "Il manifest appartiene a un altro comando o non contiene un solo AddInId IFSee. File invariato: $Path"
    }
    $assemblies = $doc.SelectNodes('/RevitAddIns/AddIn/Assembly')
    if ($assemblies.Count -ne 1 -or ($Expected -and $assemblies.Item(0).InnerText -cne $Expected)) {
        throw "Verifica manifest Revit fallita: $Path"
    }
    return $doc
}

$folder = Join-Path $env:LOCALAPPDATA "IFSee\Sync\bridge\$Year"
$manifestFolder = Join-Path $env:APPDATA "Autodesk\Revit\Addins\$Year"
$destination = Join-Path $folder 'IFSee.Sync.dll'
$specs = @(
    @{ File='IFSee.Sync.addin'; Type='Command'; Class='IFSee.Sync.CaptureCommand'; Id='C66AA3EC-42C0-4225-8FC3-09443113BDD8' }
    @{ File='IFSee.Sync.Ribbon.addin'; Type='Application'; Class='IFSee.Sync.Ribbon'; Id='AE80E391-7911-4177-82A4-A4A9460C3B09' }
)
[void][IO.Directory]::CreateDirectory($folder)
[void][IO.Directory]::CreateDirectory($manifestFolder)
$nonce = '.' + [guid]::NewGuid().ToString('N')
$files = @($destination)
$installed = [Collections.Generic.Stack[string]]::new()
try {
    # Stage and validate both registrations before replacing the loaded command.
    foreach ($spec in $specs) {
        $target = Join-Path $manifestFolder $spec.File
        $files += $target
        if ([IO.File]::Exists($target)) { [void](Read-IFSeeManifest $target $spec) }
        $doc = Read-IFSeeManifest (Join-Path $PSScriptRoot $spec.File) $spec 'IFSee.Sync.dll'
        $doc.SelectSingleNode('/RevitAddIns/AddIn/Assembly').set_InnerText([string]$destination)
        $tmp = $target + $nonce + '.tmp'
        $doc.Save([string]$tmp)
        [void](Read-IFSeeManifest $tmp $spec $destination)
    }
    $hash = (Get-FileHash -LiteralPath $binary -Algorithm SHA256).Hash
    [IO.File]::Copy($binary, $destination + $nonce + '.tmp')
    foreach ($target in $files) {
        $tmp = $target + $nonce + '.tmp'
        if ([IO.File]::Exists($target)) {
            [IO.File]::Replace($tmp, $target, $target + $nonce + '.bak')
        } else {
            [IO.File]::Move($tmp, $target)
        }
        $installed.Push($target)
        if ($target -eq $destination -and (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $hash) {
            throw "Verifica DLL fallita per Revit $Year."
        }
    }
    foreach ($spec in $specs) {
        [void](Read-IFSeeManifest (Join-Path $manifestFolder $spec.File) $spec $destination)
    }
} catch {
    foreach ($target in $installed) {
        $backup = $target + $nonce + '.bak'
        if ([IO.File]::Exists($backup)) { [IO.File]::Copy($backup, $target, $true) }
        else { [IO.File]::Delete($target) }
    }
    throw
} finally {
    foreach ($target in $files) { [IO.File]::Delete($target + $nonce + '.tmp') }
}
foreach ($target in $files) { [IO.File]::Delete($target + $nonce + '.bak') }
Write-Host "IFSee Sync | Revit $Year | DLL e manifest verificati."
