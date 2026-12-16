import json
import socket
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from server_core import (
    DISCOVERY_QUERY,
    create_control_server,
    start_discovery_responder,
)


class TestEndToEndIntegration(unittest.TestCase):
    def test_full_udp_discovery_to_http_session_flow(self) -> None:
        state = {"connected": False, "mirroring": False, "clipboard": "", "last_opts": None}

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dl_dir = tmp_path / "downloads"
            laptop_file = tmp_path / "notes.txt"
            laptop_file.write_bytes(b"laptop-to-phone-content")

            def on_connect(opts: dict) -> None:
                state["connected"] = True
                state["mirroring"] = True
                state["last_opts"] = opts

            def on_disconnect() -> None:
                state["mirroring"] = False

            server = create_control_server(
                host="127.0.0.1",
                port=0,
                on_connect=on_connect,
                on_disconnect=on_disconnect,
                on_set_clipboard=lambda t: state.__setitem__("clipboard", t),
                on_get_clipboard=lambda: str(state["clipboard"]),
                on_notify=lambda _: None,
                downloads_dir=dl_dir,
                shared_files_provider=lambda: [laptop_file],
                is_mirroring_provider=lambda: bool(state["mirroring"]),
            )
            http_port = server.server_address[1]
            threading.Thread(target=server.serve_forever, daemon=True).start()

            sock, stop_ev = start_discovery_responder(port=0, http_port=http_port)
            udp_port = sock.getsockname()[1]

            try:
                # Step 1: Phone discovers laptop via UDP
                udp_client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                udp_client.settimeout(2.0)
                udp_client.sendto(DISCOVERY_QUERY, ("127.0.0.1", udp_port))
                raw, _ = udp_client.recvfrom(1024)
                udp_client.close()
                discovered = json.loads(raw.decode("utf-8"))
                self.assertEqual(discovered["port"], http_port)

                base = f"http://127.0.0.1:{discovered['port']}"

                # Step 2: Ping before connect
                with urllib.request.urlopen(f"{base}/ping") as r:
                    self.assertFalse(json.loads(r.read().decode())["mirroring"])

                # Step 3: Connect with options
                with urllib.request.urlopen(f"{base}/connect?turn_off_screen=1&audio=1&quality=720p") as r:
                    self.assertEqual(json.loads(r.read().decode())["status"], "connecting")
                self.assertTrue(state["mirroring"])
                self.assertEqual(
                    state["last_opts"],
                    {"turn_off_screen": True, "audio": True, "audio_mode": "laptop", "quality": "720p"},
                )

                # Step 4: Upload file from phone to laptop
                payload = b"x" * 131072  # 128 KB multi-chunk upload
                up_req = urllib.request.Request(
                    f"{base}/upload",
                    data=payload,
                    headers={"X-Filename": "video%20clip.mp4", "Content-Length": str(len(payload))},
                    method="POST",
                )
                with urllib.request.urlopen(up_req) as r:
                    res = json.loads(r.read().decode())
                    self.assertEqual(res["filename"], "video clip.mp4")
                self.assertEqual((dl_dir / "video clip.mp4").read_bytes(), payload)

                # Step 5: Sync clipboard & download laptop file
                clip_req = urllib.request.Request(
                    f"{base}/clipboard",
                    data=json.dumps({"text": "OTP 482910"}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                urllib.request.urlopen(clip_req).close()
                with urllib.request.urlopen(f"{base}/clipboard") as r:
                    self.assertEqual(json.loads(r.read().decode())["text"], "OTP 482910")
                with urllib.request.urlopen(f"{base}/files/notes.txt") as r:
                    self.assertEqual(r.read(), b"laptop-to-phone-content")

                # Step 6: Disconnect
                with urllib.request.urlopen(f"{base}/disconnect") as r:
                    self.assertEqual(json.loads(r.read().decode())["status"], "disconnected")
                self.assertFalse(state["mirroring"])
            finally:
                stop_ev.set()
                sock.close()
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
