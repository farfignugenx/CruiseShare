#!/usr/bin/env python3
"""
CruiseShare - Windows 11 Wi-Fi Hotspot Tethering Detection Bypass
================================================================
Novel approach: WinDivert NETWORK_FORWARD layer TTL normalization.

HOW DETECTION WORKS (and why this beats it):
  When Windows ICS forwards a hotspot client's packet to the ship network:
    1. Client (Android/iOS) sends packet with TTL = 64
    2. Windows ICS NATs the packet (source IP -> laptop's IP) and routes it
    3. Windows DECREMENTS TTL by 1 as part of IP routing: TTL = 63
    4. Ship's router sees TTL = 63 from a "Windows laptop" (which should be 128)
    5. Detection: inconsistent TTL values from same MAC address = tethering caught

  This script uses WinDivert's NETWORK_FORWARD layer to intercept ONLY the
  forwarded packets (hotspot client traffic) — never the laptop's own traffic —
  and normalizes every TTL to 128 before they leave the Wi-Fi adapter.

  Result: Ship's router sees nothing but TTL=128 packets from one MAC. No
  anomalies. No inconsistency. No fingerprint.

SECONDARY FIXES ALSO APPLIED:
  - IPv6 Hop Limit normalization (same attack vector as IPv4 TTL)
  - Disabling IPv6 on the hotspot adapter (prevents OS fingerprinting via
    IPv6 extension headers and RA options that differ per OS)
  - Stats display for monitoring

REQUIREMENTS:
  - Python 3.8+
  - pydivert (pip install pydivert)
  - WinDivert driver (bundled with pydivert)
  - Run as Administrator
  - Windows ICS / Mobile Hotspot must be enabled (run hotspot.ps1 first)

Author: CruiseShare Project
"""

import sys
import os
import time
import ctypes
import logging
import threading
import argparse
import subprocess
import signal
from logging.handlers import RotatingFileHandler
from collections import defaultdict

# ─── Dependency check ────────────────────────────────────────────────────────

def check_dependencies():
    """Verify all required packages are available."""
    missing = []
    try:
        import pydivert
    except ImportError:
        missing.append("pydivert")
    if missing:
        print(f"[!] Missing packages: {', '.join(missing)}")
        print(f"    Run: pip install {' '.join(missing)}")
        sys.exit(1)

def is_admin():
    """Check if running as Administrator (required for WinDivert)."""
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False

# ─── Logging setup ───────────────────────────────────────────────────────────

def setup_logging(
    log_file: str = "cruiseshare.log",
    verbose: bool = False,
    log_max_mb: float = 10.0,
    log_backups: int = 5,
):
    """Configure dual logging with rotation and safer default levels."""
    log_dir = os.path.dirname(os.path.abspath(log_file))
    os.makedirs(log_dir, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    # Avoid duplicate handlers if setup_logging is called more than once.
    root.handlers.clear()

    max_bytes = max(int(log_max_mb * 1024 * 1024), 1024 * 1024)
    backup_count = max(int(log_backups), 1)

    # File handler defaults to INFO to keep logs compact.
    fh = RotatingFileHandler(
        log_file,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    fh.setLevel(logging.DEBUG if verbose else logging.INFO)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)-5s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    ))
    root.addHandler(fh)

    # Console handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.DEBUG if verbose else logging.INFO)
    ch.setFormatter(logging.Formatter("[%(levelname)-5s] %(message)s"))
    root.addHandler(ch)

    return logging.getLogger("cruiseshare")

# ─── TTL / Hop-Limit normalizer ──────────────────────────────────────────────

class NormalizerStats:
    """Thread-safe packet statistics tracker."""

    def __init__(self):
        self.lock = threading.Lock()
        self.total_packets = 0
        self.ipv4_normalized = 0
        self.ipv6_normalized = 0
        self.unchanged = 0          # Already at target TTL
        self.start_time = time.time()

    def record(self, *, ipv4: bool = False, ipv6: bool = False, unchanged: bool = False):
        with self.lock:
            self.total_packets += 1
            if ipv4:
                self.ipv4_normalized += 1
            elif ipv6:
                self.ipv6_normalized += 1
            elif unchanged:
                self.unchanged += 1

    def summary(self) -> dict:
        with self.lock:
            elapsed = time.time() - self.start_time
            return {
                "elapsed_sec":      round(elapsed, 1),
                "total_packets":    self.total_packets,
                "ipv4_normalized":  self.ipv4_normalized,
                "ipv6_normalized":  self.ipv6_normalized,
                "unchanged":        self.unchanged,
                "pps":              round(self.total_packets / max(elapsed, 1), 1),
            }


def run_normalizer(
    target_ttl: int = 128,
    stats: NormalizerStats = None,
    stop_event: threading.Event = None,
    logger: logging.Logger = None,
):
    """
    Core loop: intercept forwarded IP packets and normalize TTL/Hop-Limit.

    WinDivert Layer.NETWORK_FORWARD:
        Captures packets that are being ROUTED through the Windows networking
        stack — i.e., packets that entered on one interface and are being
        forwarded out another.  This is EXACTLY the hotspot client traffic.
        The laptop's own inbound/outbound packets are untouched.

    Filter "true":
        Match every packet on the FORWARD layer. We could narrow with
        "ip.TTL != {target_ttl}", but matching all and checking in Python
        is safer and avoids filter recompilation on TTL value changes.

    Shutdown design:
        The blocking recv() call lives in a daemon thread so the main thread
        stays in Python code (stop_event.wait with a short timeout) and can
        receive signals normally.  When stop_event fires, the main thread
        closes the WinDivert handle, which causes WinDivertRecv to return with
        an error and lets the daemon thread exit cleanly.
    """
    import pydivert

    if logger is None:
        logger = logging.getLogger("normalizer")
    if stats is None:
        stats = NormalizerStats()
    if stop_event is None:
        stop_event = threading.Event()

    logger.info(f"Opening WinDivert on NETWORK_FORWARD layer (target TTL={target_ttl})")

    # _wd holds the open handle so we can close it from the main thread on shutdown.
    _wd = [None]
    _exc = [None]
    _thread_done = threading.Event()

    def _loop():
        try:
            with pydivert.WinDivert("true", layer=pydivert.Layer.NETWORK_FORWARD) as wd:
                _wd[0] = wd
                logger.info("WinDivert driver loaded. Normalizer active.")
                while not stop_event.is_set():
                    try:
                        packet = wd.recv()
                    except Exception as e:
                        if stop_event.is_set():
                            break
                        logger.warning(f"recv() error: {e}")
                        continue

                    # IPv4: TTL field
                    if packet.ipv4 is not None:
                        original_ttl = packet.ipv4.ttl
                        if original_ttl != target_ttl:
                            packet.ipv4.ttl = target_ttl
                            logger.debug(
                                f"IPv4 TTL {original_ttl} → {target_ttl} "
                                f"src={packet.ipv4.src_addr} dst={packet.ipv4.dst_addr}"
                            )
                            stats.record(ipv4=True)
                        else:
                            stats.record(unchanged=True)

                    # IPv6: Hop Limit field (same concept as TTL)
                    elif packet.ipv6 is not None:
                        original_hl = packet.ipv6.hop_limit
                        if original_hl != target_ttl:
                            packet.ipv6.hop_limit = target_ttl
                            logger.debug(
                                f"IPv6 HopLimit {original_hl} → {target_ttl} "
                                f"src={packet.ipv6.src_addr} dst={packet.ipv6.dst_addr}"
                            )
                            stats.record(ipv6=True)
                        else:
                            stats.record(unchanged=True)

                    # Reinject packet (modified or not — we must reinject everything
                    # we intercepted, or those packets are dropped)
                    try:
                        wd.send(packet)
                    except Exception as e:
                        logger.warning(f"send() error (packet dropped): {e}")

        except Exception as e:
            _exc[0] = e
            logger.error(f"WinDivert fatal error: {e}")
        finally:
            logger.info("WinDivert closed. Normalizer stopped.")
            _thread_done.set()

    t = threading.Thread(target=_loop, daemon=True, name="normalizer-loop")
    t.start()

    # Main thread waits here with short timeouts so Python can process signals
    # (SIGINT from Ctrl+C) between each wait() call.
    while not stop_event.wait(timeout=0.1):
        # If worker initialization/crash failed, stop immediately and bubble
        # the error to caller instead of hanging forever.
        if _exc[0] is not None:
            stop_event.set()
            break
        # Defensive: if the worker exits unexpectedly without setting stop_event,
        # don't block forever in the main thread.
        if _thread_done.is_set():
            break

    # Closing the handle interrupts any in-progress recv() in the daemon thread.
    if _wd[0] is not None:
        try:
            _wd[0].close()
        except Exception:
            pass

    t.join(timeout=5)

    # Propagate worker fatal errors so callers can fail fast and report.
    if _exc[0] is not None:
        raise _exc[0]


# ─── IPv6 on hotspot adapter ─────────────────────────────────────────────────

def manage_hotspot_ipv6(disable: bool, logger: logging.Logger):
    """
    Disable or re-enable IPv6 on the Local Area Connection* (ICS hotspot)
    adapter. ICS creates a virtual adapter named 'Local Area Connection* N'.

    Why disable? IPv6 Router Advertisements, DHCPv6, and extension headers
    carry OS-specific option sets that differ between Windows, iOS, Android.
    Disabling IPv6 on the hotspot side prevents these from reaching the ship
    network even if a client sends them, eliminating that fingerprint vector.
    """
    action = "Disabling" if disable else "Re-enabling"
    logger.info(f"{action} IPv6 on hotspot adapter(s)...")

    # Find ICS adapter names (typically 'Local Area Connection* 1' etc.)
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-NetAdapter | Where-Object { $_.Name -like 'Local Area Connection*' } | Select-Object -ExpandProperty Name"],
            capture_output=True, text=True, timeout=10
        )
        adapters = [a.strip() for a in result.stdout.strip().splitlines() if a.strip()]
    except Exception as e:
        logger.warning(f"Could not enumerate hotspot adapters: {e}")
        return

    if not adapters:
        logger.warning("No ICS adapter found. Hotspot may not be enabled yet.")
        return

    ps_action = "Disable" if disable else "Enable"
    for adapter in adapters:
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f'{ps_action}-NetAdapterBinding -Name "{adapter}" -ComponentID ms_tcpip6'],
                capture_output=True, timeout=10, check=True
            )
            logger.info(f"  IPv6 {ps_action}d on '{adapter}'")
        except subprocess.CalledProcessError as e:
            logger.warning(f"  Failed to modify IPv6 on '{adapter}': {e}")


# ─── Stats display thread ─────────────────────────────────────────────────────

def stats_display_loop(
    stats: NormalizerStats,
    interval: float = 5.0,
    stop_event: threading.Event = None,
    logger: logging.Logger = None,
):
    """Print a live stats summary every N seconds."""
    if logger is None:
        logger = logging.getLogger("stats")
    while not stop_event.is_set():
        stop_event.wait(interval)
        if stop_event.is_set():
            break
        s = stats.summary()
        logger.info(
            f"Stats | uptime={s['elapsed_sec']}s | "
            f"total={s['total_packets']} | "
            f"ipv4_fixed={s['ipv4_normalized']} | "
            f"ipv6_fixed={s['ipv6_normalized']} | "
            f"already_ok={s['unchanged']} | "
            f"pps={s['pps']}"
        )


# ─── Hotspot detection helper ─────────────────────────────────────────────────

def check_hotspot_enabled(logger: logging.Logger) -> bool:
    """Warn if the Windows Mobile Hotspot doesn't appear to be running."""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-NetConnectionProfile).InterfaceAlias"],
            capture_output=True, text=True, timeout=10
        )
        # Check for ICS adapter
        ics_result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-NetAdapter | Where-Object { $_.Name -like 'Local Area Connection*' } | "
             "Where-Object { $_.Status -eq 'Up' } | Measure-Object | Select-Object -ExpandProperty Count"],
            capture_output=True, text=True, timeout=10
        )
        count = ics_result.stdout.strip()
        if count == "0" or count == "":
            logger.warning(
                "No active ICS adapter detected. Mobile Hotspot may not be running. "
                "Run hotspot.ps1 first, or enable hotspot in Windows Settings."
            )
            return False
        else:
            logger.info(f"ICS adapter detected (count={count}). Hotspot appears active.")
            return True
    except Exception as e:
        logger.warning(f"Could not verify hotspot status: {e}")
        return True  # Proceed anyway


# ─── Entry point ─────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="CruiseShare: TTL normalization for Windows hotspot tethering bypass",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Basic usage (TTL=128, Windows default)
  python cruiseshare.py

  # Custom TTL value (64 = Linux/Android default)
  python cruiseshare.py --ttl 64

  # Verbose mode — logs every packet modification
  python cruiseshare.py --verbose

  # Skip IPv6 disable on hotspot adapter
  python cruiseshare.py --no-ipv6-disable
        """
    )
    parser.add_argument(
        "--ttl", type=int, default=128,
        help="Target TTL value to normalize all forwarded packets to. "
             "128 = Windows (default, matches the laptop). "
             "64 = Linux/macOS. (default: 128)"
    )
    parser.add_argument(
        "--stats-interval", type=float, default=10.0,
        help="How often (seconds) to print packet stats (default: 10)"
    )
    parser.add_argument(
        "--no-ipv6-disable", action="store_true",
        help="Skip disabling IPv6 on the hotspot adapter"
    )
    parser.add_argument(
        "--log-file", type=str, default="cruiseshare.log",
        help="Path to log file (default: cruiseshare.log)"
    )
    parser.add_argument(
        "--log-max-mb", type=float, default=10.0,
        help="Rotate log file after this many MB (default: 10)"
    )
    parser.add_argument(
        "--log-backups", type=int, default=5,
        help="How many rotated log files to retain (default: 5)"
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Print per-packet debug info to console"
    )
    args = parser.parse_args()

    # ── Admin check ──────────────────────────────────────────────────────────
    if not is_admin():
        print("[!] CruiseShare must run as Administrator (required for WinDivert).")
        print("    Right-click launch.bat → 'Run as administrator'")
        sys.exit(1)

    # ── Setup ────────────────────────────────────────────────────────────────
    check_dependencies()
    logger = setup_logging(
        log_file=args.log_file,
        verbose=args.verbose,
        log_max_mb=args.log_max_mb,
        log_backups=args.log_backups,
    )

    print("\n" + "="*60)
    print("  CruiseShare — Wi-Fi Hotspot TTL Normalizer")
    print("="*60)
    print(f"  Target TTL:       {args.ttl} (Windows default = 128)")
    print(f"  Layer:            NETWORK_FORWARD (forwarded packets only)")
    print(f"  IPv6 disable:     {'skip' if args.no_ipv6_disable else 'yes (on hotspot adapter)'}")
    print(f"  Log file:         {args.log_file}")
    print(f"  Log rotation:     {args.log_max_mb}MB x {args.log_backups} backups")
    print(f"  File log level:   {'DEBUG' if args.verbose else 'INFO'}")
    print(f"  Stats interval:   every {args.stats_interval}s")
    print("="*60)
    print("\n[*] Starting... (Ctrl+C to stop)\n")

    # ── Hotspot check ────────────────────────────────────────────────────────
    check_hotspot_enabled(logger)

    # ── Disable IPv6 on hotspot adapter ─────────────────────────────────────
    if not args.no_ipv6_disable:
        manage_hotspot_ipv6(disable=True, logger=logger)

    # ── Shared state ─────────────────────────────────────────────────────────
    stats = NormalizerStats()
    stop_event = threading.Event()

    # ── Graceful shutdown ─────────────────────────────────────────────────────
    def handle_signal(sig, frame):
        print("\n\n[*] Shutdown signal received. Cleaning up...")
        stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    # ── Stats thread ─────────────────────────────────────────────────────────
    stats_thread = threading.Thread(
        target=stats_display_loop,
        kwargs=dict(
            stats=stats,
            interval=args.stats_interval,
            stop_event=stop_event,
            logger=logger,
        ),
        daemon=True,
        name="stats-display"
    )
    stats_thread.start()

    # ── Main normalizer (blocks here until stop_event) ───────────────────────
    try:
        run_normalizer(
            target_ttl=args.ttl,
            stats=stats,
            stop_event=stop_event,
            logger=logger,
        )
    except Exception as e:
        logger.error(f"Normalizer crashed: {e}")
    finally:
        stop_event.set()

    # ── Restore IPv6 on hotspot adapter ─────────────────────────────────────
    if not args.no_ipv6_disable:
        manage_hotspot_ipv6(disable=False, logger=logger)

    # ── Final stats ──────────────────────────────────────────────────────────
    s = stats.summary()
    print("\n" + "─"*50)
    print("  Final Statistics")
    print("─"*50)
    print(f"  Runtime:          {s['elapsed_sec']}s")
    print(f"  Total packets:    {s['total_packets']}")
    print(f"  IPv4 normalized:  {s['ipv4_normalized']}")
    print(f"  IPv6 normalized:  {s['ipv6_normalized']}")
    print(f"  Already correct:  {s['unchanged']}")
    print(f"  Avg throughput:   {s['pps']} pkt/s")
    print("─"*50)
    print("\n[+] CruiseShare stopped cleanly.\n")


if __name__ == "__main__":
    main()
