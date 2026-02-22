# bootstrap.ps1 — CruiseShare local runtime bootstrapper
# ======================================================
# Creates/uses a project-local virtual environment and installs dependencies.
# Supports online install or offline wheel-cache install from vendor/wheels.
# ======================================================

param(
    [string]$ProjectRoot = $PSScriptRoot,
    [switch]$OfflineOnly,
    [switch]$SkipPipUpgrade
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Write-OK([string]$m)   { Write-Host "[+] $m" -ForegroundColor Green }
function Write-Step([string]$m) { Write-Host "[*] $m" -ForegroundColor Yellow }
function Write-Warn([string]$m) { Write-Host "[!] $m" -ForegroundColor Red }

function Resolve-Python {
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($null -ne $py) {
        return @{ Cmd = $py.Source; PrefixArgs = @("-3") }
    }

    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($null -ne $python) {
        return @{ Cmd = $python.Source; PrefixArgs = @() }
    }

    return $null
}

$projectRoot = (Resolve-Path $ProjectRoot).Path
$venvPath = Join-Path $projectRoot ".venv"
$venvPython = Join-Path $venvPath "Scripts\\python.exe"
$requirements = Join-Path $projectRoot "requirements.txt"
$wheelDir = Join-Path $projectRoot "vendor\\wheels"
$bundledInstaller = Join-Path $projectRoot "vendor\\tools\\python-3.12.3-amd64.exe"

Write-Host ""
Write-Host "  CruiseShare Bootstrap" -ForegroundColor Cyan
Write-Host "  =====================" -ForegroundColor Cyan
Write-Host ""

if (-not (Test-Path $requirements)) {
    Write-Warn "Missing requirements file at: $requirements"
    exit 1
}

if (-not (Test-Path $venvPython)) {
    $pyInfo = Resolve-Python
    if ($null -eq $pyInfo -and (Test-Path $bundledInstaller)) {
        Write-Step "Python not found. Running bundled Python installer..."
        Start-Process -FilePath $bundledInstaller -ArgumentList "/quiet InstallAllUsers=1 PrependPath=1 Include_pip=1" -Wait
        $pyInfo = Resolve-Python
    }

    if ($null -eq $pyInfo) {
        Write-Warn "Python 3 not found."
        Write-Host "  Option A (recommended): run prepare_portable_bundle.ps1 on your home PC"
        Write-Host "  so this folder includes vendor/tools/python-3.12.3-amd64.exe"
        Write-Host "  Option B: install Python from https://www.python.org/downloads/windows/"
        exit 1
    }

    Write-Step "Creating local virtual environment (.venv)..."
    & $pyInfo.Cmd @($pyInfo.PrefixArgs + @("-m", "venv", $venvPath))
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
        Write-Warn "Failed to create virtual environment."
        exit 1
    }
    Write-OK "Virtual environment created."
} else {
    Write-OK "Using existing virtual environment."
}

if (-not $SkipPipUpgrade) {
    Write-Step "Updating pip/setuptools/wheel in local environment..."
    & $venvPython -m pip install --upgrade pip setuptools wheel --quiet
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "pip upgrade failed. Continuing anyway."
    }
}

$installed = $false
if (Test-Path $wheelDir) {
    Write-Step "Installing dependencies from local wheel cache: $wheelDir"
    & $venvPython -m pip install --no-index --find-links $wheelDir -r $requirements
    if ($LASTEXITCODE -eq 0) {
        $installed = $true
        Write-OK "Installed dependencies from local wheel cache."
    } elseif ($OfflineOnly) {
        Write-Warn "Offline-only mode requested and local wheel install failed."
        exit 1
    } else {
        Write-Warn "Local wheel install failed. Falling back to internet install."
    }
}

if (-not $installed) {
    if ($OfflineOnly) {
        Write-Warn "Offline-only mode requested but vendor/wheels is missing."
        exit 1
    }

    Write-Step "Installing dependencies from internet..."
    & $venvPython -m pip install -r $requirements
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "Dependency installation failed."
        exit 1
    }
    Write-OK "Dependencies installed from internet."
}

Write-Step "Verifying pydivert import..."
& $venvPython -c "import pydivert; print(f'pydivert {pydivert.__version__} OK')"
if ($LASTEXITCODE -ne 0) {
    Write-Warn "Verification failed: unable to import pydivert."
    exit 1
}

Write-Host ""
Write-OK "CruiseShare runtime is ready."
Write-Host ""
exit 0
