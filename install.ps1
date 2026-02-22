# install.ps1 — CruiseShare easy installer
# ========================================
# Wrapper around bootstrap.ps1 so users can prepare runtime once.

param(
    [string]$ProjectRoot = $PSScriptRoot,
    [switch]$OfflineOnly
)

$ErrorActionPreference = "Stop"

$bootstrap = Join-Path $ProjectRoot "bootstrap.ps1"
if (-not (Test-Path $bootstrap)) {
    Write-Host "[!] bootstrap.ps1 not found in project root." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "  CruiseShare Installer" -ForegroundColor Cyan
Write-Host "  =====================" -ForegroundColor Cyan
Write-Host ""

& $bootstrap -ProjectRoot $ProjectRoot -OfflineOnly:$OfflineOnly
if ($LASTEXITCODE -ne 0) {
    Write-Host "[!] Installation failed." -ForegroundColor Red
    exit 1
}

Write-Host "[+] CruiseShare is ready. Run launch.bat as Administrator." -ForegroundColor Green
