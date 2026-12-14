"""Smart Life / Tuya account access without a Tuya developer project.

Uses Tuya's official tuya-device-sharing-sdk and the same QR sign-in that the
Home Assistant Tuya integration uses: the user enters the User Code from the
Smart Life app (Me > Settings > Account and Security), scans a QR code with the
app, and we keep the resulting token (refreshed automatically by the SDK).
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any, Callable

from tuya_sharing import LoginControl, Manager, SharingDeviceListener, SharingTokenListener

CLIENT_ID = "HA_3y9q4ak7g4ephrvke"  # Home Assistant's client id for this sign-in
SCHEMA = "haauthorize"


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / "SmartHomeControl"
    p.mkdir(parents=True, exist_ok=True)
    return p


SESSION_FILE = data_dir() / "session.json"


class _TokenSaver(SharingTokenListener):
    def __init__(self, client: "TuyaClient"):
        self.client = client

    def update_token(self, token_info: dict[str, Any]):
        self.client._session["token_info"] = token_info
        self.client._save()


class _DeviceEvents(SharingDeviceListener):
    def __init__(self, on_change: Callable[[str], None]):
        self.on_change = on_change

    def update_device(self, device, updated_status_properties=None, *args):
        self.on_change(device.id)

    def add_device(self, device):
        self.on_change(device.id)

    def remove_device(self, device_id: str):
        self.on_change(device_id)


class TuyaClient:
    def __init__(self, on_change: Callable[[str], None] | None = None):
        self._session: dict[str, Any] = {}
        self._login = LoginControl()
        self._pending: dict[str, str] | None = None
        self.manager: Manager | None = None
        self._on_change = on_change or (lambda _id: None)
        self._lock = threading.Lock()
        self._rooms: dict[str, str | None] = {}
        if SESSION_FILE.exists():
            self._session = json.loads(SESSION_FILE.read_text("utf-8"))
            self._start()

    # ---- sign-in ----
    @property
    def signed_in(self) -> bool:
        return self.manager is not None

    def start_qr_login(self, user_code: str) -> str:
        """Returns the text to show as a QR code."""
        res = self._login.qr_code(CLIENT_ID, SCHEMA, user_code)
        if not res.get("success"):
            raise RuntimeError(res.get("msg") or "Не вдалося отримати QR-код")
        token = res["result"]["qrcode"]
        self._pending = {"user_code": user_code, "token": token}
        return f"tuyaSmart--qrLogin?token={token}"

    def poll_qr_login(self) -> bool:
        """True once the user confirmed the QR code in the phone app."""
        if not self._pending:
            return self.signed_in
        ok, info = self._login.login_result(self._pending["token"], CLIENT_ID, self._pending["user_code"])
        if not ok:
            return False
        self._session = {
            "user_code": self._pending["user_code"],
            "terminal_id": info["terminal_id"],
            "endpoint": info["endpoint"],
            "token_info": {
                "t": info["t"], "uid": info["uid"], "expire_time": info["expire_time"],
                "access_token": info["access_token"], "refresh_token": info["refresh_token"],
            },
        }
        self._pending = None
        self._save()
        self._start()
        return True

    def sign_out(self):
        if self.manager:
            try:
                self.manager.unload()
            except Exception:
                pass
        self.manager = None
        self._session = {}
        SESSION_FILE.unlink(missing_ok=True)

    def _save(self):
        SESSION_FILE.write_text(json.dumps(self._session), "utf-8")

    def _start(self):
        s = self._session
        self.manager = Manager(CLIENT_ID, s["user_code"], s["terminal_id"], s["endpoint"],
                               s["token_info"], _TokenSaver(self))
        self.manager.add_device_listener(_DeviceEvents(self._on_change))
        self.refresh()
        try:
            self.manager.refresh_mq()  # live updates (changes from the phone, wall switches)
        except Exception:
            pass

    # ---- devices ----
    def refresh(self):
        with self._lock:
            self.manager.update_device_cache()
            rooms = {}
            for dev_id in list(self.manager.device_map):
                try:
                    r = self.manager.query_room_by_device(dev_id)
                    rooms[dev_id] = r.name if r else None
                except Exception:
                    rooms[dev_id] = self._rooms.get(dev_id)
            self._rooms = rooms

    def raw_devices(self) -> list[dict[str, Any]]:
        out = []
        for d in list(self.manager.device_map.values()):
            out.append({
                "id": d.id, "name": d.name, "category": d.category, "online": getattr(d, "online", None),
                "product": getattr(d, "product_name", None), "sub": getattr(d, "sub", None),
                "room": self._rooms.get(d.id),
                "status": dict(d.status),
                "functions": {c: {"type": f.type, "values": f.values} for c, f in d.function.items()},
                "status_range": {c: {"type": r.type, "values": r.values} for c, r in d.status_range.items()},
            })
        return out

    def send(self, device_id: str, commands: dict[str, Any]):
        res = self.manager.send_commands(device_id, [{"code": k, "value": v} for k, v in commands.items()])
        if isinstance(res, dict) and not res.get("success", True):
            raise RuntimeError(f"{res.get('msg', 'помилка')} (код {res.get('code')})")
        # Reflect the change at once; the live feed confirms it shortly after.
        dev = self.manager.device_map.get(device_id)
        if dev is not None:
            dev.status.update(commands)
            dev.online = True  # it just accepted a command

    def scenes(self) -> list[dict[str, Any]]:
        try:
            return [{"id": s.scene_id, "home_id": s.home_id, "name": s.name}
                    for s in self.manager.query_scenes()]
        except Exception:
            return []

    def run_scene(self, home_id: str, scene_id: str):
        self.manager.trigger_scene(home_id, scene_id)
