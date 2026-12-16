import json
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from server_core import (
    DISCOVERY_QUERY,
    build_scrcpy_args,
    compute_file_sha256,
    create_control_server,
    parse_range_header,
    sanitize_filename,
    start_discovery_responder,
    unique_dest_path,
)


class TestServerCore(unittest.TestCase):
    def test_build_scrcpy_args_720p_screen_off_no_audio(self) -> None:
        args = build_scrcpy_args(
            "scrcpy.exe",
            serial="192.168.1.5:5555",
            always_on_top=True,
            turn_off_screen=True,
            audio=False,
            quality="720p",
            record_path="video.mp4",
        )
        self.assertEqual(args[0], "scrcpy.exe")
        self.assertIn("-s", args)
        self.assertIn("192.168.1.5:5555", args)
        self.assertIn("--always-on-top", args)
        self.assertIn("--stay-awake", args)
        self.assertIn("--video-codec=h264", args)
        self.assertIn("--video-codec-options=i-frame-interval=1", args)
        self.assertIn("--video-buffer=0", args)
        self.assertIn("--max-fps=60", args)
        self.assertIn("--disable-screensaver", args)
        self.assertIn("-S", args)
        self.assertIn("--no-audio", args)
        self.assertIn("--max-size=1280", args)
        self.assertIn("--video-bit-rate=4M", args)
        self.assertIn("--record", args)
        self.assertIn("video.mp4", args)

    def test_build_scrcpy_args_480p_fast(self) -> None:
        args = build_scrcpy_args("scrcpy.exe", quality="480p")
        self.assertIn("--max-size=960", args)
        self.assertIn("--video-bit-rate=2M", args)

    def test_build_scrcpy_args_1080p_defaults(self) -> None:
        args = build_scrcpy_args("scrcpy.exe", always_on_top=False, audio=True, quality="1080p", stay_awake=False)
        self.assertNotIn("--always-on-top", args)
        self.assertNotIn("--stay-awake", args)
        self.assertNotIn("-S", args)
        self.assertNotIn("--no-audio", args)
        self.assertIn("--audio-source=output", args)
        self.assertIn("--audio-buffer=35", args)
        self.assertIn("--max-size=1920", args)
        self.assertIn("--video-bit-rate=8M", args)

    def test_parse_range_header_and_sha256(self) -> None:
        self.assertEqual(parse_range_header("bytes=5-", 12), (5, 11))
        self.assertEqual(parse_range_header("bytes=2-6", 12), (2, 6))
        self.assertIsNone(parse_range_header("bytes=50-", 12))
        self.assertIsNone(parse_range_header("invalid", 12))

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "abc.txt"
            p.write_bytes(b"abc")
            self.assertEqual(
                compute_file_sha256(p),
                "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            )

    def test_sanitize_and_unique_dest_path(self) -> None:
        self.assertEqual(sanitize_filename("../../secret.txt"), "secret.txt")
        self.assertEqual(sanitize_filename("bad:name*.png"), "bad_name_.png")

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            p1 = unique_dest_path(d, "photo.jpg")
            p1.write_bytes(b"123")
            p2 = unique_dest_path(d, "photo.jpg")
            self.assertEqual(p1.name, "photo.jpg")
            self.assertEqual(p2.name, "photo_1.jpg")

    def test_udp_discovery_responder(self) -> None:
        sock, stop_ev = start_discovery_responder(port=0, http_port=8765)
        try:
            port = sock.getsockname()[1]
            client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            client.settimeout(2.0)
            client.sendto(DISCOVERY_QUERY, ("127.0.0.1", port))
            data, _ = client.recvfrom(1024)
            client.close()
            info = json.loads(data.decode("utf-8"))
            self.assertEqual(info["port"], 8765)
            self.assertIn("ip", info)
            self.assertIn("name", info)
        finally:
            stop_ev.set()
            sock.close()

    def test_http_control_and_file_transfer(self) -> None:
        events: list[tuple[str, object]] = []
        clipboard = {"text": ""}
        audio_state = {"enabled": True}

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dl_dir = tmp_path / "downloads"
            shared_file = tmp_path / "sample.txt"
            shared_file.write_bytes(b"hello-phone")

            server = create_control_server(
                host="127.0.0.1",
                port=0,
                on_connect=lambda opts: events.append(("connect", opts)),
                on_disconnect=lambda: events.append(("disconnect", None)),
                on_set_clipboard=lambda t: clipboard.__setitem__("text", t),
                on_get_clipboard=lambda: clipboard["text"],
                on_notify=lambda m: events.append(("notify", m)),
                downloads_dir=dl_dir,
                shared_files_provider=lambda: [shared_file],
                is_mirroring_provider=lambda: True,
                on_toggle_audio=lambda val: audio_state.__setitem__("enabled", val),
            )
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()

            try:
                base = f"http://127.0.0.1:{port}"

                # 1. /ping
                with urllib.request.urlopen(f"{base}/ping") as r:
                    ping = json.loads(r.read().decode())
                    self.assertEqual(ping["status"], "ok")
                    self.assertTrue(ping["mirroring"])

                # 2. /connect with options
                with urllib.request.urlopen(f"{base}/connect?turn_off_screen=1&audio=0&quality=720p") as r:
                    conn = json.loads(r.read().decode())
                    self.assertTrue(conn["turn_off_screen"])
                    self.assertFalse(conn["audio"])
                    self.assertEqual(conn["quality"], "720p")
                self.assertEqual(events[0][0], "connect")

                # 3. /disconnect
                with urllib.request.urlopen(f"{base}/disconnect") as r:
                    self.assertEqual(json.loads(r.read().decode())["status"], "disconnected")

                # 4. /clipboard POST & GET
                req = urllib.request.Request(
                    f"{base}/clipboard",
                    data=json.dumps({"text": "https://example.com"}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req) as r:
                    self.assertEqual(json.loads(r.read().decode())["status"], "synced")
                with urllib.request.urlopen(f"{base}/clipboard") as r:
                    self.assertEqual(json.loads(r.read().decode())["text"], "https://example.com")

                # 5. /upload file (with path traversal attempt)
                up_req = urllib.request.Request(
                    f"{base}/upload",
                    data=b"fast-wifi-bytes",
                    headers={"X-Filename": "../../test_upload.bin", "Content-Length": "15"},
                    method="POST",
                )
                with urllib.request.urlopen(up_req) as r:
                    up_res = json.loads(r.read().decode())
                    self.assertEqual(up_res["filename"], "test_upload.bin")
                self.assertEqual((dl_dir / "test_upload.bin").read_bytes(), b"fast-wifi-bytes")

                # 6. /files, /files/sample.txt, and resumable Range 206 download
                with urllib.request.urlopen(f"{base}/files") as r:
                    files_res = json.loads(r.read().decode())
                    self.assertEqual(len(files_res["files"]), 1)
                    self.assertEqual(len(files_res["files"][0]["sha256"]), 64)
                with urllib.request.urlopen(f"{base}/files/sample.txt") as r:
                    self.assertEqual(r.read(), b"hello-phone")

                range_req = urllib.request.Request(
                    f"{base}/files/sample.txt",
                    headers={"Range": "bytes=6-"},
                )
                with urllib.request.urlopen(range_req) as r:
                    self.assertEqual(r.status, 206)
                    self.assertEqual(r.read(), b"phone")

                # 7. /media invalid action returns 400
                bad_req = urllib.request.Request(
                    f"{base}/media",
                    data=json.dumps({"action": "invalid_key"}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_req)
                self.assertEqual(ctx.exception.code, 400)

                # 8. /upload invalid Content-Length returns 400
                bad_up = urllib.request.Request(
                    f"{base}/upload",
                    data=b"",
                    headers={"X-Filename": "x.txt", "Content-Length": "abc"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx2:
                    urllib.request.urlopen(bad_up)
                self.assertEqual(ctx2.exception.code, 400)

                # 9. /mouse with float coords returns 200 (safe cast)
                mouse_req = urllib.request.Request(
                    f"{base}/mouse",
                    data=json.dumps({"dx": 0, "dy": 0}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(mouse_req) as r:
                    self.assertEqual(json.loads(r.read().decode())["status"], "ok")

                # 10. Incomplete raw upload cleans up .part file and returns 400
                raw_sock = socket.create_connection(("127.0.0.1", port), timeout=2.0)
                raw_sock.sendall(
                    b"POST /upload HTTP/1.1\r\nHost: localhost\r\nX-Filename: partial.bin\r\nContent-Length: 100\r\n\r\n12345"
                )
                raw_sock.shutdown(socket.SHUT_WR)
                resp = raw_sock.recv(1024).decode(errors="ignore")
                raw_sock.close()
                self.assertIn("400", resp)
                self.assertFalse((dl_dir / "partial.bin").exists())
                self.assertTrue((dl_dir / "partial.bin.part").exists())

                # 11. Resumable upload: query /upload/status and resume remaining bytes
                with urllib.request.urlopen(f"{base}/upload/status?filename=partial.bin&size=12") as r:
                    st = json.loads(r.read().decode())
                    self.assertEqual(st["offset"], 0)  # size mismatch (was 100) -> 0

                with urllib.request.urlopen(f"{base}/upload/status?filename=partial.bin&size=100") as r:
                    st = json.loads(r.read().decode())
                    self.assertEqual(st["offset"], 5)

                # Fresh 12-byte resumable upload in two chunks (5 bytes + 7 bytes)
                req1 = urllib.request.Request(
                    f"{base}/upload",
                    data=b"hello",
                    headers={
                        "X-Filename": "video.mp4",
                        "X-Offset": "0",
                        "X-Total-Size": "12",
                        "Content-Length": "5",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req1) as r:
                    self.assertEqual(json.loads(r.read().decode())["offset"], 5)

                with urllib.request.urlopen(f"{base}/upload/status?filename=video.mp4&size=12") as r:
                    self.assertEqual(json.loads(r.read().decode())["offset"], 5)

                req2 = urllib.request.Request(
                    f"{base}/upload",
                    data=b"-world!",
                    headers={
                        "X-Filename": "video.mp4",
                        "X-Offset": "5",
                        "X-Total-Size": "12",
                        "Content-Length": "7",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req2) as r:
                    res2 = json.loads(r.read().decode())
                    self.assertEqual(res2["status"], "saved")
                    self.assertEqual(len(res2["sha256"]), 64)
                self.assertEqual((dl_dir / "video.mp4").read_bytes(), b"hello-world!")

                # 12. /history records completed transfers
                with urllib.request.urlopen(f"{base}/history") as r:
                    hist = json.loads(r.read().decode())["history"]
                    self.assertTrue(any(h["name"] == "video.mp4" and h["verified"] for h in hist))

                # 13. /audio?enabled=0 and /audio?enabled=1 toggles live audio
                with urllib.request.urlopen(f"{base}/audio?enabled=0") as r:
                    self.assertFalse(json.loads(r.read().decode())["audio"])
                    self.assertFalse(audio_state["enabled"])
                with urllib.request.urlopen(f"{base}/audio?enabled=1") as r:
                    self.assertTrue(json.loads(r.read().decode())["audio"])
                    self.assertTrue(audio_state["enabled"])
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
