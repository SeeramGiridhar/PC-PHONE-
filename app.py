import json
import os
import re
import signal
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

import qrcode
from PIL import ImageTk

from server_core import (
    HTTP_PORT,
    build_scrcpy_args,
    create_control_server,
    find_tools,
    get_local_ip,
    start_discovery_responder,
)

CONFIG_FILE = Path(__file__).parent / "config.json"
SCRCPY_EXE, ADB_EXE = find_tools()


class PhoneMirrorApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Phone Mirror Pro")
        self.root.geometry("460x855")
        self.root.resizable(False, False)
        self.root.configure(bg="#0F172A")

        self.scrcpy_proc: subprocess.Popen[bytes] | None = None
        self.active_serial: str | None = None
        self.manual_disconnect = False
        self.shared_files: list[Path] = []
        self.is_recording = False

        style = ttk.Style()
        style.theme_use("clam")

        main = tk.Frame(root, bg="#0F172A", padx=18, pady=14)
        main.pack(fill="both", expand=True)

        # Header
        tk.Label(
            main, text="Phone Mirror Pro", font=("Segoe UI", 16, "bold"),
            fg="#F8FAFC", bg="#0F172A"
        ).pack(anchor="w")
        tk.Label(
            main, text="Fast Wireless Mirroring, File Share & Remote Control",
            font=("Segoe UI", 9), fg="#94A3B8", bg="#0F172A"
        ).pack(anchor="w", pady=(0, 12))

        # Primary Action Row
        btn_row = tk.Frame(main, bg="#0F172A")
        btn_row.pack(fill="x")
        tk.Button(
            btn_row, text="⚡ One-Click Wireless",
            font=("Segoe UI", 10, "bold"), bg="#10B981", fg="#FFFFFF",
            activebackground="#059669", activeforeground="#FFFFFF",
            relief="flat", pady=10, cursor="hand2",
            command=self.launch_one_click_wireless
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))

        tk.Button(
            btn_row, text="⏹ Disconnect",
            font=("Segoe UI", 10, "bold"), bg="#EF4444", fg="#FFFFFF",
            activebackground="#DC2626", activeforeground="#FFFFFF",
            relief="flat", pady=10, cursor="hand2", width=13,
            command=self.stop_mirroring
        ).pack(side="left")

        tk.Button(
            main, text="🔌 Open Phone Screen (Auto / USB)",
            font=("Segoe UI", 9, "bold"), bg="#2563EB", fg="#FFFFFF",
            activebackground="#1D4ED8", activeforeground="#FFFFFF",
            relief="flat", pady=7, cursor="hand2",
            command=self.launch_auto
        ).pack(fill="x", pady=(8, 10))

        # Options Card
        opt_card = tk.Frame(main, bg="#1E293B", padx=12, pady=10)
        opt_card.pack(fill="x", pady=(0, 10))

        self.on_top_var = tk.BooleanVar(value=True)
        self.screen_off_var = tk.BooleanVar(value=False)
        self.audio_var = tk.BooleanVar(value=True)
        self.stay_awake_var = tk.BooleanVar(value=True)
        self.auto_reconnect_var = tk.BooleanVar(value=True)
        self.quality_var = tk.StringVar(value="720p")

        chk_row1 = tk.Frame(opt_card, bg="#1E293B")
        chk_row1.pack(fill="x")
        tk.Checkbutton(
            chk_row1, text="Always on top", variable=self.on_top_var,
            fg="#E2E8F0", bg="#1E293B", selectcolor="#0F172A",
            activebackground="#1E293B", activeforeground="#E2E8F0", font=("Segoe UI", 9)
        ).pack(side="left")
        tk.Checkbutton(
            chk_row1, text="Turn off phone screen (-S)", variable=self.screen_off_var,
            fg="#E2E8F0", bg="#1E293B", selectcolor="#0F172A",
            activebackground="#1E293B", activeforeground="#E2E8F0", font=("Segoe UI", 9)
        ).pack(side="left", padx=(12, 0))

        chk_row2 = tk.Frame(opt_card, bg="#1E293B")
        chk_row2.pack(fill="x", pady=(4, 0))
        tk.Checkbutton(
            chk_row2, text="Forward audio", variable=self.audio_var,
            fg="#E2E8F0", bg="#1E293B", selectcolor="#0F172A",
            activebackground="#1E293B", activeforeground="#E2E8F0", font=("Segoe UI", 9)
        ).pack(side="left")

        tk.Label(chk_row2, text="Quality:", fg="#CBD5E1", bg="#1E293B", font=("Segoe UI", 9)).pack(side="left", padx=(18, 6))
        ttk.Combobox(
            chk_row2, textvariable=self.quality_var, values=["480p", "720p", "1080p"],
            state="readonly", width=8
        ).pack(side="left")

        chk_row3 = tk.Frame(opt_card, bg="#1E293B")
        chk_row3.pack(fill="x", pady=(4, 0))
        tk.Checkbutton(
            chk_row3, text="Keep phone awake", variable=self.stay_awake_var,
            fg="#E2E8F0", bg="#1E293B", selectcolor="#0F172A",
            activebackground="#1E293B", activeforeground="#E2E8F0", font=("Segoe UI", 9)
        ).pack(side="left")
        tk.Checkbutton(
            chk_row3, text="Auto-reconnect if dropped", variable=self.auto_reconnect_var,
            fg="#E2E8F0", bg="#1E293B", selectcolor="#0F172A",
            activebackground="#1E293B", activeforeground="#E2E8F0", font=("Segoe UI", 9)
        ).pack(side="left", padx=(12, 0))

        # Quick Tools Row (Screenshot, Record, Send File)
        tools_row = tk.Frame(main, bg="#0F172A")
        tools_row.pack(fill="x", pady=(0, 10))
        tk.Button(
            tools_row, text="📸 Screenshot",
            font=("Segoe UI", 9, "bold"), bg="#334155", fg="#F8FAFC",
            activebackground="#475569", relief="flat", pady=7, cursor="hand2",
            command=self.take_screenshot
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.record_btn = tk.Button(
            tools_row, text="🎥 Record Screen",
            font=("Segoe UI", 9, "bold"), bg="#334155", fg="#F8FAFC",
            activebackground="#475569", relief="flat", pady=7, cursor="hand2",
            command=self.toggle_record
        )
        self.record_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

        tk.Button(
            tools_row, text="📤 Send File",
            font=("Segoe UI", 9, "bold"), bg="#334155", fg="#F8FAFC",
            activebackground="#475569", relief="flat", pady=7, cursor="hand2",
            command=self.send_file_to_phone
        ).pack(side="left", fill="x", expand=True)

        # Phone Navigation Controls Row (works even if touch injection is blocked)
        nav_row = tk.Frame(main, bg="#0F172A")
        nav_row.pack(fill="x", pady=(0, 10))
        for label, keycode in [("⬅ Back", "4"), ("🏠 Home", "3"), ("▢ Recents", "187"), ("💡 Wake", "224")]:
            tk.Button(
                nav_row, text=label,
                font=("Segoe UI", 9, "bold"), bg="#1E293B", fg="#E2E8F0",
                activebackground="#334155", relief="flat", pady=6, cursor="hand2",
                command=lambda kc=keycode, lbl=label: self.send_phone_key(kc, lbl)
            ).pack(side="left", fill="x", expand=True, padx=(0, 6 if keycode != "224" else 0))

        # Manual Wireless Debugging
        card = tk.Frame(main, bg="#1E293B", padx=12, pady=10)
        card.pack(fill="x", pady=(0, 10))

        tk.Label(
            card, text="Manual Wireless Debugging (Optional)", font=("Segoe UI", 9, "bold"),
            fg="#E2E8F0", bg="#1E293B"
        ).pack(anchor="w", pady=(0, 6))

        row = tk.Frame(card, bg="#1E293B")
        row.pack(fill="x")
        tk.Label(row, text="IP:", fg="#CBD5E1", bg="#1E293B", font=("Segoe UI", 9)).pack(side="left")
        self.ip_var = tk.StringVar(value="192.168.137.165")
        tk.Entry(
            row, textvariable=self.ip_var, width=15, bg="#0F172A", fg="#F8FAFC",
            insertbackground="#F8FAFC", relief="flat", font=("Segoe UI", 9)
        ).pack(side="left", padx=(6, 8), ipady=3)

        tk.Label(row, text="Port:", fg="#CBD5E1", bg="#1E293B", font=("Segoe UI", 9)).pack(side="left")
        self.port_var = tk.StringVar()
        tk.Entry(
            row, textvariable=self.port_var, width=7, bg="#0F172A", fg="#F8FAFC",
            insertbackground="#F8FAFC", relief="flat", font=("Segoe UI", 9)
        ).pack(side="left", padx=(6, 8), ipady=3)

        tk.Button(
            row, text="Connect", font=("Segoe UI", 9, "bold"),
            bg="#0EA5E9", fg="#FFFFFF", relief="flat", padx=10, pady=3,
            cursor="hand2", command=self.launch_wireless
        ).pack(side="left", fill="x", expand=True)

        # First-time wireless pairing row
        pair_row = tk.Frame(card, bg="#1E293B")
        pair_row.pack(fill="x", pady=(8, 0))
        tk.Label(pair_row, text="Pair IP:Port:", fg="#94A3B8", bg="#1E293B", font=("Segoe UI", 8)).pack(side="left")
        self.pair_addr_var = tk.StringVar()
        tk.Entry(
            pair_row, textvariable=self.pair_addr_var, width=18, bg="#0F172A", fg="#F8FAFC",
            insertbackground="#F8FAFC", relief="flat", font=("Segoe UI", 8)
        ).pack(side="left", padx=(4, 6), ipady=2)
        tk.Label(pair_row, text="Code:", fg="#94A3B8", bg="#1E293B", font=("Segoe UI", 8)).pack(side="left")
        self.pair_code_var = tk.StringVar()
        tk.Entry(
            pair_row, textvariable=self.pair_code_var, width=7, bg="#0F172A", fg="#F8FAFC",
            insertbackground="#F8FAFC", relief="flat", font=("Segoe UI", 8)
        ).pack(side="left", padx=(4, 6), ipady=2)
        tk.Button(
            pair_row, text="Pair", font=("Segoe UI", 8, "bold"),
            bg="#8B5CF6", fg="#FFFFFF", relief="flat", padx=8, pady=2,
            cursor="hand2", command=self.pair_device
        ).pack(side="left", fill="x", expand=True)

        # QR Code Card
        qr_frame = tk.Frame(main, bg="#1E293B", padx=10, pady=10)
        qr_frame.pack(fill="x", pady=(0, 10))
        self.qr_label = tk.Label(qr_frame, bg="#1E293B")
        self.qr_label.pack(side="left")

        qr_info = tk.Frame(qr_frame, bg="#1E293B", padx=12)
        qr_info.pack(side="left", fill="both", expand=True)
        tk.Label(
            qr_info, text="Auto-Discover / QR Connect", font=("Segoe UI", 10, "bold"),
            fg="#F8FAFC", bg="#1E293B"
        ).pack(anchor="w")
        self.qr_info_var = tk.StringVar()
        tk.Label(
            qr_info, textvariable=self.qr_info_var,
            font=("Segoe UI", 8), fg="#94A3B8", bg="#1E293B", justify="left"
        ).pack(anchor="w", pady=(4, 4))
        tk.Button(
            qr_info, text="🔄 Refresh IP / QR", font=("Segoe UI", 8, "bold"),
            bg="#334155", fg="#F8FAFC", relief="flat", padx=8, pady=2,
            cursor="hand2", command=self.refresh_qr
        ).pack(side="left" if False else "top", anchor="w")

        tk.Button(
            qr_info, text="🛡 Allow Firewall (Ports 8765/8766)", font=("Segoe UI", 8, "bold"),
            bg="#0F766E", fg="#F8FAFC", relief="flat", padx=8, pady=2,
            cursor="hand2", command=self.setup_firewall
        ).pack(anchor="w", pady=(4, 0))
        self.refresh_qr()

        # Status bar
        self.status_var = tk.StringVar(value="Ready (Auto-discovery active)")
        tk.Label(
            main, textvariable=self.status_var, fg="#38BDF8",
            bg="#0F172A", font=("Segoe UI", 9), wraplength=420, justify="left"
        ).pack(anchor="w")

        self._start_background_services()

    def setup_firewall(self) -> None:
        ps = (
            "New-NetFirewallRule -DisplayName 'PhoneMirror HTTP 8765' -Direction Inbound -Protocol TCP -LocalPort 8765 -Action Allow -ErrorAction SilentlyContinue; "
            "New-NetFirewallRule -DisplayName 'PhoneMirror UDP 8766' -Direction Inbound -Protocol UDP -LocalPort 8766 -Action Allow -ErrorAction SilentlyContinue"
        )
        try:
            subprocess.Popen(
                ["powershell", "-Command", f"Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -Command {ps}'"]
            )
            self.set_status("Firewall rule prompt opened (click Yes).")
        except OSError as exc:
            self.set_status(f"Firewall setup error: {exc}")

    def refresh_qr(self) -> None:
        local_ip = get_local_ip()
        qr_url = f"http://{local_ip}:{HTTP_PORT}/connect"
        qr_img = qrcode.make(qr_url).resize((120, 120))
        self.qr_photo = ImageTk.PhotoImage(qr_img)
        self.qr_label.config(image=self.qr_photo)
        self.qr_info_var.set(
            f"IP: {local_ip} | Port: {HTTP_PORT}\n\nOpen Phone Mirror Remote:\n• Auto-detects laptop on Wi-Fi\n• Or tap 'Scan QR on Laptop'"
        )

    def set_status(self, msg: str) -> None:
        self.root.after(0, lambda: self.status_var.set(msg))

    def _set_clipboard(self, text: str) -> None:
        done = threading.Event()

        def apply() -> None:
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(text)
                self.root.update()
            finally:
                done.set()

        self.root.after(0, apply)
        done.wait(timeout=0.5)

    def _get_clipboard(self) -> str:
        result: list[str] = [""]
        done = threading.Event()

        def read() -> None:
            try:
                result[0] = self.root.clipboard_get()
            except tk.TclError:
                result[0] = ""
            finally:
                done.set()

        self.root.after(0, read)
        done.wait(timeout=1.0)
        return result[0]

    def _is_mirroring(self) -> bool:
        return self.scrcpy_proc is not None and self.scrcpy_proc.poll() is None

    def stop_mirroring(self) -> None:
        self.manual_disconnect = True
        if self._is_mirroring() and self.scrcpy_proc is not None:
            if self.is_recording and os.name == "nt":
                try:
                    self.scrcpy_proc.send_signal(signal.CTRL_BREAK_EVENT)
                    self.scrcpy_proc.wait(timeout=4)
                except Exception:
                    self.scrcpy_proc.terminate()
            else:
                self.scrcpy_proc.terminate()
            self.scrcpy_proc = None
        self.is_recording = False
        self.root.after(0, lambda: self.record_btn.config(text="🎥 Record Screen", bg="#334155"))
        self.set_status("Mirroring disconnected")

    def _run_adb(self, *adb_args: str, text: bool = True) -> subprocess.CompletedProcess[Any] | None:
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            return subprocess.run([ADB_EXE, *adb_args], capture_output=True, text=text, creationflags=flags)
        except (FileNotFoundError, OSError) as exc:
            self.set_status(f"ADB not found or failed: {exc}")
            return None

    def _start_scrcpy(self, serial: str | None = None, record_path: str | None = None, retry: int = 0) -> bool:
        self.manual_disconnect = False
        if self._is_mirroring() and self.scrcpy_proc is not None:
            self.scrcpy_proc.terminate()
        self.active_serial = serial
        args = build_scrcpy_args(
            SCRCPY_EXE,
            serial=serial,
            always_on_top=self.on_top_var.get(),
            turn_off_screen=self.screen_off_var.get(),
            audio=self.audio_var.get(),
            quality=self.quality_var.get(),
            record_path=record_path,
            stay_awake=self.stay_awake_var.get(),
        )
        try:
            flags = 0
            if os.name == "nt":
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | subprocess.CREATE_NEW_PROCESS_GROUP
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
            self.scrcpy_proc = proc

            def watch() -> None:
                _, err = proc.communicate()
                if self.manual_disconnect:
                    return
                if proc.returncode not in (0, None):
                    err_txt = err.decode(errors="ignore").strip().splitlines()
                    msg = err_txt[-1] if err_txt else "scrcpy disconnected"
                    if self.auto_reconnect_var.get() and serial and retry < 10 and not record_path:
                        delay = 1.5 if retry < 3 else 3.0
                        self.set_status(f"Connection dropped ({msg}). Reconnecting ({retry + 1}/10)...")
                        time.sleep(delay)
                        if not self.manual_disconnect:
                            self._run_adb("reconnect", "offline")
                            self._run_adb("connect", serial)
                            self._start_scrcpy(serial, retry=retry + 1)
                        return
                    self.set_status(f"scrcpy error: {msg}")
                elif self.scrcpy_proc is proc:
                    self.set_status("Mirroring closed (Ready)")

            def keepalive() -> None:
                while not self.manual_disconnect and self.scrcpy_proc is proc and proc.poll() is None:
                    time.sleep(10)
                    if serial and self.scrcpy_proc is proc and proc.poll() is None:
                        res = self._run_adb("-s", serial, "shell", "echo", "ok")
                        if res is not None and res.returncode != 0:
                            self._run_adb("reconnect", "offline")
                            self._run_adb("connect", serial)

            threading.Thread(target=watch, daemon=True).start()
            if serial:
                threading.Thread(target=keepalive, daemon=True).start()
            return True
        except (FileNotFoundError, OSError) as exc:
            self.scrcpy_proc = None
            self.set_status(f"scrcpy not found or failed: {exc}")
            return False

    def pair_device(self) -> None:
        addr = self.pair_addr_var.get().strip()
        code = self.pair_code_var.get().strip()
        if not addr or not code:
            messagebox.showwarning("Missing Info", "Enter Phone Pair IP:Port and 6-digit Pairing Code.")
            return

        def run() -> None:
            self.set_status(f"Pairing with {addr}...")
            res = self._run_adb("pair", addr, code)
            if res is None:
                return
            out = (res.stdout + res.stderr).strip()
            if "successfully paired" in out.lower():
                self.set_status("Paired! Now click ⚡ One-Click Wireless.")
                self.launch_one_click_wireless()
            else:
                self.set_status(f"Pair failed: {out or 'Check Pair IP:Port & Code'}")

        threading.Thread(target=run, daemon=True).start()

    def launch_auto(self) -> None:
        def run() -> None:
            self.set_status("Launching scrcpy...")
            if self._start_scrcpy():
                self.set_status("Phone mirror started")

        threading.Thread(target=run, daemon=True).start()

    def launch_wireless(self) -> None:
        ip = self.ip_var.get().strip()
        port = self.port_var.get().strip()
        if not ip or not port:
            messagebox.showwarning("Missing Info", "Please enter both IP and Wireless Debugging Port.")
            return
        target = f"{ip}:{port}"

        def run() -> None:
            self.set_status(f"Connecting to {target}...")
            res = self._run_adb("connect", target)
            if res is None:
                return
            out = (res.stdout + res.stderr).strip()
            if "connected" not in out.lower():
                self.set_status(f"Failed: {out or 'Check IP/Port'}")
                return
            self._save_config(ip, port)
            if self._start_scrcpy(target):
                self.set_status(f"Mirroring {target}...")

        threading.Thread(target=run, daemon=True).start()

    def _save_config(self, ip: str, port: str) -> None:
        try:
            CONFIG_FILE.write_text(json.dumps({"ip": ip, "port": port}))
        except OSError:
            pass

    def launch_one_click_wireless(self, opts: dict[str, Any] | None = None) -> None:
        if opts:
            self.root.after(0, lambda: (
                self.screen_off_var.set(bool(opts.get("turn_off_screen", False))),
                self.audio_var.set(bool(opts.get("audio", True))),
                self.quality_var.set(str(opts.get("quality", "1080p"))),
            ))

        def run() -> None:
            self.set_status("Checking connected devices...")
            self._run_adb("reconnect", "offline")
            devs_res = self._run_adb("devices")
            if devs_res is None:
                return
            devs = devs_res.stdout
            for line in devs.splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2 and parts[1] == "device" and (":" in parts[0] or "._adb-tls-connect." in parts[0]):
                    if self._start_scrcpy(parts[0]):
                        self.set_status(f"Mirroring {parts[0]}...")
                    return

            self.set_status("Scanning Wi-Fi for phone (mDNS)...")
            mdns_res = self._run_adb("mdns", "services")
            mdns = mdns_res.stdout if mdns_res else ""
            for line in mdns.splitlines():
                if "_adb-tls-connect._tcp" in line:
                    m = re.search(r"(\d+\.\d+\.\d+\.\d+:\d+)", line)
                    if m:
                        target = m.group(1)
                        res = self._run_adb("connect", target)
                        if res and "connected" in (res.stdout + res.stderr).lower():
                            ip, port = target.split(":", 1)
                            self.root.after(0, lambda: (self.ip_var.set(ip), self.port_var.set(port)))
                            self._save_config(ip, port)
                            if self._start_scrcpy(target):
                                self.set_status(f"Mirroring {target}...")
                            return

            for line in devs.splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2 and parts[1] == "device" and ":" not in parts[0]:
                    self.set_status("USB found! Enabling wireless mode...")
                    self._run_adb("-s", parts[0], "tcpip", "5555")
                    time.sleep(1.5)
                    ip_res = self._run_adb("-s", parts[0], "shell", "ip", "route")
                    ip_out = ip_res.stdout if ip_res else ""
                    m = re.search(r"src\s+(\d+\.\d+\.\d+\.\d+)", ip_out)
                    if m:
                        ip = m.group(1)
                        target = f"{ip}:5555"
                        for _ in range(3):
                            res = self._run_adb("connect", target)
                            if res and "connected" in (res.stdout + res.stderr).lower():
                                self.root.after(0, lambda: (self.ip_var.set(ip), self.port_var.set("5555")))
                                self._save_config(ip, "5555")
                                if self._start_scrcpy(target):
                                    self.set_status(f"Mirroring {target} (you can unplug USB)...")
                                return
                            time.sleep(1.0)

            if CONFIG_FILE.exists():
                try:
                    cfg = json.loads(CONFIG_FILE.read_text())
                    ip, port = cfg.get("ip", ""), cfg.get("port", "")
                    for candidate_port in [p for p in (port, "5555") if p]:
                        if ip:
                            target = f"{ip}:{candidate_port}"
                            self.set_status(f"Trying saved {target}...")
                            res = self._run_adb("connect", target)
                            if res and "connected" in (res.stdout + res.stderr).lower():
                                if self._start_scrcpy(target):
                                    self.set_status(f"Mirroring {target}...")
                                return
                except Exception:
                    pass

            self.set_status("No phone found. Turn on Wireless Debugging or plug USB once.")

        threading.Thread(target=run, daemon=True).start()

    def send_phone_key(self, keycode: str, label: str) -> None:
        def run() -> None:
            args: list[str] = []
            if self.active_serial:
                args.extend(["-s", self.active_serial])
            args.extend(["shell", "input", "keyevent", keycode])
            res = self._run_adb(*args)
            if res and res.returncode == 0:
                self.set_status(f"Sent {label} to phone")
            else:
                self.set_status("Connect phone first to use Back/Home controls.")

        threading.Thread(target=run, daemon=True).start()

    def take_screenshot(self) -> None:
        def run() -> None:
            pics = Path.home() / "Pictures"
            pics.mkdir(parents=True, exist_ok=True)
            out_file = pics / f"PhoneMirror_{int(time.time())}.png"
            args: list[str] = []
            if self.active_serial:
                args.extend(["-s", self.active_serial])
            args.extend(["exec-out", "screencap", "-p"])
            self.set_status("Taking screenshot...")
            res = self._run_adb(*args, text=False)
            if res and res.returncode == 0 and res.stdout:
                out_file.write_bytes(res.stdout)
                self.set_status(f"Screenshot saved: {out_file.name}")
            else:
                self.set_status("Screenshot failed: connect phone first.")

        threading.Thread(target=run, daemon=True).start()

    def toggle_record(self) -> None:
        if self.is_recording:
            self.stop_mirroring()
            self.set_status("Recording saved to Videos folder.")
            return

        vids = Path.home() / "Videos"
        vids.mkdir(parents=True, exist_ok=True)
        rec_file = vids / f"PhoneMirror_{int(time.time())}.mp4"
        self.is_recording = True
        self.record_btn.config(text="⏹ Stop Recording", bg="#DC2626")
        self.set_status(f"Recording to {rec_file.name}...")
        threading.Thread(
            target=lambda: self._start_scrcpy(self.active_serial, str(rec_file)),
            daemon=True,
        ).start()

    def send_file_to_phone(self) -> None:
        file_path = filedialog.askopenfilename(title="Select file to send to phone")
        if not file_path:
            return
        p = Path(file_path)
        if p not in self.shared_files:
            self.shared_files.append(p)

        def run() -> None:
            args: list[str] = []
            if self.active_serial:
                args.extend(["-s", self.active_serial])
            args.extend(["push", str(p), "/sdcard/Download/"])
            self.set_status(f"Sending {p.name} to phone...")
            res = self._run_adb(*args)
            if res and res.returncode == 0:
                self.set_status(f"Sent {p.name} to phone Downloads!")
            else:
                self.set_status(f"Hosted {p.name} for Wi-Fi download in phone app.")

        threading.Thread(target=run, daemon=True).start()

    def _start_background_services(self) -> None:
        try:
            start_discovery_responder(http_port=HTTP_PORT)
        except OSError:
            pass
        try:
            server = create_control_server(
                host="0.0.0.0",
                port=HTTP_PORT,
                on_connect=self.launch_one_click_wireless,
                on_disconnect=self.stop_mirroring,
                on_set_clipboard=self._set_clipboard,
                on_get_clipboard=self._get_clipboard,
                on_notify=self.set_status,
                shared_files_provider=lambda: self.shared_files,
                is_mirroring_provider=self._is_mirroring,
            )
            threading.Thread(target=server.serve_forever, daemon=True).start()
        except OSError:
            self.set_status(f"Port {HTTP_PORT} busy; remote listener disabled.")


if __name__ == "__main__":
    root = tk.Tk()
    PhoneMirrorApp(root)
    root.mainloop()
