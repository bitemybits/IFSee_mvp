# Run from Windows PowerShell with Python 3.12 x64, .NET 8 SDK and Inno Setup 6.3+.
param(
    [ValidateSet('2025', '2026')][string[]]$Years = @('2025', '2026'),
    [string]$RevitDir,
    [string]$ApiRoot = "$env:ProgramW6432\Autodesk",
    [string]$Python = "python",
    [string]$Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false  # The failing demo intentionally exits 1.

function Assert-ExitCode([int]$Expected = 0) {
    if ($LASTEXITCODE -ne $Expected) {
        throw "Expected exit code $Expected, received $LASTEXITCODE."
    }
}

if ($RevitDir -and $Years.Count -ne 1) { throw 'Specify one year with -RevitDir.' }
if (-not (Test-Path -LiteralPath $Iscc)) { throw 'Pass the Inno Setup compiler path via -Iscc.' }
$stage = Join-Path ([IO.Path]::GetTempPath()) ("IFSee-" + [guid]::NewGuid())
Push-Location "$PSScriptRoot\.."
try {
    $defines = @("/DStage=$stage")
    foreach ($year in $Years) {
        $api = if ($RevitDir) { $RevitDir } else { "$ApiRoot\Revit $year" }
        $version = (Get-Item -LiteralPath "$api\RevitAPI.dll").VersionInfo
        if ($version.FileMajorPart -ne ([int]$year - 2000) -or $version.FileMinorPart -ge 5) {
            throw "Expected Revit $year.0 through $year.4 API assemblies in $api."
        }
        dotnet build addin\IFSee.csproj -c Release --no-incremental -o "$stage\$year" `
            "-p:RevitYear=$year" "-p:RevitDir=$api"
        Assert-ExitCode
        $defines += "/DFor$year"
    }

    & $Python -m venv "$stage\venv"
    Assert-ExitCode
    $venvPython = "$stage\venv\Scripts\python.exe"
    & $venvPython -c 'import sys; sys.exit(sys.maxsize < 2**32 or sys.version_info[:2] != (3, 12))'
    Assert-ExitCode
    & $venvPython -m pip install -r requirements.txt pyinstaller==6.22.3
    Assert-ExitCode
    $packages = "$stage\venv\Lib\site-packages"
    # IfcOpenShell loads codegen by filename and tries to regenerate a missing parser.
    & $venvPython -m PyInstaller --onedir --noupx --name IFSeeChecker --paths . `
        --workpath "$stage\work" --specpath $stage --distpath $stage `
        --collect-data xmlschema --collect-data ifcopenshell `
        --hidden-import ifcopenshell.express.rules.IFC4 `
        --add-data "$packages\ifctester\ids.xsd:ifctester" `
        --add-data "$packages\ifcopenshell\express\express_parser.py:ifcopenshell/express" `
        --add-data "$packages\ifcopenshell\express\codegen.py:ifcopenshell/express" checker\main.py
    Assert-ExitCode

    foreach ($case in 'pass', 'fail') {
        $job = "$stage\$case"
        New-Item -ItemType Directory -Path $job | Out-Null
        Copy-Item "examples\$case\model.ifc", "examples\$case\request.json", "examples\$case\requirements.ids" $job
        # Reproduce the sharing mode of the modeless review window on Windows.
        $lock = [IO.File]::OpenRead("$job\model.ifc")
        try {
            & "$stage\IFSeeChecker\IFSeeChecker.exe" $job
            Assert-ExitCode ([int]($case -eq 'fail'))
        } finally { $lock.Dispose() }
        $report = Get-Content -LiteralPath "$job\report.json" -Raw -Encoding UTF8 | ConvertFrom-Json
        $expectedStatus = if ($case -eq 'pass') { 'verified' } else { 'issues' }
        $hash = (Get-FileHash "$job\model.ifc" -Algorithm SHA256).Hash
        if ($report.status -ne $expectedStatus -or $report.sha256 -ne $hash -or $report.checks.Count -ne 5) {
            throw "Unexpected $case report."
        }
    }

    & $Iscc @defines "$PSScriptRoot\IFSee.iss"
    Assert-ExitCode
} finally {
    Pop-Location
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
}
