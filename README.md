# CruiseShare — Disney Cruise Wi-Fi Hotspot Sharing Toolkit

A Windows 11 toolkit that uses kernel-level packet interception to bypass
the primary tethering detection method used on cruise ship networks.

---

## The Novel Technical Approach

Most guides suggest travel routers or VPNs. Both are unreliable on DCL ships.
This tool takes a different approach: **surgically fix the exact fingerprint
that gets tethering detected, directly in the Windows network stack**.

### How Tethering Detection Works

When your Windows laptop shares its Wi-Fi connection via Mobile Hotspot:

```
Phone (Android) ──► Windows ICS ──► Ship Wi-Fi ──► Ship Router

Phone sets TTL = 64
Windows ICS routes packet, decrements TTL by 1: TTL = 63
Ship router sees: TTL = 63 from a MAC that it knows belongs to Windows
```

A normal Windows machine sends packets with TTL = 128. But forwarded
hotspot packets arrive at the ship's router with TTL = 63 or 126, which is
inconsistent with the registered MAC address. That's the fingerprint.

### How CruiseShare Fixes It

```
┌─────────────────────────────────────────────────────────────────┐
│  Windows 11 Network Stack                                       │
│                                                                 │
│  [Hotspot Client] ──► [ICS NAT] ──► [FORWARD LAYER] ──► Ship  │
│                                            ▲                   │
│                                     WinDivert intercepts       │
│                                     TTL = 63 → 128 ✓          │
└─────────────────────────────────────────────────────────────────┘
```

**WinDivert's `NETWORK_FORWARD` layer** only intercepts packets being
*routed through* the machine — i.e., hotspot client traffic. The laptop's
own packets are never touched. Every forwarded packet gets its TTL
normalized to 128 before leaving the Wi-Fi adapter.

The ship's router sees: one MAC address, all packets TTL=128. No anomalies.

### Additional Fingerprints Addressed

| Detection Vector | CruiseShare Response |
|-----------------|---------------------|
| **IPv4 TTL inconsistency** | Normalized to 128 on FORWARD layer |
| **IPv6 Hop Limit inconsistency** | Normalized to 128 on FORWARD layer |
| **OS-specific IPv6 options** | IPv6 disabled on hotspot adapter |
| **Multiple IPs from one MAC** | ICS handles this (only laptop MAC visible) |
| **DHCP fingerprinting** | ICS DHCP is internal — ship never sees it |

---

## Files

| File | Purpose |
|------|---------|
| `launch.bat` | Main entry point (auto-elevates, bootstraps runtime, opens GUI) |
| `launcher_gui.py` | Button-based desktop UI for setup/run/verify tasks |
| `bootstrap.ps1` | Creates local `.venv` and installs dependencies (online/offline) |
| `prepare_portable_bundle.ps1` | Downloads offline assets for USB use (`vendor/wheels`, Python installer) |
| `install.ps1` | Simple wrapper around `bootstrap.ps1` |
| `hotspot.ps1` | Configure and start Windows Mobile Hotspot |
| `cruiseshare.py` | Main TTL normalizer (WinDivert NETWORK_FORWARD) |
| `test_ttl.py` | Verify normalization is working (run at home first!) |
| `requirements.txt` | Python dependencies |

---

## Quick Start

### Easiest Flow (USB or GitHub clone)

1. Copy this project folder to the PC (from USB or `git clone`).
2. Right-click `launch.bat` -> **Run as administrator**.
3. The launcher bootstraps Python dependencies automatically, then opens the GUI.
4. Click **One-Click Share**.
5. Connect your phone/tablet to the hotspot and browse.

### Prepare USB Offline Bundle (do this once at home with internet)

1. Run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\prepare_portable_bundle.ps1
   ```
2. Copy the entire project folder to USB.
3. On target PC, run `launch.bat` as admin.
4. If Python is missing, CruiseShare uses the bundled installer from `vendor/tools`.

---

## Command-Line Options

```
python cruiseshare.py [options]

  --ttl N              Target TTL value (default: 128, Windows standard)
                       Use 64 if the ship fingerprints 128 as anomalous
  --stats-interval N   Print stats every N seconds (default: 10)
  --no-ipv6-disable    Skip disabling IPv6 on hotspot adapter
  --log-file PATH      Log file location (default: cruiseshare.log)
  --log-max-mb N       Rotate log file after N MB (default: 10)
  --log-backups N      Keep N rotated logs (default: 5)
  --verbose            Print per-packet debug info
```

Hotspot setup script options:

```
powershell -ExecutionPolicy Bypass -File .\hotspot.ps1 [options]

  -AdapterName NAME    Use a specific active Wi-Fi adapter (recommended on multi-adapter PCs)
  -Interactive         Prompt to choose adapter instead of automatic routing-based selection
  -Band 2.4|5          Preferred hotspot band (default: 2.4)
```

---

## Troubleshooting

**"No forwarded packets captured" in test_ttl.py**
→ Mobile Hotspot is not enabled, or no device is connected to it.

**WinDivert error on startup**
→ Must run as Administrator. Right-click launch.bat → Run as administrator.

**Hotspot setup appears stuck in GUI**
→ Update to latest version. `hotspot.ps1` now defaults to non-interactive adapter selection.
  On complex systems, run manually with:
  `powershell -ExecutionPolicy Bypass -File .\hotspot.ps1 -AdapterName "<Wi-Fi adapter name>"`

**GUI does not open**
→ Run from terminal to see error details:
  `.venv\Scripts\python.exe launcher_gui.py`

**Hotspot clients connect but can't browse**
→ Verify IP routing is enabled:
  `netsh interface ipv4 show global` → check `Forwarding: enabled`
  If not: `netsh interface ipv4 set global forwarding=enabled`

**Cruiseshare.log shows packets but internet still slow**
→ This is expected. Cruise ship internet is slow regardless. CruiseShare
  only addresses detection, not bandwidth.

**Cruiseshare.log gets too large**
→ By default, logs now rotate at 10MB with 5 backups.
  For tighter limits, use `--log-max-mb 5 --log-backups 3`.
  Leave off `--verbose` unless debugging, because verbose mode logs each packet.

**TTL of 128 seems suspicious (Windows gives itself away)**
→ Change to `--ttl 64` which matches Linux/Android/macOS baseline.
  Either value is plausible; 128 matches the Windows laptop sending it.

---

## Publish to GitHub

Use these commands from the project folder:

```bash
git init
git add .
git commit -m "CruiseShare portable GUI launcher + USB offline bundle flow"
git branch -M main
git remote add origin https://github.com/<your-user>/<your-repo>.git
git push -u origin main
```

Then users can:

```bash
git clone https://github.com/<your-user>/<your-repo>.git
cd <your-repo>
```

and run `launch.bat` as administrator.

---

## Technical Notes

- **pydivert** provides Python bindings for [WinDivert](https://reqrypt.org/windivert.html),
  a Windows packet capture/redirect library. The kernel driver is bundled
  with pydivert — no separate installation.
- WinDivert's `NETWORK_FORWARD` layer hooks into `IpForwardReceiveDatagrams`
  in the Windows IP stack, firing after routing decisions but before
  physical transmission. This is why only forwarded (ICS) packets are
  intercepted, never the laptop's own traffic.
- ICS (Internet Connection Sharing) performs NAT, so the ship only ever
  sees the laptop's MAC address and IP. CruiseShare only needs to fix TTL.
- IPv6 is disabled on the hotspot adapter as a belt-and-suspenders measure.
  IPv6 extension headers carry OS-specific fingerprints, and disabling IPv6
  on the local hotspot prevents any IPv6 packets from even being generated
  by hotspot clients (they fall back to IPv4).

---

## Disclaimer

This tool is for personal and educational use. Review Disney Cruise Line's
Terms of Service before use. The single-device plan is sold as concurrent
access for one device; using this tool to share that access may violate
DCL's terms. Consider using DCL's official device-switching feature instead,
which is explicitly permitted and achieves similar cost savings.
