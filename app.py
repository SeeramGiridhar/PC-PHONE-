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
        self.root.geometry("460x530")
        self.root.resizable(False, False)
        self.root.configure(bg="#0F172A")

        self.scrcpy_proc: subprocess.Popen[bytes] | None = None
        self.active_serial: str | None = None
        self.manual_disconnect = False
        self.shared_files: list[Path] = []
        self.transfer_history: list[dict[str, Any]] = []
        self.is_recording = False
        self.current_ip = ""

        self._configure_styles()

        main = tk.Frame(root, bg="#0F172A", padx=14, pady=12)
        main.pack(fill="both", expand=True)

        # Compact Header
        hdr = tk.Frame(main, bg="#0F172A")
        hdr.pack(fill="x", pady=(0, 8))
        tk.Label(
            hdr, text="Phone Mirror Pro", font=("Segoe UI", 15, "bold"),
            fg="#F8FAFC", bg="#0F172A"
        ).pack(side="left")
        self.ip_badge_var = tk.StringVar(value="")
        tk.Label(
            hdr, textvariable=self.ip_badge_var, font=("Segoe UI", 8, "bold"),
            fg="#38BDF8", bg="#1E293B", padx=8, pady=3
        ).pack(side="right")

        # Notebook Tabs
        self.nb = ttk.Notebook(main)
        self.nb.pack(fill="both", expand=True)

        self.tab_mirror = tk.Frame(self.nb, bg="#0F172A", padx=8, pady=10)
        self.tab_files = tk.Frame(self.nb, bg="#0F172A", padx=8, pady=10)
        self.tab_connect = tk.Frame(self.nb, bg="#0F172A", padx=8, pady=10)

        self.nb.add(self.tab_mirror, text="  Mirror  ")
        self.nb.add(self.tab_files, text="  Files & Speed  ")
        self.nb.add(self.tab_connect, text="  Connect / QR  ")

        self._build_mirror_tab()
        self._build_files_tab()
        self._build_connect_tab()

        # Global Status Bar
        self.status_var = tk.StringVar(value="Ready (Auto-discovery active)")
        tk.Label(
            main, textvariable=self.status_var, fg="#38BDF8",
            bg="#0F172A", font=("Segoe UI", 9), anchor="w", justify="left", wraplength=430
        ).pack(fill="x", pady=(8, 0))

        self._start_background_services()
        self.refresh_qr()
        self._schedule_ip_watcher()

    def _configure_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TNotebook", background="#0F172A", borderwidth=0)
        style.configure(
            "TNotebook.Tab", background="#1E293B", foreground="#94A3B8",
            padding=[10, 6], font=("Segoe UI", 9, "bold"), borderwidth=0
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#10B981")],
            foreground=[("selected", "#FFFFFF")],
        )
        style.configure(
            "Green.Horizontal.TProgressbar", troughcolor="#1E293B",
            background="#10B981", thickness=10, borderwidth=0
        )

    def _build_mirror_tab(self) -> None:
        t = self.tab_mirror

        btn_row = tk.Frame(t, bg="#0F172A")
        btn_row.pack(fill="x")
        tk.Button(
            btn_row, text="⚡ One-Click Wireless",
            font=("Segoe UI", 10, "bold"), bg="#10B981", fg="#FFFFFF",
            activebackground="#059669", relief="flat", pady=10, cursor="hand2",
            command=self.launch_one_click_wireless
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))

        tk.Button(
            btn_row, text="⏹ Stop",
            font=("Segoe UI", 10, "bold"), bg="#EF4444", fg="#FFFFFF",
            activebackground="#DC2626", relief="flat", pady=10, cursor="hand2", width=10,
            command=self.stop_mirroring
        ).pack(side="left")

        tk.Button(
            t, text="🔌 Open Phone Screen (Auto / USB)",
            font=("Segoe UI", 9, "bold"), bg="#2563EB", fg="#FFFFFF",
            activebackground="#1D4ED8", relief="flat", pady=7, cursor="hand2",
            command=self.launch_auto
        ).pack(fill="x", pady=(8, 10))

        # Options Card
        opt = tk.Frame(t, bg="#1E293B", padx=12, pady=10)
        opt.pack(fill="x", pady=(0, 10))

        self.on_top_var = tk.BooleanVar(value=True)
        self.screen_off_var = tk.BooleanVar(value=False)
        self.audio_var = tk.BooleanVar(value=True)
        self.stay_awake_var = tk.BooleanVar(value=True)
        self.auto_reconnect_var = tk.BooleanVar(value=True)
        self.quality_var = tk.StringVar(value="720p")

        r1 = tk.Frame(opt, bg="#1E293B")
        r1.pack(fill="x")
        self._chk(r1, "Always on top", self.on_top_var).pack(side="left")
        self._chk(r1, "Turn off phone screen (-S)", self.screen_off_var).pack(side="left", padx=(14, 0))

        r2 = tk.Frame(opt, bg="#1E293B")
        r2.pack(fill="x", pady=(4, 0))
        tk.Checkbutton(
            r2, text="Play phone audio on laptop", variable=self.audio_var,
            fg="#E2E8F0", bg="#1E293B", selectcolor="#0F172A",
            activebackground="#1E293B", activeforeground="#E2E8F0",
            font=("Segoe UI", 9), command=self._on_audio_checkbox
        ).pack(side="left")
        tk.Label(r2, text="Quality:", fg="#CBD5E1", bg="#1E293B", font=("Segoe UI", 9)).pack(side="left", padx=(12, 6))
        ttk.Combobox(
            r2, textvariable=self.quality_var, values=["480p", "720p", "1080p"],
            state="readonly", width=7
        ).pack(side="left")

        r3 = tk.Frame(opt, bg="#1E293B")
        r3.pack(fill="x", pady=(4, 0))
        self._chk(r3, "Keep phone awake", self.stay_awake_var).pack(side="left")
        self._chk(r3, "Auto-reconnect", self.auto_reconnect_var).pack(side="left", padx=(14, 0))

        # Capture Row
        cap = tk.Frame(t, bg="#0F172A")
        cap.pack(fill="x", pady=(0, 8))
        tk.Button(
            cap, text="📸 Screenshot", font=("Segoe UI", 9, "bold"),
            bg="#334155", fg="#F8FAFC", relief="flat", pady=7, cursor="hand2",
            command=self.take_screenshot
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.record_btn = tk.Button(
            cap, text="🎥 Record Screen", font=("Segoe UI", 9, "bold"),
            bg="#334155", fg="#F8FAFC", relief="flat", pady=7, cursor="hand2",
            command=self.toggle_record
        )
        self.record_btn.pack(side="left", fill="x", expand=True)

        # Phone Navigation Row
        nav = tk.Frame(t, bg="#0F172A")
        nav.pack(fill="x")
        for idx, (label, keycode) in enumerate([("⬅ Back", "4"), ("🏠 Home", "3"), ("▢ Recents", "187"), ("💡 Wake", "224")]):
            tk.Button(
                nav, text=label, font=("Segoe UI", 9, "bold"),
                bg="#1E293B", fg="#E2E8F0", relief="flat", pady=7, cursor="hand2",
                command=lambda kc=keycode, lbl=label: self.send_phone_key(kc, lbl)
            ).pack(side="left", fill="x", expand=True, padx=(0, 6 if idx < 3 else 0))

    def _build_files_tab(self) -> None:
        t = self.tab_files

        top_btns = tk.Frame(t, bg="#0F172A")
        top_btns.pack(fill="x")
        tk.Button(
            top_btns, text="📤 Send Files to Phone",
            font=("Segoe UI", 10, "bold"), bg="#2563EB", fg="#FFFFFF",
            activebackground="#1D4ED8", relief="flat", pady=9, cursor="hand2",
            command=self.send_files_to_phone
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        tk.Button(
            top_btns, text="📂 Open Downloads",
            font=("Segoe UI", 9, "bold"), bg="#334155", fg="#F8FAFC",
            activebackground="#475569", relief="flat", pady=9, cursor="hand2",
            command=self.open_downloads_folder
        ).pack(side="left")

        # Live Transfer Progress Card
        prog_card = tk.Frame(t, bg="#1E293B", padx=10, pady=10)
        prog_card.pack(fill="x", pady=(10, 10))
        self.transfer_label_var = tk.StringVar(value="No active file transfer")
        tk.Label(
            prog_card, textvariable=self.transfer_label_var,
            font=("Segoe UI", 9), fg="#38BDF8", bg="#1E293B", anchor="w"
        ).pack(fill="x")
        self.transfer_bar = ttk.Progressbar(
            prog_card, style="Green.Horizontal.TProgressbar", mode="determinate", maximum=100
        )
        self.transfer_bar.pack(fill="x", pady=(6, 0))

        # Recent Transfers List
        tk.Label(
            t, text="Recent Transfers (Verified ✔)", font=("Segoe UI", 9, "bold"),
            fg="#E2E8F0", bg="#0F172A"
        ).pack(anchor="w", pady=(0, 4))
        self.history_list = tk.Listbox(
            t, bg="#1E293B", fg="#CBD5E1", selectbackground="#334155",
            relief="flat", font=("Segoe UI", 8), height=11
        )
        self.history_list.pack(fill="both", expand=True)

    def _build_connect_tab(self) -> None:
        t = self.tab_connect

        qr_card = tk.Frame(t, bg="#1E293B", padx=10, pady=10)
        qr_card.pack(fill="x", pady=(0, 10))
        self.qr_label = tk.Label(qr_card, bg="#1E293B")
        self.qr_label.pack(side="left")

        qr_info = tk.Frame(qr_card, bg="#1E293B", padx=12)
        qr_info.pack(side="left", fill="both", expand=True)
        tk.Label(
            qr_info, text="Scan QR or Auto-Find", font=("Segoe UI", 10, "bold"),
            fg="#F8FAFC", bg="#1E293B"
        ).pack(anchor="w")
        self.qr_info_var = tk.StringVar()
        tk.Label(
            qr_info, textvariable=self.qr_info_var,
            font=("Segoe UI", 8), fg="#94A3B8", bg="#1E293B", justify="left"
        ).pack(anchor="w", pady=(4, 6))
        tk.Button(
            qr_info, text="🛡 Allow Firewall (8765/8766)", font=("Segoe UI", 8, "bold"),
            bg="#0F766E", fg="#F8FAFC", relief="flat", padx=8, pady=4,
            cursor="hand2", command=self.setup_firewall
        ).pack(anchor="w")

        # Manual IP & Pairing Card
        card = tk.Frame(t, bg="#1E293B", padx=12, pady=10)
        card.pack(fill="x")
        tk.Label(
            card, text="Manual Wireless & First-Time Pair", font=("Segoe UI", 9, "bold"),
            fg="#E2E8F0", bg="#1E293B"
        ).pack(anchor="w", pady=(0, 6))

        row = tk.Frame(card, bg="#1E293B")
        row.pack(fill="x")
        tk.Label(row, text="IP:", fg="#CBD5E1", bg="#1E293B", font=("Segoe UI", 8)).pack(side="left")
        self.ip_var = tk.StringVar(value="192.168.137.165")
        tk.Entry(
            row, textvariable=self.ip_var, width=15, bg="#0F172A", fg="#F8FAFC",
            insertbackground="#F8FAFC", relief="flat", font=("Segoe UI", 9)
        ).pack(side="left", padx=(4, 8), ipady=3)
        tk.Label(row, text="Port:", fg="#CBD5E1", bg="#1E293B", font=("Segoe UI", 8)).pack(side="left")
        self.port_var = tk.StringVar()
        tk.Entry(
            row, textvariable=self.port_var, width=7, bg="#0F172A", fg="#F8FAFC",
            insertbackground="#F8FAFC", relief="flat", font=("Segoe UI", 9)
        ).pack(side="left", padx=(4, 8), ipady=3)
        tk.Button(
            row, text="Connect", font=("Segoe UI", 8, "bold"),
            bg="#0EA5E9", fg="#FFFFFF", relief="flat", padx=10, pady=3,
            cursor="hand2", command=self.launch_wireless
        ).pack(side="left", fill="x", expand=True)

        pair_row = tk.Frame(card, bg="#1E293B")
        pair_row.pack(fill="x", pady=(8, 0))
        tk.Label(pair_row, text="Pair:", fg="#94A3B8", bg="#1E293B", font=("Segoe UI", 8)).pack(side="left")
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

    def _chk(self, parent: tk.Frame, text: str, var: tk.BooleanVar) -> tk.Checkbutton:
        return tk.Checkbutton(
            parent, text=text, variable=var, fg="#E2E8F0", bg="#1E293B",
            selectcolor="#0F172A", activebackground="#1E293B",
            activeforeground="#E2E8F0", font=("Segoe UI", 9)
        )

    def _schedule_ip_watcher(self) -> None:
        latest_ip = get_local_ip()
        if latest_ip != self.current_ip:
            self.refresh_qr(latest_ip)
        self.root.after(5000, self._schedule_ip_watcher)

    def refresh_qr(self, ip: str | None = None) -> None:
        local_ip = ip or get_local_ip()
        self.current_ip = local_ip
        self.ip_badge_var.set(f"{local_ip}:{HTTP_PORT}")
        qr_url = f"http://{local_ip}:{HTTP_PORT}/connect"
        qr_img = qrcode.make(qr_url).resize((125, 125))
        self.qr_photo = ImageTk.PhotoImage(qr_img)
        self.qr_label.config(image=self.qr_photo)
        self.qr_info_var.set(
            f"IP: {local_ip} | Port: {HTTP_PORT}\n\nAuto-updates when Wi-Fi changes.\nScan from Phone Mirror Pro app."
        )

    def setup_firewall(self) -> None:
        ps = (
            "New-NetFirewallRule -DisplayName 'PhoneMirror HTTP 8765' -Direction Inbound -Protocol TCP -LocalPort 8765 -Action Allow -ErrorAction SilentlyContinue; "
            "New-NetFirewallRule -DisplayName 'PhoneMirror UDP 8766' -Direction Inbound -Protocol UDP -LocalPort 8766 -Action Allow -ErrorAction SilentlyContinue"
        )
        try:
            subprocess.Popen(
                ["powershell", "-Command", f"Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -Command {ps}'"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.set_status("Firewall rule prompt opened (click Yes).")
        except OSError as exc:
            self.set_status(f"Firewall setup error: {exc}")

    def set_status(self, msg: str) -> None:
        self.root.after(0, lambda: self.status_var.set(msg))

    def _record_transfer(self, entry: dict[str, Any]) -> None:
        self.transfer_history.insert(0, entry)
        del self.transfer_history[25:]
        size_mb = entry.get("size", 0) / (1024 * 1024)
        badge = "✔" if entry.get("verified") else "•"
        line = f"{badge} {entry.get('direction', '')}: {entry.get('name', '')} ({size_mb:.1f} MB • {entry.get('speed_mbps', 0)} MB/s)"
        self.root.after(0, lambda: self.history_list.insert(0, line))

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

    def _on_audio_checkbox(self) -> None:
        enabled = self.audio_var.get()
        self.set_status("Laptop audio: ON" if enabled else "Laptop audio: OFF (audio stays on phone)")
        if self._is_mirroring():
            threading.Thread(
                target=lambda: self._start_scrcpy(self.active_serial),
                daemon=True,
            ).start()

    def _on_remote_audio_toggle(self, enabled: bool) -> None:
        def apply() -> None:
            self.audio_var.set(enabled)
            self._on_audio_checkbox()

        self.root.after(0, apply)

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
                self.set_status("Paired! Launching wireless mirror...")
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
                self.quality_var.set(str(opts.get("quality", "720p"))),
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

    def open_downloads_folder(self) -> None:
        dl = Path.home() / "Downloads"
        dl.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(str(dl))  # type: ignore[attr-defined]
        except OSError as exc:
            self.set_status(f"Could not open Downloads: {exc}")

    def send_files_to_phone(self) -> None:
        file_paths = filedialog.askopenfilenames(title="Select file(s) to send to phone")
        if not file_paths:
            return
        selected = [Path(fp) for fp in file_paths]
        for p in selected:
            if p not in self.shared_files:
                self.shared_files.insert(0, p)

        def run() -> None:
            total_files = len(selected)
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            for idx, p in enumerate(selected, start=1):
                size_bytes = p.stat().st_size
                size_mb = size_bytes / (1024 * 1024)
                self.root.after(0, lambda n=p.name, i=idx, tot=total_files, mb=size_mb: (
                    self.transfer_bar.config(value=0),
                    self.transfer_label_var.set(f"[{i}/{tot}] Sending {n} ({mb:.1f} MB)..."),
                ))

                cmd = [ADB_EXE]
                if self.active_serial:
                    cmd.extend(["-s", self.active_serial])
                cmd.extend(["push", "-p", str(p), "/sdcard/Download/"])

                started = time.monotonic()
                try:
                    proc = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, creationflags=flags
                    )
                    if proc.stdout:
                        buf = ""
                        while True:
                            ch = proc.stdout.read(1)
                            if not ch:
                                break
                            if ch in ("\r", "\n"):
                                m = re.search(r"(\d+)%", buf)
                                if m:
                                    pct = int(m.group(1))
                                    elapsed = max(time.monotonic() - started, 0.01)
                                    sent_mb = size_mb * (pct / 100.0)
                                    spd = sent_mb / elapsed
                                    self.root.after(0, lambda pc=pct, sm=sent_mb, tm=size_mb, sp=spd, nm=p.name: (
                                        self.transfer_bar.config(value=pc),
                                        self.transfer_label_var.set(f"{nm}: {sm:.1f}/{tm:.1f} MB ({pc}%) • {sp:.1f} MB/s"),
                                    ))
                                buf = ""
                            else:
                                buf += ch
                    proc.wait()
                    elapsed = max(time.monotonic() - started, 0.01)
                    avg_spd = size_mb / elapsed
                    if proc.returncode == 0:
                        self.root.after(0, lambda nm=p.name, mb=size_mb, sp=avg_spd: (
                            self.transfer_bar.config(value=100),
                            self.transfer_label_var.set(f"Sent {nm} ({mb:.1f} MB) • {sp:.1f} MB/s ✔"),
                        ))
                        self._record_transfer({
                            "direction": "Laptop → Phone",
                            "name": p.name,
                            "size": size_bytes,
                            "speed_mbps": round(avg_spd, 1),
                            "verified": True,
                        })
                        self.set_status(f"Sent {p.name} ({avg_spd:.1f} MB/s) ✔")
                    else:
                        self.root.after(0, lambda nm=p.name: (
                            self.transfer_bar.config(value=0),
                            self.transfer_label_var.set(f"Hosted {nm} for Wi-Fi download in phone app."),
                        ))
                        self.set_status(f"Hosted {p.name} in phone Share tab (Wi-Fi download ready).")
                except (FileNotFoundError, OSError):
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
                on_transfer=self._record_transfer,
                history_provider=lambda: self.transfer_history,
                on_toggle_audio=self._on_remote_audio_toggle,
            )
            threading.Thread(target=server.serve_forever, daemon=True).start()
        except OSError:
            self.set_status(f"Port {HTTP_PORT} busy; remote listener disabled.")


if __name__ == "__main__":
    root = tk.Tk()
    PhoneMirrorApp(root)
    root.mainloop()
