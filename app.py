import json
import os
import re
import shutil
import socket
import subprocess
import threading
import tkinter as tk
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tkinter import messagebox, ttk

import qrcode
from PIL import ImageTk

CONFIG_FILE = Path(__file__).parent / "config.json"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_tools() -> tuple[str, str]:
    scrcpy = shutil.which("scrcpy")
    if not scrcpy:
        pkg_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        matches = list(pkg_root.glob("Genymobile.scrcpy*/*/scrcpy.exe"))
        if matches:
            scrcpy = str(matches[0])
    if not scrcpy:
        return "scrcpy", "adb"
    adb = str(Path(scrcpy).parent / "adb.exe")
    return scrcpy, adb


SCRCPY_EXE, ADB_EXE = find_tools()


class PhoneMirrorApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Phone Mirror - Realme 9 SE")
        self.root.geometry("420x610")
        self.root.resizable(False, False)
        self.root.configure(bg="#0F172A")

        style = ttk.Style()
        style.theme_use("clam")

        main = tk.Frame(root, bg="#0F172A", padx=20, pady=18)
        main.pack(fill="both", expand=True)

        tk.Label(
            main, text="Phone Mirror", font=("Segoe UI", 16, "bold"),
            fg="#F8FAFC", bg="#0F172A"
        ).pack(anchor="w")
        tk.Label(
            main, text="Wireless & USB Screen Launcher (scrcpy)",
            font=("Segoe UI", 9), fg="#94A3B8", bg="#0F172A"
        ).pack(anchor="w", pady=(0, 14))

        # One-Click Wireless button
        tk.Button(
            main, text="⚡ One-Click Wireless Connect",
            font=("Segoe UI", 11, "bold"), bg="#10B981", fg="#FFFFFF",
            activebackground="#059669", activeforeground="#FFFFFF",
            relief="flat", pady=11, cursor="hand2",
            command=self.launch_one_click_wireless
        ).pack(fill="x")

        # Auto / USB button
        tk.Button(
            main, text="Open Phone Screen (Auto / USB)",
            font=("Segoe UI", 9, "bold"), bg="#2563EB", fg="#FFFFFF",
            activebackground="#1D4ED8", activeforeground="#FFFFFF",
            relief="flat", pady=7, cursor="hand2",
            command=self.launch_auto
        ).pack(fill="x", pady=(8, 0))

        # Wireless section
        card = tk.Frame(main, bg="#1E293B", padx=12, pady=12)
        card.pack(fill="x", pady=(14, 10))

        tk.Label(
            card, text="Wireless Debugging", font=("Segoe UI", 10, "bold"),
            fg="#E2E8F0", bg="#1E293B"
        ).pack(anchor="w", pady=(0, 8))

        row = tk.Frame(card, bg="#1E293B")
        row.pack(fill="x")

        tk.Label(row, text="IP:", fg="#CBD5E1", bg="#1E293B", font=("Segoe UI", 9)).pack(side="left")
        self.ip_var = tk.StringVar(value="192.168.137.165")
        tk.Entry(
            row, textvariable=self.ip_var, width=16, bg="#0F172A", fg="#F8FAFC",
            insertbackground="#F8FAFC", relief="flat", font=("Segoe UI", 10)
        ).pack(side="left", padx=(6, 10), ipady=4)

        tk.Label(row, text="Port:", fg="#CBD5E1", bg="#1E293B", font=("Segoe UI", 9)).pack(side="left")
        self.port_var = tk.StringVar()
        tk.Entry(
            row, textvariable=self.port_var, width=8, bg="#0F172A", fg="#F8FAFC",
            insertbackground="#F8FAFC", relief="flat", font=("Segoe UI", 10)
        ).pack(side="left", padx=(6, 0), ipady=4)

        tk.Button(
            card, text="Connect & Mirror Wirelessly",
            font=("Segoe UI", 10, "bold"), bg="#10B981", fg="#FFFFFF",
            activebackground="#059669", activeforeground="#FFFFFF",
            relief="flat", pady=8, cursor="hand2",
            command=self.launch_wireless
        ).pack(fill="x", pady=(12, 0))

        self.on_top_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            main, text="Keep phone window always on top",
            variable=self.on_top_var, fg="#CBD5E1", bg="#0F172A",
            selectcolor="#1E293B", activebackground="#0F172A", activeforeground="#CBD5E1",
            font=("Segoe UI", 9)
        ).pack(anchor="w", pady=(2, 8))

        self.status_var = tk.StringVar(value="Ready")
        tk.Label(
            main, textvariable=self.status_var, fg="#38BDF8",
            bg="#0F172A", font=("Segoe UI", 9)
        ).pack(anchor="w")

        # QR Code section for Phone Mirror Remote APK
        qr_frame = tk.Frame(main, bg="#1E293B", padx=10, pady=10)
        qr_frame.pack(fill="x", pady=(10, 0))
        local_ip = self._get_local_ip()
        qr_url = f"http://{local_ip}:8765/connect"
        qr_img = qrcode.make(qr_url).resize((130, 130))
        self.qr_photo = ImageTk.PhotoImage(qr_img)
        tk.Label(qr_frame, image=self.qr_photo, bg="#1E293B").pack(side="left")
        qr_info = tk.Frame(qr_frame, bg="#1E293B", padx=12)
        qr_info.pack(side="left", fill="both", expand=True)
        tk.Label(
            qr_info, text="Scan with Phone App", font=("Segoe UI", 10, "bold"),
            fg="#F8FAFC", bg="#1E293B"
        ).pack(anchor="w")
        tk.Label(
            qr_info, text=f"IP: {local_ip}\nPort: 8765\n\nOpen Phone Mirror Remote\nand tap 'Scan QR on Laptop'",
            font=("Segoe UI", 8), fg="#94A3B8", bg="#1E293B", justify="left"
        ).pack(anchor="w", pady=(4, 0))

        self._start_trigger_server()

    def set_status(self, msg: str) -> None:
        self.root.after(0, lambda: self.status_var.set(msg))

    def launch_auto(self) -> None:
        def run() -> None:
            self.set_status("Launching scrcpy...")
            args = [SCRCPY_EXE]
            if self.on_top_var.get():
                args.append("--always-on-top")
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
            self.set_status("Phone mirror started (check window)")
            _, err = proc.communicate()
            if proc.returncode not in (0, None):
                err_txt = err.decode(errors="ignore").strip().splitlines()
                msg = err_txt[-1] if err_txt else "No device found"
                self.set_status(f"Stopped: {msg}")
            else:
                self.set_status("Ready")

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
            res = subprocess.run([ADB_EXE, "connect", target], capture_output=True, text=True, creationflags=NO_WINDOW)
            out = (res.stdout + res.stderr).strip()
            if "connected" not in out.lower():
                self.set_status(f"Failed: {out or 'Check IP/Port'}")
                return

            self.set_status(f"Mirroring {target}...")
            self._save_config(ip, port)
            self._start_scrcpy(target)

        threading.Thread(target=run, daemon=True).start()

    def _save_config(self, ip: str, port: str) -> None:
        try:
            CONFIG_FILE.write_text(json.dumps({"ip": ip, "port": port}))
        except OSError:
            pass

    def _start_scrcpy(self, serial: str) -> None:
        args = [SCRCPY_EXE, "-s", serial]
        if self.on_top_var.get():
            args.append("--always-on-top")
        subprocess.Popen(args, creationflags=NO_WINDOW)

    def launch_one_click_wireless(self, phone_ip: str = "") -> None:
        if phone_ip:
            self.root.after(0, lambda: self.ip_var.set(phone_ip))

        def run() -> None:
            # 1. Check already-connected wireless devices
            self.set_status("Checking connected devices...")
            devs = subprocess.run([ADB_EXE, "devices"], capture_output=True, text=True, creationflags=NO_WINDOW).stdout
            for line in devs.splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2 and parts[1] == "device" and (":" in parts[0] or "._adb-tls-connect." in parts[0]):
                    self.set_status(f"Mirroring {parts[0]}...")
                    self._start_scrcpy(parts[0])
                    return

            # 2. Try mDNS auto-discovery (Android 11+ Wireless Debugging)
            self.set_status("Scanning Wi-Fi for phone (mDNS)...")
            mdns = subprocess.run([ADB_EXE, "mdns", "services"], capture_output=True, text=True, creationflags=NO_WINDOW).stdout
            for line in mdns.splitlines():
                if "_adb-tls-connect._tcp" in line:
                    m = re.search(r"(\d+\.\d+\.\d+\.\d+:\d+)", line)
                    if m:
                        target = m.group(1)
                        res = subprocess.run([ADB_EXE, "connect", target], capture_output=True, text=True, creationflags=NO_WINDOW)
                        if "connected" in (res.stdout + res.stderr).lower():
                            ip, port = target.split(":", 1)
                            self.root.after(0, lambda: (self.ip_var.set(ip), self.port_var.set(port)))
                            self._save_config(ip, port)
                            self.set_status(f"Mirroring {target}...")
                            self._start_scrcpy(target)
                            return

            # 3. Try direct port 5555 on phone_ip if received from phone app
            if phone_ip:
                target = f"{phone_ip}:5555"
                res = subprocess.run([ADB_EXE, "connect", target], capture_output=True, text=True, creationflags=NO_WINDOW)
                if "connected" in (res.stdout + res.stderr).lower():
                    self.root.after(0, lambda: self.port_var.set("5555"))
                    self._save_config(phone_ip, "5555")
                    self.set_status(f"Mirroring {target}...")
                    self._start_scrcpy(target)
                    return

            # 4. If USB is connected, switch it to wireless tcpip 5555 automatically
            for line in devs.splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2 and parts[1] == "device" and ":" not in parts[0]:
                    self.set_status("USB found! Enabling wireless mode...")
                    subprocess.run([ADB_EXE, "-s", parts[0], "tcpip", "5555"], capture_output=True, text=True, creationflags=NO_WINDOW)
                    ip_out = subprocess.run([ADB_EXE, "-s", parts[0], "shell", "ip", "route"], capture_output=True, text=True, creationflags=NO_WINDOW).stdout
                    m = re.search(r"src\s+(\d+\.\d+\.\d+\.\d+)", ip_out)
                    if m:
                        ip = m.group(1)
                        target = f"{ip}:5555"
                        res = subprocess.run([ADB_EXE, "connect", target], capture_output=True, text=True, creationflags=NO_WINDOW)
                        if "connected" in (res.stdout + res.stderr).lower():
                            self.root.after(0, lambda: (self.ip_var.set(ip), self.port_var.set("5555")))
                            self._save_config(ip, "5555")
                            self.set_status(f"Mirroring {target} (you can unplug USB)...")
                            self._start_scrcpy(target)
                            return

            # 4. Fallback to last saved IP:Port
            if CONFIG_FILE.exists():
                try:
                    cfg = json.loads(CONFIG_FILE.read_text())
                    ip, port = cfg.get("ip", ""), cfg.get("port", "")
                    if ip and port:
                        target = f"{ip}:{port}"
                        self.set_status(f"Trying last saved {target}...")
                        res = subprocess.run([ADB_EXE, "connect", target], capture_output=True, text=True, creationflags=NO_WINDOW)
                        if "connected" in (res.stdout + res.stderr).lower():
                            self.set_status(f"Mirroring {target}...")
                            self._start_scrcpy(target)
                            return
                except Exception:
                    pass

            self.set_status("No phone found. Turn on Wireless Debugging or plug USB once.")

        threading.Thread(target=run, daemon=True).start()

    def _get_local_ip(self) -> str:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except OSError:
            return "192.168.137.1"

    def _start_trigger_server(self) -> None:
        app = self

        class TriggerHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path.startswith("/connect"):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"status":"connecting"}')
                    client_ip = self.client_address[0]
                    app.root.after(0, lambda: app.launch_one_click_wireless(client_ip))
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                pass

        def serve() -> None:
            try:
                server = HTTPServer(("0.0.0.0", 8765), TriggerHandler)
                server.serve_forever()
            except OSError:
                pass

        threading.Thread(target=serve, daemon=True).start()


if __name__ == "__main__":
    root = tk.Tk()
    PhoneMirrorApp(root)
    root.mainloop()
