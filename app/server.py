"""Local web server behind the panel: static files plus a small JSON API.

Listens on 127.0.0.1 only. Every API call must carry the session token in an
X-Token header, so other web pages open in a browser cannot drive the devices.
"""
from __future__ import annotations

import json
import logging
import mimetypes
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import devices as dv
from .demo import DemoClient

log = logging.getLogger("smarthome")


def web_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "app" / "web"


class Controller:
    REFRESH_EVERY = 300  # full re-read of the account; live changes arrive in between

    def __init__(self):
        self.client = None
        self.error: str | None = None
        self.login = None  # TuyaClient while a QR sign-in is pending
        self.version = 0
        self._lock = threading.Lock()
        self._scenes: list[dict] = []
        self._scenes_at = 0.0
        threading.Thread(target=self._connect_saved, daemon=True).start()
        threading.Thread(target=self._refresh_loop, daemon=True).start()

    # ---- account ----
    def _bump(self, _id: str | None = None):
        self.version += 1

    def _connect_saved(self):
        try:
            from .tuya_client import SESSION_FILE, TuyaClient
            if SESSION_FILE.exists():
                self.error = None
                self.client = TuyaClient(on_change=self._bump)
                self._bump()
        except Exception as e:  # offline at start-up, expired session...
            log.exception("connect")
            self.error = f"Не вдалося під'єднатися до Smart Life: {e}"

    def _refresh_loop(self):
        while True:
            time.sleep(self.REFRESH_EVERY)
            c = self.client
            if c is not None and not getattr(c, "demo", False):
                try:
                    c.refresh()
                    self._bump()
                except Exception:
                    log.exception("refresh")

    def mode(self) -> str:
        if self.client is None:
            return "signed_out"
        return "demo" if getattr(self.client, "demo", False) else "live"

    def start_demo(self):
        self.client = DemoClient()
        self._scenes_at = 0
        self._bump()

    def start_login(self, user_code: str) -> dict:
        from .tuya_client import TuyaClient
        import segno
        user_code = user_code.strip()
        if not user_code:
            raise ValueError("Введіть User Code зі Smart Life")
        self.login = TuyaClient(on_change=self._bump)
        text = self.login.start_qr_login(user_code)
        uri = segno.make(text, error="m").png_data_uri(scale=8, border=3, dark="#000", light="#fff")
        return {"qr_png": uri}

    def poll_login(self) -> dict:
        if self.login is None:
            return {"done": self.mode() == "live"}
        if self.login.poll_qr_login():
            self.client, self.login = self.login, None
            self.error, self._scenes_at = None, 0
            self._bump()
            return {"done": True}
        return {"done": False}

    def sign_out(self):
        c, self.client = self.client, None
        if c is not None:
            c.sign_out()
        self._scenes, self._scenes_at = [], 0
        self._bump()

    # ---- devices ----
    def raw(self, device_id: str) -> dict:
        for d in self.client.raw_devices():
            if d["id"] == device_id:
                return d
        raise KeyError("Пристрій не знайдено")

    def scenes(self) -> list[dict]:
        if self.client is None:
            return []
        if time.time() - self._scenes_at > 600:
            self._scenes = self.client.scenes()
            self._scenes_at = time.time()
        return self._scenes

    def state(self) -> dict[str, Any]:
        mode = self.mode()
        out: dict[str, Any] = {"mode": mode, "error": self.error, "version": self.version}
        if mode != "signed_out":
            tiles = [dv.to_tile(d) for d in self.client.raw_devices()]
            out["devices"] = tiles
            out["scenes"] = self.scenes()
        return out

    def command(self, device_id: str, action: str, value: Any):
        dev = self.raw(device_id)
        # The cloud's online flag can be stale, so send anyway: Tuya answers 2001 if it really is offline.
        cmds = dv.to_commands(dev, action, value)
        log.info("%s %s=%r -> %s", dev["name"], action, value, cmds)
        self.client.send(device_id, cmds)
        self._bump()

    def diagnose(self) -> str:
        """Saves what the account reports (no keys or tokens) and opens its folder."""
        import os
        from .tuya_client import data_dir
        path = data_dir() / "diagnostics.json"
        data = {"mode": self.mode(), "devices": []}
        if self.client is not None:
            for d in self.client.raw_devices():
                data["devices"].append({**d, "tile": dv.to_tile(d)})
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        if sys.platform == "win32":
            os.startfile(str(path.parent))
        return str(path)

    def run_scene(self, home_id: str, scene_id: str):
        self.client.run_scene(home_id, scene_id)
        self._bump()

    def refresh(self):
        if self.client is not None:
            self.client.refresh()
            self._scenes_at = 0
        elif self.error:
            self._connect_saved()
        self._bump()


def make_handler(ctl: Controller, token: str):
    root = web_dir()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _authorized(self) -> bool:
            return secrets.compare_digest(self.headers.get("X-Token", ""), token)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path.startswith("/api/"):
                return self._api("GET", path, {})
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            f = (root / name).resolve()
            if root.resolve() not in f.parents or not f.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, f.read_bytes(), ctype)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            except ValueError:
                return self._json(400, {"error": "Некоректний запит"})
            self._api("POST", self.path.split("?", 1)[0], body)

        def _api(self, method: str, path: str, body: dict):
            if not self._authorized():
                return self._json(403, {"error": "forbidden"})
            try:
                route = (method, path)
                if route == ("GET", "/api/state"):
                    return self._json(200, ctl.state())
                if route == ("GET", "/api/login/poll"):
                    return self._json(200, ctl.poll_login())
                if method != "POST":
                    return self._json(404, {"error": "not found"})
                if path == "/api/login/start":
                    return self._json(200, ctl.start_login(str(body.get("user_code", ""))))
                if path == "/api/demo":
                    ctl.start_demo()
                elif path == "/api/logout":
                    ctl.sign_out()
                elif path == "/api/diagnose":
                    return self._json(200, {"path": ctl.diagnose()})
                elif path == "/api/refresh":
                    ctl.refresh()
                elif path == "/api/command":
                    ctl.command(str(body["id"]), str(body["action"]), body.get("value"))
                elif path == "/api/scene":
                    ctl.run_scene(str(body["home_id"]), str(body["id"]))
                else:
                    return self._json(404, {"error": "not found"})
                return self._json(200, {"ok": True})
            except Exception as e:
                log.warning("%s %s failed: %s", method, path, e)
                return self._json(400, {"error": str(e) or e.__class__.__name__})

    return Handler


def start_server(ctl: Controller, port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    token = secrets.token_urlsafe(24)
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(ctl, token))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/#t={token}"
    return srv, url
