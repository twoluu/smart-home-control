"""A pretend Smart Life account, so the panel can be tried without signing in."""
from __future__ import annotations

import copy
import json
import threading
from typing import Any


def _int(mn, mx, scale=0, step=1):
    return {"type": "Integer", "values": json.dumps({"min": mn, "max": mx, "scale": scale, "step": step})}


def _enum(*r):
    return {"type": "Enum", "values": json.dumps({"range": list(r)})}


BOOL = {"type": "Boolean", "values": "{}"}
JSON_COLOUR = {"type": "Json", "values": json.dumps({"h": {"min": 0, "max": 360}, "s": {"min": 0, "max": 1000}, "v": {"min": 0, "max": 1000}})}

BULB_FN = {"switch_led": BOOL, "work_mode": _enum("white", "colour", "scene", "music"),
           "bright_value_v2": _int(10, 1000), "temp_value_v2": _int(0, 1000), "colour_data_v2": JSON_COLOUR}

DEVICES: list[dict[str, Any]] = [
    {"id": "demo-1", "name": "Люстра", "category": "dj", "online": True, "room": "Вітальня",
     "status": {"switch_led": True, "work_mode": "white", "bright_value_v2": 800, "temp_value_v2": 300,
                "colour_data_v2": json.dumps({"h": 30, "s": 1000, "v": 1000})},
     "functions": BULB_FN, "status_range": {}},
    {"id": "demo-2", "name": "LED-стрічка", "category": "dd", "online": True, "room": "Вітальня",
     "status": {"switch_led": False, "work_mode": "colour", "bright_value_v2": 1000, "temp_value_v2": 500,
                "colour_data_v2": json.dumps({"h": 200, "s": 900, "v": 700})},
     "functions": BULB_FN, "status_range": {}},
    {"id": "demo-3", "name": "Кондиціонер", "category": "kt", "online": True, "room": "Вітальня",
     "status": {"switch": False, "temp_set": 23, "temp_current": 25, "mode": "cold", "windspeed": "auto"},
     "functions": {"switch": BOOL, "temp_set": _int(16, 30), "mode": _enum("cold", "hot", "auto", "wind", "dehumidification"),
                   "windspeed": _enum("auto", "low", "mid", "high")},
     "status_range": {"temp_current": _int(-20, 50)}},
    {"id": "demo-4", "name": "Датчик клімату", "category": "wsdcg", "online": True, "room": "Вітальня",
     "status": {"va_temperature": 231, "va_humidity": 46, "battery_percentage": 80},
     "functions": {}, "status_range": {"va_temperature": _int(-200, 600, 1), "va_humidity": _int(0, 100)}},
    {"id": "demo-5", "name": "Світло", "category": "dj", "online": True, "room": "Спальня",
     "status": {"switch_led": False, "bright_value": 120, "temp_value": 40},
     "functions": {"switch_led": BOOL, "bright_value": _int(25, 255), "temp_value": _int(0, 255)}, "status_range": {}},
    {"id": "demo-6", "name": "Штори", "category": "cl", "online": True, "room": "Спальня",
     "status": {"control": "stop", "percent_control": 70, "percent_state": 70},
     "functions": {"control": _enum("open", "stop", "close"), "percent_control": _int(0, 100)}, "status_range": {}},
    {"id": "demo-7", "name": "Обігрівач", "category": "cz", "online": True, "room": "Спальня",
     "status": {"switch_1": False, "cur_power": 0},
     "functions": {"switch_1": BOOL}, "status_range": {"cur_power": _int(0, 50000, 1)}},
    {"id": "demo-8", "name": "Вимикач", "category": "kg", "online": True, "room": "Кухня",
     "status": {"switch_1": True, "switch_2": False},
     "functions": {"switch_1": BOOL, "switch_2": BOOL}, "status_range": {}},
    {"id": "demo-9", "name": "Чайник", "category": "cz", "online": False, "room": "Кухня",
     "status": {"switch_1": False}, "functions": {"switch_1": BOOL}, "status_range": {}},
    {"id": "demo-10", "name": "Нічник", "category": "dj", "online": True, "room": "Коридор",
     "status": {"switch_led": True, "bright_value_v2": 200},
     "functions": {"switch_led": BOOL, "bright_value_v2": _int(10, 1000)}, "status_range": {}},
]

SCENES = [{"id": "s-cozy", "home_id": "demo", "name": "Затишно"},
          {"id": "s-night", "home_id": "demo", "name": "Ніч"},
          {"id": "s-away", "home_id": "demo", "name": "Нікого вдома"}]


class DemoClient:
    signed_in = True
    demo = True

    def __init__(self):
        self._devices = {d["id"]: copy.deepcopy(d) for d in DEVICES}
        self._lock = threading.Lock()

    def refresh(self):
        pass

    def raw_devices(self):
        with self._lock:
            return copy.deepcopy(list(self._devices.values()))

    def send(self, device_id: str, commands: dict[str, Any]):
        with self._lock:
            dev = self._devices[device_id]
            if not dev["online"]:
                raise RuntimeError("Пристрій не в мережі (код 2001)")
            dev["status"].update(commands)
            if "percent_control" in commands:
                dev["status"]["percent_state"] = commands["percent_control"]
            if "switch_1" in commands and "cur_power" in dev["status"]:
                dev["status"]["cur_power"] = 15230 if commands["switch_1"] else 0

    def scenes(self):
        return SCENES

    def run_scene(self, home_id: str, scene_id: str):
        lights = [d for d in self._devices.values() if "switch_led" in d["functions"]]
        for d in lights:
            if scene_id == "s-cozy":
                on = d["id"] in ("demo-1", "demo-2", "demo-10")
            elif scene_id == "s-night":
                on = d["id"] == "demo-10"
            else:
                on = False
            d["status"]["switch_led"] = on
        if scene_id == "s-away":
            self._devices["demo-3"]["status"]["switch"] = False

    def sign_out(self):
        pass
