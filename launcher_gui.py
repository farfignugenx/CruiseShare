#!/usr/bin/env python3
"""CruiseShare GUI launcher for one-click operations on Windows."""

import ctypes
import os
import queue
import signal
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox
from tkinter import scrolledtext
from tkinter import ttk

ROOT = os.path.dirname(os.path.abspath(__file__))


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class CruiseShareGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("CruiseShare Launcher")
        self.root.geometry("900x620")

        self.output_queue = queue.Queue()
        self.active_process = None
        self.busy = False

        self._build_ui()
        self._poll_output_queue()

        if os.name != "nt":
            self._append("[!] This launcher is intended for Windows.\n")
        if not is_admin():
            self._append("[!] Not running as Administrator. Some actions will fail.\n")

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill=tk.BOTH, expand=True)

        title = ttk.Label(main, text="CruiseShare Easy Launcher", font=("Segoe UI", 16, "bold"))
        title.pack(anchor="w")

        subtitle = ttk.Label(
            main,
            text="USB + GitHub friendly. Use the buttons below to configure hotspot, run sharing, and verify traffic.",
        )
        subtitle.pack(anchor="w", pady=(2, 10))

        button_bar = ttk.Frame(main)
        button_bar.pack(fill=tk.X, pady=(0, 10))

        self.btn_one_click = ttk.Button(button_bar, text="One-Click Share", command=self.one_click_share)
        self.btn_one_click.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_start = ttk.Button(button_bar, text="Start CruiseShare", command=self.start_normalizer)
        self.btn_start.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_stop = ttk.Button(button_bar, text="Stop CruiseShare", command=self.stop_normalizer, state=tk.DISABLED)
        self.btn_stop.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_verify = ttk.Button(button_bar, text="Verify TTL (20s)", command=self.verify_ttl)
        self.btn_verify.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_bundle = ttk.Button(button_bar, text="Prepare USB Offline Bundle", command=self.prepare_bundle)
        self.btn_bundle.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_diag = ttk.Button(button_bar, text="Diagnostics", command=self.run_diagnostics)
        self.btn_diag.pack(side=tk.LEFT, padx=(0, 8))

        self.status_var = tk.StringVar(value="Ready")
        status_label = ttk.Label(main, textvariable=self.status_var)
        status_label.pack(anchor="w", pady=(0, 6))

        self.output = scrolledtext.ScrolledText(main, wrap=tk.WORD, font=("Consolas", 10))
        self.output.pack(fill=tk.BOTH, expand=True)
        self.output.configure(state=tk.DISABLED)

        footer = ttk.Frame(main)
        footer.pack(fill=tk.X, pady=(10, 0))

        clear_btn = ttk.Button(footer, text="Clear Output", command=self.clear_output)
        clear_btn.pack(side=tk.LEFT)

        close_btn = ttk.Button(footer, text="Close", command=self.on_close)
        close_btn.pack(side=tk.RIGHT)

    def _append(self, text):
        self.output.configure(state=tk.NORMAL)
        self.output.insert(tk.END, text)
        self.output.see(tk.END)
        self.output.configure(state=tk.DISABLED)

    def _poll_output_queue(self):
        try:
            while True:
                line = self.output_queue.get_nowait()
                self._append(line)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_output_queue)

    def _set_busy(self, busy, label="Ready"):
        self.busy = busy
        self.status_var.set(label)
        state = tk.DISABLED if busy else tk.NORMAL
        if self.active_process is None:
            self.btn_start.configure(state=state)
            self.btn_one_click.configure(state=state)
        self.btn_verify.configure(state=state)
        self.btn_bundle.configure(state=state)
        self.btn_diag.configure(state=state)

    def _stream_process_output(self, proc):
        try:
            for line in proc.stdout:
                self.output_queue.put(line)
        except Exception as exc:
            self.output_queue.put(f"[!] Output stream error: {exc}\n")

    def _run_blocking_command(self, label, cmd, on_complete=None):
        if self.busy:
            messagebox.showinfo("Busy", "Another task is already running.")
            return
        self._set_busy(True, label)
        self.output_queue.put(f"\n[*] {label}\n")

        def worker():
            rc = -1
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=ROOT,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                for line in proc.stdout:
                    self.output_queue.put(line)
                rc = proc.wait()
            except Exception as exc:
                self.output_queue.put(f"[!] Failed to run command: {exc}\n")
            finally:
                self.root.after(0, lambda: self._on_blocking_done(label, rc, on_complete))

        threading.Thread(target=worker, daemon=True).start()

    def _on_blocking_done(self, label, rc, on_complete):
        if rc == 0:
            self.output_queue.put(f"[+] {label} completed successfully.\n")
        else:
            self.output_queue.put(f"[!] {label} failed (exit {rc}).\n")
        self._set_busy(False, "Ready")

        if on_complete is not None:
            on_complete(rc)

    def _start_normalizer_process(self):
        if self.active_process is not None and self.active_process.poll() is None:
            messagebox.showinfo("Already running", "CruiseShare is already running.")
            return

        cmd = [
            sys.executable,
            os.path.join(ROOT, "cruiseshare.py"),
            "--ttl",
            "128",
            "--stats-interval",
            "10",
            "--log-file",
            os.path.join(ROOT, "cruiseshare.log"),
        ]

        self.output_queue.put("\n[*] Starting CruiseShare normalizer...\n")
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            self.active_process = subprocess.Popen(
                cmd,
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                creationflags=creationflags,
            )
        except Exception as exc:
            self.output_queue.put(f"[!] Failed to start CruiseShare: {exc}\n")
            self.active_process = None
            return

        self.btn_stop.configure(state=tk.NORMAL)
        self.btn_start.configure(state=tk.DISABLED)
        self.btn_one_click.configure(state=tk.DISABLED)
        self.status_var.set("CruiseShare running")

        threading.Thread(target=self._stream_process_output, args=(self.active_process,), daemon=True).start()
        threading.Thread(target=self._wait_for_normalizer_exit, daemon=True).start()

    def _wait_for_normalizer_exit(self):
        if self.active_process is None:
            return
        rc = self.active_process.wait()

        def update_ui():
            prefix = "[+]" if rc == 0 else "[!]"
            self.output_queue.put(f"\n{prefix} CruiseShare exited with code {rc}.\n")
            self.active_process = None
            self.btn_stop.configure(state=tk.DISABLED)
            self.btn_start.configure(state=tk.NORMAL)
            self.btn_one_click.configure(state=tk.NORMAL)
            self.status_var.set("Ready")

        self.root.after(0, update_ui)

    def one_click_share(self):
        cmd = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            os.path.join(ROOT, "hotspot.ps1"),
        ]

        def after_hotspot(rc):
            if rc != 0:
                answer = messagebox.askyesno(
                    "Hotspot setup failed",
                    "Hotspot setup returned an error. Start CruiseShare anyway?",
                )
                if not answer:
                    return
            self._start_normalizer_process()

        self._run_blocking_command("Configuring hotspot", cmd, on_complete=after_hotspot)

    def start_normalizer(self):
        self._start_normalizer_process()

    def stop_normalizer(self):
        if self.active_process is None or self.active_process.poll() is not None:
            self.active_process = None
            self.btn_stop.configure(state=tk.DISABLED)
            self.status_var.set("Ready")
            return

        self.output_queue.put("\n[*] Stopping CruiseShare...\n")
        sent_signal = False
        try:
            if os.name == "nt":
                win_signal = getattr(signal, "CTRL_BREAK_EVENT", None)
                if win_signal is not None:
                    self.active_process.send_signal(win_signal)
                    sent_signal = True
            if not sent_signal:
                self.active_process.send_signal(signal.SIGINT)
                sent_signal = True
        except Exception:
            try:
                self.active_process.terminate()
                sent_signal = True
            except Exception as exc:
                self.output_queue.put(f"[!] Failed to stop process cleanly: {exc}\n")

        if sent_signal:
            self.root.after(8000, self._force_stop_if_still_running)

    def _force_stop_if_still_running(self):
        proc = self.active_process
        if proc is None or proc.poll() is not None:
            return

        self.output_queue.put("[!] Graceful stop timed out. Forcing process termination...\n")
        try:
            proc.terminate()
        except Exception as exc:
            self.output_queue.put(f"[!] Forced terminate failed: {exc}\n")

    def verify_ttl(self):
        cmd = [sys.executable, os.path.join(ROOT, "test_ttl.py"), "--live", "20"]
        self._run_blocking_command("Running TTL verifier", cmd)

    def prepare_bundle(self):
        cmd = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            os.path.join(ROOT, "prepare_portable_bundle.ps1"),
            "-ProjectRoot",
            ROOT,
        ]
        self._run_blocking_command("Preparing offline USB bundle", cmd)

    def run_diagnostics(self):
        ps_command = (
            "Get-NetAdapter | Format-Table Name, Status, PhysicalMediaType, LinkSpeed -AutoSize; "
            "Write-Host ''; "
            "netsh wlan show interfaces | Select-String 'SSID|Signal|Receive rate|Transmit rate'; "
            "Write-Host ''; "
            "Get-NetIPAddress -AddressFamily IPv4 | "
            "Where-Object { $_.InterfaceAlias -like 'Local Area*' } | "
            "Format-Table InterfaceAlias, IPAddress"
        )
        cmd = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            ps_command,
        ]
        self._run_blocking_command("Running diagnostics", cmd)

    def clear_output(self):
        self.output.configure(state=tk.NORMAL)
        self.output.delete("1.0", tk.END)
        self.output.configure(state=tk.DISABLED)

    def on_close(self):
        if self.active_process is not None and self.active_process.poll() is None:
            if not messagebox.askyesno(
                "CruiseShare is running",
                "CruiseShare is still running. Stop it and exit?",
            ):
                return
            self.stop_normalizer()
            self.status_var.set("Stopping CruiseShare before exit...")
            self.root.after(200, self._close_when_stopped)
            return
        self.root.destroy()

    def _close_when_stopped(self):
        if self.active_process is not None and self.active_process.poll() is None:
            self.root.after(200, self._close_when_stopped)
            return
        self.root.destroy()


def main():
    app = tk.Tk()
    gui = CruiseShareGUI(app)
    app.protocol("WM_DELETE_WINDOW", gui.on_close)
    app.mainloop()


if __name__ == "__main__":
    main()
