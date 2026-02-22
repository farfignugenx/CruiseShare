# prepare_portable_bundle.ps1 — Build offline-friendly USB bundle assets
# =====================================================================
# Run this on an internet-connected Windows machine before your trip.
# It prepares:
#   - vendor/wheels/*   (Python dependency wheels)
#   - vendor/tools/*    (bundled Python installer)
# =====================================================================

param(
    [string]$ProjectRoot = $PSScriptRoot,
    [string]$PythonVersion = "3.12.3"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Write-OK([string]$m)   { Write-Host "[+] $m" -ForegroundColor Green }
function Write-Step([string]$m) { Write-Host "[*] $m" -ForegroundColor Yellow }
function Write-Warn([string]$m) { Write-Host "[!] $m" -ForegroundColor Red }

$projectRoot = (Resolve-Path $ProjectRoot).Path
$bootstrap = Join-Path $projectRoot "bootstrap.ps1"
$requirements = Join-Path $projectRoot "requirements.txt"
$wheelDir = Join-Path $projectRoot "vendor\\wheels"
$toolsDir = Join-Path $projectRoot "vendor\\tools"
$venvPython = Join-Path $projectRoot ".venv\\Scripts\\python.exe"
$manifest = Join-Path $projectRoot "vendor\\PORTABLE_MANIFEST.txt"

if (-not (Test-Path $bootstrap)) {
    Write-Warn "Missing bootstrap script: $bootstrap"
    exit 1
}
if (-not (Test-Path $requirements)) {
    Write-Warn "Missing requirements file: $requirements"
    exit 1
}

Write-Host ""
Write-Host "  CruiseShare Portable Bundle Builder" -ForegroundColor Cyan
Write-Host "  ===================================" -ForegroundColor Cyan
Write-Host ""

Write-Step "Ensuring local runtime exists..."
& $bootstrap -ProjectRoot $projectRoot
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
    Write-Warn "Bootstrap failed."
    exit 1
}

New-Item -ItemType Directory -Force -Path $wheelDir | Out-Null
New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null

Write-Step "Downloading dependency wheels into vendor/wheels..."
& $venvPython -m pip download -r $requirements -d $wheelDir
if ($LASTEXITCODE -ne 0) {
    Write-Warn "Failed to download wheels."
    exit 1
}
Write-OK "Dependency wheels downloaded."

$installerName = "python-$PythonVersion-amd64.exe"
$installerUrl = "https://www.python.org/ftp/python/$PythonVersion/$installerName"
$installerPath = Join-Path $toolsDir $installerName

if (-not (Test-Path $installerPath)) {
    Write-Step "Downloading Python installer: $installerName"
    Invoke-WebRequest -Uri $installerUrl -OutFile $installerPath -UseBasicParsing
    Write-OK "Python installer downloaded."
} else {
    Write-OK "Python installer already present."
}

# Keep a stable filename that bootstrap.ps1 expects.
Copy-Item -Force $installerPath (Join-Path $toolsDir "python-3.12.3-amd64.exe")

$wheelCount = (Get-ChildItem -Path $wheelDir -File | Measure-Object).Count
$toolCount = (Get-ChildItem -Path $toolsDir -File | Measure-Object).Count
$manifestLines = @(
    "CruiseShare Portable Bundle",
    "Built: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')",
    "Project: $projectRoot",
    "",
    "Wheels: $wheelCount",
    "Tools: $toolCount",
    "",
    "Contents:",
    (Get-ChildItem -Path (Join-Path $projectRoot "vendor") -Recurse -File |
        ForEach-Object { " - " + $_.FullName.Substring($projectRoot.Length + 1) })
)
$manifestLines | Set-Content -Path $manifest -Encoding UTF8

Write-Host ""
Write-OK "Portable assets ready."
Write-Host "  Copy this entire project folder to USB."
Write-Host "  On target machine: right-click launch.bat -> Run as administrator."
Write-Host ""
