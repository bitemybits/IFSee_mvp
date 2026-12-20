#requires -Version 5.1
# Per-user install. Python is private. No change to PATH, file associations or Revit projects.
[CmdletBinding()]
param(
    [ValidateSet('2025', '2026')][string[]]$Years,
    [switch]$NoBridge
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

if (-not [Environment]::Is64BitOperatingSystem) { throw 'IFSee richiede Windows x64.' }
if ($NoBridge -and $Years) { throw 'Scegli -Years oppure -NoBridge.' }
$root = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'IFSee\Sync'
$runtime = Join-Path $root 'runtime'
$launcher = Join-Path $root 'start.cmd'
$source = $PSScriptRoot
$bridge = Join-Path $source 'bridge\Install.ps1'
$components = @('app', 'runtime', 'start.cmd', 'Start Demo.cmd')
if (-not $NoBridge -and -not $Years) {
    $Years = @(foreach ($year in '2025','2026') {
        $file = Join-Path $env:ProgramW6432 "Autodesk\Revit $year\Revit.exe"
        $key = "HKLM:\SOFTWARE\Autodesk\Revit\Autodesk Revit $year"
        if ((Test-Path -LiteralPath $file) -or (Test-Path -LiteralPath $key)) { $year }
    })
}
if ($Years -and (Get-Process -Name Revit -ErrorAction SilentlyContinue)) {
    throw 'Chiudi Revit e riprova. Per installare solo la dashboard usa Install.ps1 -NoBridge.'
}
if ($Years -and -not (Test-Path -LiteralPath $bridge)) {
    throw 'Cartella bridge assente. Estrai tutto il pacchetto o usa Install.ps1 -NoBridge.'
}
$running = @(Get-Process -Name python,pythonw -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.StartsWith("$runtime\", [StringComparison]::OrdinalIgnoreCase) })
if ($running.Count) { throw 'Chiudi prima i server IFSee Sync e demo con Ctrl+C.' }

function Expand-IFSeeRuntime([string]$Stage) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $py = Join-Path $Stage 'runtime'
    $site = Join-Path $py 'Lib\site-packages'
    $assets = Get-Content -Raw -LiteralPath (Join-Path $source 'win-runtime-lock.json') | ConvertFrom-Json
    $offline = Join-Path $source 'offline'
    $bundled = Test-Path -LiteralPath $offline -PathType Container
    if (-not $bundled) {
        Write-Host 'Pacchetto sorgente. Download da python.org e files.pythonhosted.org con verifica SHA-256.'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    }
    foreach ($asset in $assets) {
        $name = $asset.file
        if ($name -notmatch '^[a-zA-Z0-9_+.-]+\.(zip|whl)$') { throw 'Nome archivio non valido.' }
        Write-Host "  $name"
        if ($bundled) {
            $archive = Join-Path $offline $name
            if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) {
                throw "File offline mancante. Estrai nuovamente il pacchetto. $name"
            }
        } else {
            $archive = Join-Path $Stage $name
            $uri = [Uri]$asset.url
            if ($uri.Scheme -ne 'https' -or $uri.Host -notin @('www.python.org','files.pythonhosted.org')) {
                throw 'URL di download non valido.'
            }
            Invoke-WebRequest -UseBasicParsing -Uri $uri -OutFile $archive -TimeoutSec 240
        }
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $asset.sha256) {
            throw "Verifica SHA-256 fallita. $name"
        }
        # These locked wheels install from their root. None contains a .data payload or .pth script.
        $target = if ($name.EndsWith('.whl')) { $site } else { $py }
        [IO.Compression.ZipFile]::ExtractToDirectory($archive, $target)
    }
    # Explicit relative paths avoid any dependency on the user's Python or working directory.
    @('python312.zip', '.', 'Lib\site-packages', '..\app') |
        Set-Content -LiteralPath (Join-Path $py 'python312._pth') -Encoding Ascii
}

function Install-IFSeeApplication([string]$Stage) {
    $app = Join-Path $Stage 'app'
    [void][IO.Directory]::CreateDirectory($app)
    foreach ($name in 'web','ifsee','profile.json','requirements.txt') {
        Copy-Item -LiteralPath (Join-Path $source $name) -Destination $app -Recurse
    }
    foreach ($name in 'packaging\licenses', 'packaging\NOTICE.md', 'win-runtime-lock.json') {
        Copy-Item -LiteralPath (Join-Path $source $name) -Destination $app -Recurse
    }
    foreach ($name in 'start.cmd','Start Demo.cmd') {
        Copy-Item -LiteralPath (Join-Path $source $name) -Destination $Stage
    }
    Write-Host 'Verifica di IfcOpenShell e RocksDB...'
    $exe = Join-Path $Stage 'runtime\python.exe'
    & $exe -B -X utf8 (Join-Path $source 'packaging\check_runtime.py') $Stage
    if ($LASTEXITCODE -ne 0) {
        throw 'Verifica runtime fallita. Controlla il runtime Microsoft Visual C++ 2015-2022 x64 e i file estratti.'
    }
    # Never modify data/, inbox/, the user profile or pending exports when updating the software.
    $backup = Join-Path $root ('previous-' + [guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($backup)
    $moved = @()
    try {
        foreach ($name in $components) {
            $dest = Join-Path $root $name
            if (Test-Path -LiteralPath $dest) {
                Move-Item -LiteralPath $dest -Destination $backup
            }
            Move-Item -LiteralPath (Join-Path $Stage $name) -Destination $root
            $moved += $name
        }
    } catch {
        foreach ($name in $moved) {
            Move-Item -LiteralPath (Join-Path $root $name) -Destination $Stage
        }
        foreach ($item in Get-ChildItem -LiteralPath $backup) {
            Move-Item -LiteralPath $item.FullName -Destination $root
        }
        throw
    }
    Remove-Item -LiteralPath $backup -Recurse -Force
}

[void][IO.Directory]::CreateDirectory($root)
$stage = Join-Path $root ('install-' + [guid]::NewGuid().ToString('N'))
$lockFile = Join-Path $root '.install.lock'
$guard = [IO.File]::Open($lockFile, 'OpenOrCreate', 'ReadWrite', 'None')
try {
    Write-Host 'IFSee Sync | Installazione locale per questo utente'
    [void][IO.Directory]::CreateDirectory($stage)
    Expand-IFSeeRuntime $stage
    Install-IFSeeApplication $stage
    if ($Years) {
        foreach ($year in $Years) { & $bridge -Year $year }
    } else {
        Write-Host 'Dashboard installata senza componente Revit.'
    }
    Write-Host "Avvio dashboard: $launcher"
    Write-Host "Avvio demo: $root\Start Demo.cmd"
} finally {
    $guard.Dispose()
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
}
