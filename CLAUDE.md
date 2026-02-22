# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

CruiseShare is a Windows 11 toolkit that normalizes IP packet TTL (Time-To-Live) values at the kernel level using WinDivert, primarily to bypass tethering detection on Disney Cruise Line ships. It requires Administrator privileges to run.

## Commands

**Install dependencies (one-time, run as Admin):**
```
powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1
```

**Run the application:**
```
# Full launcher menu (auto-elevates):
launch.bat

# Direct CLI:
python cruiseshare.py --ttl 128 --stats-interval 10 --log-file cruiseshare.log --verbose
```

**Test/verify TTL normalization:**
```
python test_ttl.py                 # Check pydivert/WinDivert driver loads
python test_ttl.py --live 30       # Capture and inspect 30s of forwarded traffic
python test_ttl.py --ping-test     # Print manual ping test instructions
```

**Setup hotspot only:**
```
powershell -NoProfile -ExecutionPolicy Bypass -File hotspot.ps1
```

## Architecture

The tool operates in two phases:

**Phase 1 — Hotspot setup (`hotspot.ps1`):** Detects the Wi-Fi adapter, writes SSID/password to the registry, enables IPv4 IP routing via registry and `netsh`, then starts the Windows Mobile Hotspot via WinRT `TetheringManager` (with `netsh wlan start hostednetwork` as fallback). Windows ICS (Internet Connection Sharing) then creates a virtual `Local Area Connection* N` adapter.

**Phase 2 — Packet normalization (`cruiseshare.py`):** Opens a WinDivert handle at `Layer.NETWORK_FORWARD`, which intercepts only forwarded packets (hotspot client traffic), not the laptop's own packets. Every intercepted packet has its IPv4 TTL and/or IPv6 Hop-Limit rewritten to the target value (default 128), then reinjected. IPv6 is also disabled on the ICS adapter to prevent OS fingerprinting via extension headers.

### Key design points

- `Layer.NETWORK_FORWARD` is critical — it captures only routed/forwarded traffic, leaving the host's own packets untouched.
- Stats tracking is done via `NormalizerStats` with a `threading.Lock`; a background thread prints summaries every N seconds.
- The normalizer loop runs on the main thread; `threading.Event` is used for graceful shutdown on SIGINT/SIGTERM.
- Logging uses dual handlers: file at DEBUG level, console at INFO (or DEBUG with `--verbose`).
- IPv6 adapter binding is toggled via PowerShell `Disable-NetAdapterBinding -ComponentID ms_tcpip6` and restored on exit.

### File roles

| File | Role |
|------|------|
| `cruiseshare.py` | Main WinDivert packet normalizer |
| `hotspot.ps1` | Windows Mobile Hotspot configurator |
| `install.ps1` | Python + pydivert one-time installer |
| `test_ttl.py` | Verification and diagnostics utility |
| `launch.bat` | Admin-elevating launcher with menu UI |

## Dependencies

- Python 3.8+
- `pydivert >= 2.1.0` (bundles the WinDivert kernel driver — no separate install)
- Windows 11, Administrator privileges
- PowerShell 5.0+
