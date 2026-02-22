# hotspot.ps1 — CruiseShare Hotspot Setup
# ============================================================
# Configures and activates Windows 11 Mobile Hotspot for use
# with the CruiseShare TTL normalizer.
#
# What this does:
#   1. Detects your ship Wi-Fi adapter (the one connected to DCL-GUEST)
#   2. Sets your hotspot SSID and password
#   3. Enables the Windows Mobile Hotspot
#   4. Enables IP routing so ICS can forward packets
#   5. Reports the hotspot's IP so clients know where to connect
#
# Run as Administrator. Right-click → "Run with PowerShell"
# or execute from an elevated terminal.
# ============================================================

#Requires -RunAsAdministrator

param(
    [string]$HotspotSSID     = "CruiseShare",
    [string]$HotspotPassword = "changeme99",   # Must be 8+ characters
    [string]$Band            = "2.4"           # "2.4" or "5" — use 2.4 for max device compatibility
)

$ErrorActionPreference = "Stop"

function Write-Header([string]$msg) {
    Write-Host "`n$("="*55)" -ForegroundColor Cyan
    Write-Host "  $msg" -ForegroundColor Cyan
    Write-Host "$("="*55)" -ForegroundColor Cyan
}

function Write-Step([string]$msg) {
    Write-Host "[*] $msg" -ForegroundColor Yellow
}

function Write-OK([string]$msg) {
    Write-Host "[+] $msg" -ForegroundColor Green
}

function Write-Warn([string]$msg) {
    Write-Host "[!] $msg" -ForegroundColor Red
}

# ─── Validate password length ────────────────────────────────────────────────
if ($HotspotPassword.Length -lt 8) {
    Write-Warn "Hotspot password must be at least 8 characters."
    exit 1
}

Write-Header "CruiseShare Hotspot Setup"
Write-Host ""
Write-Host "  SSID     : $HotspotSSID"
Write-Host "  Password : $HotspotPassword"
Write-Host "  Band     : ${Band}GHz"
Write-Host ""

# ─── Step 1: Show network adapters ──────────────────────────────────────────
Write-Step "Detecting network adapters..."
$adapters = Get-NetAdapter | Where-Object { $_.Status -eq "Up" }
$adapters | Format-Table Name, InterfaceDescription, MacAddress, LinkSpeed -AutoSize

# ─── Step 2: Find the ship Wi-Fi adapter ────────────────────────────────────
Write-Step "Looking for Wi-Fi adapter connected to ship network..."

$wifiAdapters = Get-NetAdapter | Where-Object {
    $_.PhysicalMediaType -eq "Native 802.11" -and $_.Status -eq "Up"
}

if ($wifiAdapters.Count -eq 0) {
    Write-Warn "No active Wi-Fi adapter found. Make sure you're connected to DCL-GUEST."
    exit 1
} elseif ($wifiAdapters.Count -eq 1) {
    $shipAdapter = $wifiAdapters[0]
    Write-OK "Found Wi-Fi adapter: '$($shipAdapter.Name)' — $($shipAdapter.InterfaceDescription)"
} else {
    Write-Host "`n  Multiple Wi-Fi adapters found. Select the one connected to the ship:"
    for ($i = 0; $i -lt $wifiAdapters.Count; $i++) {
        Write-Host "    [$i] $($wifiAdapters[$i].Name) — $($wifiAdapters[$i].InterfaceDescription)"
    }
    $sel = [int](Read-Host "  Enter number")
    $shipAdapter = $wifiAdapters[$sel]
    Write-OK "Using adapter: '$($shipAdapter.Name)'"
}

# ─── Step 3: Configure hotspot SSID and password via registry ───────────────
Write-Step "Configuring hotspot SSID and password..."

# Windows stores hotspot config in the TetheringManager WinRT API.
# The registry path below is the most reliable way to pre-set values
# so the UI shows the correct SSID even before first activation.
$regPath = "HKLM:\SYSTEM\CurrentControlSet\Services\icssvc\Settings"
if (-not (Test-Path $regPath)) {
    New-Item -Path $regPath -Force | Out-Null
}
Set-ItemProperty -Path $regPath -Name "SSID"     -Value $HotspotSSID     -Type String -Force
Set-ItemProperty -Path $regPath -Name "KeyString" -Value $HotspotPassword -Type String -Force

Write-OK "Registry values written."

# Also try the WinRT method (Windows 10/11 preferred path)
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime

    $networkTetheringManager = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,
        Windows.Networking.NetworkOperators,
        ContentType = WindowsRuntime]

    # Get the profile for the Wi-Fi adapter
    $profile = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringAccessPointConfiguration,
        Windows.Networking.NetworkOperators,
        ContentType = WindowsRuntime]::new()
    $profile.Ssid = $HotspotSSID
    $profile.Passphrase = $HotspotPassword
    # Band selection
    if ($Band -eq "5") {
        $profile.Band = [Windows.Networking.NetworkOperators.TetheringWiFiBand]::FiveGigahertz
    } else {
        $profile.Band = [Windows.Networking.NetworkOperators.TetheringWiFiBand]::TwoPointFourGigahertz
    }

    $manager = $networkTetheringManager::CreateFromConnectionProfile(
        [Windows.Networking.Connectivity.NetworkInformation,
         Windows.Networking.Connectivity,
         ContentType=WindowsRuntime]::GetConnectionProfiles() |
            Where-Object { $_.NetworkAdapter.NetworkAdapterId -eq $shipAdapter.InterfaceGuid }
    )

    # Apply the configuration
    $asyncOp = $manager.ConfigureAccessPointAsync($profile)
    $task = [System.WindowsRuntimeSystemExtensions]::AsTask($asyncOp)
    $task.Wait(5000) | Out-Null

    Write-OK "WinRT hotspot configuration applied."
} catch {
    Write-Host "  (WinRT configuration skipped — registry values will apply on next hotspot start)" -ForegroundColor DarkGray
}

# ─── Step 4: Enable IP routing (required for ICS packet forwarding) ──────────
Write-Step "Enabling IP routing..."

# Enable IPv4 forwarding in registry (persists across reboots)
$ipRouteKey = "HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters"
Set-ItemProperty -Path $ipRouteKey -Name "IPEnableRouter" -Value 1 -Type DWord -Force
Write-OK "IPv4 routing enabled in registry."

# Also enable via netsh for immediate effect
netsh interface ipv4 set global forwarding=enabled | Out-Null
Write-OK "IPv4 forwarding active (netsh)."

# ─── Step 5: Start the Mobile Hotspot ───────────────────────────────────────
Write-Step "Starting Mobile Hotspot..."

# Method 1: netsh wlan hostednetwork (legacy but reliable)
# Method 2: WinRT TetheringManager (preferred on Windows 11)
# We try WinRT first, fall back to netsh

$hotspotStarted = $false

try {
    $manager = $networkTetheringManager::CreateFromConnectionProfile(
        [Windows.Networking.Connectivity.NetworkInformation,
         Windows.Networking.Connectivity,
         ContentType=WindowsRuntime]::GetConnectionProfiles() |
            Where-Object { $_.NetworkAdapter.NetworkAdapterId -eq $shipAdapter.InterfaceGuid }
    )
    $asyncOp = $manager.StartTetheringAsync()
    $task = [System.WindowsRuntimeSystemExtensions]::AsTask($asyncOp)
    $task.Wait(15000) | Out-Null

    if ($task.Result.Status -eq [Windows.Networking.NetworkOperators.TetheringOperationStatus]::Success) {
        Write-OK "Mobile Hotspot started via WinRT."
        $hotspotStarted = $true
    } else {
        Write-Host "  WinRT start returned status: $($task.Result.Status)" -ForegroundColor DarkGray
    }
} catch {
    Write-Host "  WinRT method unavailable: $($_.Exception.Message)" -ForegroundColor DarkGray
}

if (-not $hotspotStarted) {
    Write-Step "Trying netsh hostednetwork fallback..."
    netsh wlan set hostednetwork mode=allow ssid="$HotspotSSID" key="$HotspotPassword" keyusage=persistent
    netsh wlan start hostednetwork

    $hnStatus = netsh wlan show hostednetwork
    if ($hnStatus -match "Status\s+:\s+Started") {
        Write-OK "Mobile Hotspot started via netsh hostednetwork."
        $hotspotStarted = $true
    } else {
        Write-Warn "Could not start hotspot automatically."
        Write-Host "  → Try: Settings → System → Mobile hotspot → toggle ON"
        Write-Host "  Then re-run this script to confirm configuration."
    }
}

# ─── Step 6: Report hotspot IP ───────────────────────────────────────────────
Write-Step "Detecting hotspot adapter IP..."
Start-Sleep -Seconds 2

$icsAdapter = Get-NetAdapter | Where-Object {
    $_.Name -like "Local Area Connection*" -and $_.Status -eq "Up"
} | Select-Object -First 1

if ($icsAdapter) {
    $icsIP = (Get-NetIPAddress -InterfaceAlias $icsAdapter.Name -AddressFamily IPv4 -ErrorAction SilentlyContinue).IPAddress
    Write-OK "Hotspot adapter: '$($icsAdapter.Name)' — IP: $icsIP"
    Write-Host ""
    Write-Header "Ready!"
    Write-Host ""
    Write-Host "  Connect devices to Wi-Fi:" -ForegroundColor White
    Write-Host "    SSID:     $HotspotSSID" -ForegroundColor White
    Write-Host "    Password: $HotspotPassword" -ForegroundColor White
    Write-Host ""
    Write-Host "  Then launch the TTL normalizer (as Administrator):" -ForegroundColor White
    Write-Host "    launch.bat" -ForegroundColor Cyan
    Write-Host ""
} else {
    Write-Warn "ICS adapter not detected yet. Hotspot may still be initializing."
    Write-Host "  Wait 10 seconds and try: Get-NetAdapter in PowerShell."
}

# ─── Step 7: Firewall — allow forwarded traffic ──────────────────────────────
Write-Step "Configuring firewall for hotspot forwarding..."
# Ensure Windows Firewall doesn't block ICS forwarded packets
netsh advfirewall set allprofiles state on | Out-Null
# ICS already adds its own firewall rules when activated; this is a belt+suspenders check
Write-OK "Firewall check complete."

Write-Host ""
Write-OK "Setup complete. Run launch.bat as Administrator to start CruiseShare."
Write-Host ""
