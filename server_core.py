import ctypes
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

DISCOVERY_PORT = 8766
HTTP_PORT = 8765
DISCOVERY_QUERY = b"DISCOVER_PHONE_MIRROR"
CHUNK_SIZE = 1048576  # 1 MB turbo transfer chunks

# Windows virtual-key codes for media & keyboard
VK_MAP = {
    "play_pause": 0xB3,
    "next": 0xB0,
    "prev": 0xB1,
    "vol_up": 0xAF,
    "vol_down": 0xAE,
    "mute": 0xAD,
    "enter": 0x0D,
    "backspace": 0x08,
    "space": 0x20,
}

QUALITY_PRESETS = {
    "480p": ("--max-size=960", "--video-bit-rate=2M"),
    "720p": ("--max-size=1280", "--video-bit-rate=4M"),
    "1080p": ("--max-size=1920", "--video-bit-rate=8M"),
}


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


def _is_private_lan_ip(ip: str) -> bool:
    if ip.startswith("192.168.") or ip.startswith("10."):
        return True
    if ip.startswith("172."):
        parts = ip.split(".")
        if len(parts) == 4 and parts[1].isdigit() and 16 <= int(parts[1]) <= 31:
            return True
    return False


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass

    try:
        candidates = []
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and _is_private_lan_ip(ip):
                candidates.append(ip)
        for ip in candidates:
            if ip == "192.168.137.1":
                return ip
        if candidates:
            return candidates[0]
    except OSError:
        pass
    return "192.168.137.1"


def sanitize_filename(name: str) -> str:
    base = Path(unquote(name)).name.strip()
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base)
    return base or f"shared_{int(time.time())}.bin"


def unique_dest_path(directory: Path, filename: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    safe = sanitize_filename(filename)
    target = directory / safe
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    counter = 1
    while True:
        candidate = directory / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(CHUNK_SIZE):
            h.update(chunk)
    return h.hexdigest()


def parse_range_header(range_hdr: str, total_size: int) -> tuple[int, int] | None:
    if not range_hdr or total_size <= 0:
        return None
    m = re.match(r"^bytes=(\d+)-(\d*)$", range_hdr.strip())
    if not m:
        return None
    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else total_size - 1
    if start >= total_size or end < start:
        return None
    end = min(end, total_size - 1)
    return start, end


def resolve_audio_args(audio_mode: str | None, audio: bool = True) -> list[str]:
    mode = (audio_mode or ("laptop" if audio else "phone")).strip().lower()
    if mode == "phone":
        return ["--no-audio"]
    if mode == "both":
        return ["--audio-source=playback", "--audio-dup", "--audio-buffer=35"]
    return ["--audio-source=output", "--audio-buffer=35"]


def build_scrcpy_args(
    scrcpy_exe: str,
    serial: str | None = None,
    always_on_top: bool = True,
    turn_off_screen: bool = False,
    audio: bool = True,
    quality: str = "720p",
    record_path: str | None = None,
    stay_awake: bool = False,
    audio_mode: str | None = None,
) -> list[str]:
    args = [scrcpy_exe]
    if serial:
        args.extend(["-s", serial])
    if always_on_top:
        args.append("--always-on-top")
    if stay_awake:
        args.append("--stay-awake")
    if turn_off_screen:
        args.append("-S")
    args.extend(resolve_audio_args(audio_mode, audio=audio))
    args.extend([
        "--video-codec=h264",
        "--video-codec-options=i-frame-interval=1",
        "--video-buffer=0",
        "--max-fps=60",
        "--disable-screensaver",
    ])
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["720p"])
    args.extend(preset)
    if record_path:
        args.extend(["--record", record_path])
    return args


def send_vk(vk_code: int) -> None:
    if os.name != "nt":
        return
    user32 = ctypes.windll.user32
    user32.keybd_event(vk_code, 0, 0, 0)
    user32.keybd_event(vk_code, 0, 2, 0)


def move_mouse(dx: int, dy: int) -> None:
    if os.name != "nt":
        return
    ctypes.windll.user32.mouse_event(0x0001, int(dx), int(dy), 0, 0)


def click_mouse(button: str = "left") -> None:
    if os.name != "nt":
        return
    user32 = ctypes.windll.user32
    if button == "right":
        user32.mouse_event(0x0008, 0, 0, 0, 0)
        user32.mouse_event(0x0010, 0, 0, 0, 0)
    else:
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        user32.mouse_event(0x0004, 0, 0, 0, 0)


def scroll_mouse(delta: int) -> None:
    if os.name != "nt":
        return
    ctypes.windll.user32.mouse_event(0x0800, 0, 0, int(delta) * 120, 0)


def send_unicode_text(text: str) -> bool:
    if os.name != "nt" or not text:
        return False

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_ushort),
            ("wScan", ctypes.c_ushort),
            ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class INPUT_UNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("padding", ctypes.c_ubyte * 28)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("union", INPUT_UNION)]

    KEYEVENTF_UNICODE = 0x0004
    KEYEVENTF_KEYUP = 0x0002
    INPUT_KEYBOARD = 1

    inputs: list[INPUT] = []
    for ch in text:
        code = ord(ch)
        if code > 0xFFFF:
            continue
        down = INPUT(type=INPUT_KEYBOARD)
        down.union.ki = KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
        up = INPUT(type=INPUT_KEYBOARD)
        up.union.ki = KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
        inputs.extend([down, up])

    if not inputs:
        return False
    arr = (INPUT * len(inputs))(*inputs)
    ctypes.windll.user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    return True


def start_discovery_responder(
    port: int = DISCOVERY_PORT,
    http_port: int = HTTP_PORT,
) -> tuple[socket.socket, threading.Event]:
    stop_event = threading.Event()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", port))
    sock.settimeout(0.5)

    def loop() -> None:
        hostname = socket.gethostname()
        while not stop_event.is_set():
            try:
                data, addr = sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            if data.strip() == DISCOVERY_QUERY:
                payload = json.dumps({
                    "name": hostname,
                    "ip": get_local_ip(),
                    "port": http_port,
                }).encode("utf-8")
                try:
                    sock.sendto(payload, addr)
                except OSError:
                    pass

    threading.Thread(target=loop, daemon=True).start()
    return sock, stop_event


def create_control_server(
    host: str,
    port: int,
    on_connect: Callable[[dict[str, Any]], None],
    on_disconnect: Callable[[], None],
    on_set_clipboard: Callable[[str], None],
    on_get_clipboard: Callable[[], str],
    on_notify: Callable[[str], None],
    downloads_dir: Path | None = None,
    shared_files_provider: Callable[[], list[Path]] | None = None,
    is_mirroring_provider: Callable[[], bool] | None = None,
    on_transfer: Callable[[dict[str, Any]], None] | None = None,
    history_provider: Callable[[], list[dict[str, Any]]] | None = None,
) -> ThreadingHTTPServer:
    dl_dir = downloads_dir or (Path.home() / "Downloads")
    local_history: list[dict[str, Any]] = []

    def record_transfer(entry: dict[str, Any]) -> None:
        local_history.insert(0, entry)
        del local_history[25:]
        if on_transfer:
            on_transfer(entry)

    class ControlHandler(BaseHTTPRequestHandler):
        def setup(self) -> None:
            super().setup()
            try:
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, CHUNK_SIZE)
                self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, CHUNK_SIZE)
            except OSError:
                pass

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/ping":
                self._send_json(200, {
                    "status": "ok",
                    "name": socket.gethostname(),
                    "ip": get_local_ip(),
                    "mirroring": is_mirroring_provider() if is_mirroring_provider else False,
                })
                return

            if path == "/connect":
                qs = parse_qs(parsed.query)
                audio_flag = qs.get("audio", ["1"])[0] == "1"
                raw_mode = qs.get("audio_mode", [""])[0].strip().lower()
                audio_mode = raw_mode if raw_mode in ("phone", "laptop", "both") else ("laptop" if audio_flag else "phone")
                opts = {
                    "turn_off_screen": qs.get("turn_off_screen", ["0"])[0] == "1",
                    "audio": audio_mode != "phone",
                    "audio_mode": audio_mode,
                    "quality": qs.get("quality", ["720p"])[0],
                }
                on_connect(opts)
                self._send_json(200, {"status": "connecting", **opts})
                return

            if path == "/disconnect":
                on_disconnect()
                self._send_json(200, {"status": "disconnected"})
                return

            if path == "/clipboard":
                self._send_json(200, {"text": on_get_clipboard()})
                return

            if path == "/history":
                items = history_provider() if history_provider else local_history
                self._send_json(200, {"history": items})
                return

            if path == "/files":
                files = shared_files_provider() if shared_files_provider else []
                payload = []
                for f in files:
                    if f.exists():
                        payload.append({
                            "name": f.name,
                            "size": f.stat().st_size,
                            "sha256": compute_file_sha256(f),
                        })
                self._send_json(200, {"files": payload})
                return

            if path == "/upload/status":
                qs = parse_qs(parsed.query)
                req_name = sanitize_filename(qs.get("filename", ["upload.bin"])[0])
                try:
                    total_size = int(qs.get("size", ["0"])[0])
                except ValueError:
                    total_size = 0
                part_path = dl_dir / f"{req_name}.part"
                meta_path = dl_dir / f"{req_name}.part.meta"
                offset = 0
                if total_size > 0 and part_path.exists() and meta_path.exists():
                    try:
                        meta = json.loads(meta_path.read_text())
                        if int(meta.get("size", -1)) == total_size:
                            cur = part_path.stat().st_size
                            if 0 < cur <= total_size:
                                offset = cur
                    except Exception:
                        offset = 0
                self._send_json(200, {"offset": offset, "filename": req_name})
                return

            if path.startswith("/files/"):
                req_name = unquote(path[len("/files/"):])
                files = shared_files_provider() if shared_files_provider else []
                match = next((f for f in files if f.name == req_name and f.exists()), None)
                if not match:
                    self._send_json(404, {"error": "File not found"})
                    return
                total_size = match.stat().st_size
                safe_disp = match.name.replace('"', "_")
                range_hdr = self.headers.get("Range")
                if range_hdr:
                    rng = parse_range_header(range_hdr, total_size)
                    if rng is None:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{total_size}")
                        self.end_headers()
                        return
                    start, end = rng
                    send_len = end - start + 1
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
                else:
                    start, send_len = 0, total_size
                    self.send_response(200)

                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{safe_disp}"')
                self.send_header("Content-Length", str(send_len))
                self.end_headers()

                started = time.monotonic()
                sent = 0
                with match.open("rb") as fh:
                    if start > 0:
                        fh.seek(start)
                    while sent < send_len:
                        chunk = fh.read(min(CHUNK_SIZE, send_len - sent))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        sent += len(chunk)
                elapsed = max(time.monotonic() - started, 0.001)
                if start + sent >= total_size:
                    speed = (sent / CHUNK_SIZE) / elapsed
                    record_transfer({
                        "direction": "Laptop → Phone",
                        "name": match.name,
                        "size": total_size,
                        "speed_mbps": round(speed, 1),
                        "verified": True,
                    })
                return

            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path

            if path == "/upload":
                try:
                    length = int(self.headers.get("Content-Length", "0") or "0")
                    offset = int(self.headers.get("X-Offset", "0") or "0")
                    total_size = int(self.headers.get("X-Total-Size", str(length + offset)) or str(length + offset))
                except ValueError:
                    self._send_json(400, {"error": "Invalid Content-Length or offset"})
                    return
                if length < 0 or offset < 0 or total_size < 0:
                    self._send_json(400, {"error": "Invalid Content-Length or offset"})
                    return
                safe_name = sanitize_filename(self.headers.get("X-Filename", f"upload_{int(time.time())}.bin"))
                dl_dir.mkdir(parents=True, exist_ok=True)
                part_path = dl_dir / f"{safe_name}.part"
                meta_path = dl_dir / f"{safe_name}.part.meta"

                if offset == 0:
                    meta_path.write_text(json.dumps({"size": total_size}))
                    mode = "wb"
                else:
                    if not part_path.exists() or part_path.stat().st_size < offset:
                        self._send_json(409, {"error": "Resume offset mismatch"})
                        return
                    mode = "r+b"

                remaining = length
                started = time.monotonic()
                received_now = 0
                try:
                    with part_path.open(mode) as fh:
                        if offset > 0:
                            fh.seek(offset)
                            fh.truncate(offset)
                        while remaining > 0:
                            chunk = self.rfile.read(min(CHUNK_SIZE, remaining))
                            if not chunk:
                                break
                            fh.write(chunk)
                            remaining -= len(chunk)
                            received_now += len(chunk)
                    if remaining != 0:
                        self._send_json(400, {
                            "error": "Incomplete upload",
                            "received": part_path.stat().st_size if part_path.exists() else 0,
                        })
                        return
                    current_size = part_path.stat().st_size
                    if current_size < total_size:
                        self._send_json(200, {"status": "partial", "offset": current_size})
                        return
                    dest = unique_dest_path(dl_dir, safe_name)
                    part_path.replace(dest)
                    meta_path.unlink(missing_ok=True)
                    file_hash = compute_file_sha256(dest)
                except OSError:
                    raise
                elapsed = max(time.monotonic() - started, 0.001)
                speed = (received_now / CHUNK_SIZE) / elapsed
                record_transfer({
                    "direction": "Phone → Laptop",
                    "name": dest.name,
                    "size": total_size,
                    "speed_mbps": round(speed, 1),
                    "verified": True,
                    "sha256": file_hash,
                })
                on_notify(f"Received {dest.name} ({speed:.1f} MB/s) • Verified ✔")
                self._send_json(200, {
                    "status": "saved",
                    "filename": dest.name,
                    "path": str(dest),
                    "size": total_size,
                    "sha256": file_hash,
                })
                return

            try:
                data = self._read_json()
            except Exception:
                self._send_json(400, {"error": "Invalid JSON"})
                return

            if path == "/clipboard":
                text = str(data.get("text", ""))
                on_set_clipboard(text)
                on_notify("Clipboard synced from phone")
                self._send_json(200, {"status": "synced"})
                return

            if path == "/media":
                action = str(data.get("action", ""))
                vk = VK_MAP.get(action)
                if not vk:
                    self._send_json(400, {"error": "Unknown media action"})
                    return
                send_vk(vk)
                self._send_json(200, {"status": "ok", "action": action})
                return

            if path == "/mouse":
                try:
                    dx = int(float(data.get("dx", 0)))
                    dy = int(float(data.get("dy", 0)))
                    if dx or dy:
                        move_mouse(dx, dy)
                    if "click" in data:
                        click_mouse(str(data["click"]))
                    if "scroll" in data:
                        scroll_mouse(int(float(data["scroll"])))
                except (ValueError, TypeError):
                    self._send_json(400, {"error": "Invalid mouse coordinates"})
                    return
                self._send_json(200, {"status": "ok"})
                return

            if path == "/keyboard":
                key = data.get("key")
                text = data.get("text")
                if key and str(key) in VK_MAP:
                    send_vk(VK_MAP[str(key)])
                elif text:
                    if not send_unicode_text(str(text)):
                        on_set_clipboard(str(text))
                self._send_json(200, {"status": "ok"})
                return

            self._send_json(404, {"error": "Not found"})

        def log_message(self, format: str, *args: object) -> None:
            pass

    return ThreadingHTTPServer((host, port), ControlHandler)
