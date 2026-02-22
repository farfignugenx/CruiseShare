#!/usr/bin/env python3
"""
test_ttl.py — CruiseShare TTL Normalization Verifier
====================================================
Run this BEFORE getting on the ship to confirm the normalizer is working.

What it does:
  1. Checks that pydivert loads correctly
  2. Intercepts a small burst of your own traffic and inspects TTL values
  3. (If hotspot is active) Pings from a hotspot client and verifies that
     forwarded packets arrive with TTL=128 rather than TTL=63/127

Usage:
  python test_ttl.py                  # Basic import/driver check
  python test_ttl.py --live 30        # Capture 30 seconds of real traffic
  python test_ttl.py --ping-test      # Instructions for manual ping test

Must run as Administrator.
"""

import sys
import os
import ctypes
import time
import argparse
import subprocess
import threading
from collections import Counter, defaultdict


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


def check_import():
    """Verify pydivert loads and WinDivert driver is accessible."""
    print("[*] Testing pydivert import...")
    try:
        import pydivert
        print(f"[+] pydivert imported OK — version: {pydivert.__version__}")
    except ImportError:
        print("[!] pydivert not installed. Run: pip install pydivert")
        sys.exit(1)

    print("[*] Testing WinDivert driver access...")
    try:
        import pydivert
        # Open and immediately close — this loads the kernel driver
        with pydivert.WinDivert("false") as wd:  # "false" matches no packets
            pass
        print("[+] WinDivert driver loaded successfully.")
    except Exception as e:
        print(f"[!] WinDivert driver error: {e}")
        print("    Make sure you're running as Administrator.")
        sys.exit(1)


def capture_ttl_values(duration: int):
    """
    Capture NETWORK_FORWARD packets for `duration` seconds and report
    all observed TTL values, grouped by source IP.

    This lets you see:
    - Packets from hotspot clients (before normalization) would show TTL=63/127
    - After normalization, everything should show TTL=128
    """
    import pydivert

    print(f"\n[*] Capturing FORWARD-layer traffic for {duration} seconds...")
    print("    (Connect a device to your hotspot and browse to generate traffic)")
    print("    Press Ctrl+C to stop early.\n")

    ttl_by_src = defaultdict(Counter)
    packet_count = 0
    stop = threading.Event()

    def capture_loop():
        nonlocal packet_count
        try:
            with pydivert.WinDivert("true", layer=pydivert.Layer.NETWORK_FORWARD) as wd:
                while not stop.is_set():
                    try:
                        pkt = wd.recv()
                    except Exception:
                        continue
                    if pkt.ipv4:
                        ttl_by_src[pkt.ipv4.src_addr][pkt.ipv4.ttl] += 1
                        packet_count += 1
                    elif pkt.ipv6:
                        ttl_by_src[f"[{pkt.ipv6.src_addr}]"][pkt.ipv6.hop_limit] += 1
                        packet_count += 1
                    wd.send(pkt)  # Must reinject!
        except Exception as e:
            print(f"\n[!] Capture error: {e}")

    t = threading.Thread(target=capture_loop, daemon=True)
    t.start()

    try:
        for remaining in range(duration, 0, -1):
            print(f"\r    {remaining}s remaining... ({packet_count} packets captured)", end="", flush=True)
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n[*] Interrupted early.")

    stop.set()
    t.join(timeout=3)
    print(f"\n\n[*] Capture complete: {packet_count} forwarded packets.\n")

    if not ttl_by_src:
        print("[!] No forwarded packets captured.")
        print("    Verify: Is Windows Mobile Hotspot enabled?")
        print("    Verify: Is a device connected to your hotspot and generating traffic?")
        return

    print(f"{'Source IP':<30} {'TTL Values (count)'}")
    print("-" * 60)
    for src, ttl_counter in sorted(ttl_by_src.items()):
        ttl_str = ", ".join(f"TTL={ttl}({count})" for ttl, count in sorted(ttl_counter.items()))
        status = ""
        # Check if all TTLs are 128 (normalized) or not
        if set(ttl_counter.keys()) == {128}:
            status = "  [OK] NORMALIZED"
        elif any(t < 125 for t in ttl_counter.keys()):
            status = "  [!!] NEEDS NORMALIZATION (cruiseshare.py not running?)"
        print(f"  {src:<28} {ttl_str}{status}")

    print()
    all_128 = all(
        set(counter.keys()) == {128}
        for counter in ttl_by_src.values()
    )
    if all_128:
        print("[+] ALL packets show TTL=128. Normalization is working correctly.")
        print("    The ship's router will see consistent TTL values from your laptop's MAC.")
    else:
        print("[!] Some packets have non-128 TTL values.")
        print("    Start cruiseshare.py (via launch.bat) and re-run this test.")


def show_ping_instructions():
    """Print manual ping test instructions."""
    # Detect hotspot IP
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-NetIPAddress -AddressFamily IPv4 | "
         "Where-Object { $_.InterfaceAlias -like 'Local Area Connection*' } | "
         "Select-Object -ExpandProperty IPAddress"],
        capture_output=True, text=True, timeout=10
    )
    hotspot_ip = result.stdout.strip() or "192.168.137.1 (typical)"

    print(f"""
Manual Ping Test - Verifying TTL Normalization
===============================================

Setup:
  1. Enable Windows Mobile Hotspot (run hotspot.ps1 or Settings -> Mobile hotspot)
  2. Connect a phone/tablet to the hotspot
  3. In TWO separate admin terminals:
       Terminal A: python cruiseshare.py          <- TTL normalizer
       Terminal B: python test_ttl.py --live 20   <- this verification

On your phone, ping the hotspot gateway:
  Android: Open a terminal app -> ping {hotspot_ip}
  iOS:     Use Ping Lite app   -> ping {hotspot_ip}

What you should see in Terminal B:

  BEFORE running cruiseshare.py:
    192.168.137.100    TTL=63(40), TTL=64(10)   <- Android default 64, minus 1 hop
    192.168.137.101    TTL=126(30), TTL=127(5)  <- iOS default 128, minus 2 hops

  AFTER running cruiseshare.py:
    192.168.137.100    TTL=128(50)  [OK] NORMALIZED
    192.168.137.101    TTL=128(35)  [OK] NORMALIZED

The ship's router only ever sees TTL=128, matching a Windows laptop's behavior.
No TTL anomalies = no tethering fingerprint.
""")


def main():
    parser = argparse.ArgumentParser(
        description="CruiseShare TTL normalization verifier"
    )
    parser.add_argument(
        "--live", type=int, metavar="SECONDS",
        help="Capture and analyze FORWARD-layer TTL values for N seconds"
    )
    parser.add_argument(
        "--ping-test", action="store_true",
        help="Show instructions for a manual ping-based TTL verification test"
    )
    args = parser.parse_args()

    if not is_admin():
        print("[!] Must run as Administrator (required for WinDivert).")
        sys.exit(1)

    check_import()

    if args.live:
        capture_ttl_values(args.live)
    elif args.ping_test:
        show_ping_instructions()
    else:
        print("\n[+] Basic checks passed. Try:")
        print("    python test_ttl.py --live 30       # Live TTL capture")
        print("    python test_ttl.py --ping-test     # Manual ping test guide")


if __name__ == "__main__":
    main()
