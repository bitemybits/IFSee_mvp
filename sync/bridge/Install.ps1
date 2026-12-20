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
if ([Reflection.AssemblyName]::GetAssemblyName($binary).Name -ne 'IFSee.Sync') {
    throw "Unexpected bridge assembly in $binary."
}

function Read-IFSeeManifest([string]$Path) {
    $doc = [System.Xml.XmlDocument]::new()
    $doc.XmlResolver = $null
    $doc.Load($Path)
    $nodes = $doc.SelectNodes('/RevitAddIns/AddIn')
    if ($nodes.Count -ne 1 -or $doc.SelectNodes('/RevitAddIns/AddIn/AddInId').Count -ne 1 -or
        $doc.SelectSingleNode('/RevitAddIns/AddIn/AddInId').InnerText.Trim() -ne 'C66AA3EC-42C0-4225-8FC3-09443113BDD8') {
        throw "Il manifest appartiene a un altro comando o non contiene un solo AddInId IFSee. File invariato: $Path"
    }
    return $doc
}

function Test-IFSeeManifest([string]$Path, [string]$Expected) {
    $doc = Read-IFSeeManifest $Path
    $assembly = $doc.SelectSingleNode('/RevitAddIns/AddIn/Assembly')
    if ($null -eq $assembly -or $assembly.InnerText -cne $Expected -or
        $doc.SelectNodes('/RevitAddIns/AddIn/Assembly').Count -ne 1 -or
        $doc.SelectSingleNode('/RevitAddIns/AddIn/FullClassName').InnerText -ne 'IFSee.Sync.CaptureCommand') {
        throw "Verifica manifest Revit fallita: $Path"
    }
}

[string]$folder = Join-Path $env:LOCALAPPDATA "IFSee\Sync\bridge\$Year"
[string]$manifestFolder = Join-Path $env:APPDATA "Autodesk\Revit\Addins\$Year"
[string]$destination = [IO.Path]::Combine($folder,'IFSee.Sync.dll')
[string]$target = [IO.Path]::Combine($manifestFolder,'IFSee.Sync.addin')
$manifest = Read-IFSeeManifest ([IO.Path]::Combine($PSScriptRoot,'IFSee.Sync.addin'))
$assemblyNodes = $manifest.SelectNodes('/RevitAddIns/AddIn/Assembly')
if ($assemblyNodes.Count -ne 1) { throw 'Il modello di manifest deve avere un solo nodo Assembly.' }
# Invoke the real .NET setter. Avoid Windows PowerShell's adapted XML child setter.
$assemblyNodes.Item(0).set_InnerText([string]$destination)
if ([IO.File]::Exists($target)) { [void](Read-IFSeeManifest $target) }
[void][IO.Directory]::CreateDirectory($folder)
[void][IO.Directory]::CreateDirectory($manifestFolder)
$nonce = [guid]::NewGuid().ToString('N')
$temporary = $target + '.' + $nonce + '.tmp'
$backup = $target + '.' + $nonce + '.bak'
try {
    $manifest.Save([string]$temporary)
    Test-IFSeeManifest $temporary $destination
    $hash = (Get-FileHash -LiteralPath $binary -Algorithm SHA256).Hash
    if (-not [IO.File]::Exists($destination) -or
        (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash -ne $hash) {
        [IO.File]::Copy([string]$binary, $destination, $true)
    }
    if ((Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash -ne $hash) {
        throw "Verifica DLL fallita per Revit $Year."
    }
    if ([IO.File]::Exists($target)) {
        [void](Read-IFSeeManifest $target)
        [IO.File]::Replace($temporary,$target,$backup)
    } else {
        [IO.File]::Move($temporary,$target)
    }
    try {
        Test-IFSeeManifest $target $destination
    } catch {
        if ([IO.File]::Exists($backup)) { [IO.File]::Copy($backup,$target,$true) }
        throw
    }
    if ([IO.File]::Exists($backup)) { [IO.File]::Delete($backup) }
} finally {
    if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
}
Write-Host "IFSee Sync | Revit $Year | DLL e manifest verificati."
