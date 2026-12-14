"""Turns Tuya devices (data points) into simple tiles for the panel, and panel
actions back into Tuya commands.

A raw device is a dict: id, name, category, online, room, status {code: value},
functions {code: {type, values}}, status_range {code: {type, values}}.
"""
from __future__ import annotations

import json
import re
from typing import Any

NO_ROOM = "Без кімнати"

SWITCH_CODE = re.compile(r"^(switch|switch_\d+|switch_usb\d+|switch_led_\d+)$")
TEMP_CODES = ("temp_current", "va_temperature", "temp_indoor", "temp_value_current")
HUMIDITY_CODES = ("humidity_value", "va_humidity", "humidity_indoor", "humidity_current")

LIGHT_CATS = {"dj", "dd", "fwd", "xdd", "dc", "tgq", "gyd", "tyndj", "sxd", "fsd"}
PLUG_CATS = {"cz", "pc"}
AC_CATS = {"kt", "ktkzq"}
HEAT_CATS = {"wk", "qn", "rs", "wkf"}


def _values(spec: dict | None) -> dict:
    if not spec:
        return {}
    v = spec.get("values")
    if isinstance(v, str):
        try:
            v = json.loads(v) if v else {}
        except ValueError:
            v = {}
    return v or {}


class IntRange:
    def __init__(self, spec: dict | None, default_max: int = 1000):
        v = _values(spec)
        self.min = int(v.get("min", 0))
        self.max = int(v.get("max", default_max))
        self.scale = int(v.get("scale", 0))
        self.step = int(v.get("step", 1)) or 1

    # raw <-> real value (e.g. 255 with scale 1 -> 25.5)
    def real(self, raw) -> float:
        return float(raw) / (10 ** self.scale)

    def raw(self, real: float) -> int:
        r = round(real * (10 ** self.scale))
        r = round((r - self.min) / self.step) * self.step + self.min
        return max(self.min, min(self.max, int(r)))

    # raw <-> percent 0..100
    def pct(self, raw) -> int:
        if self.max == self.min:
            return 100
        return max(0, min(100, round((float(raw) - self.min) * 100 / (self.max - self.min))))

    def from_pct(self, pct: float) -> int:
        raw = self.min + (self.max - self.min) * max(0.0, min(100.0, float(pct))) / 100
        return self.raw(raw / (10 ** self.scale))


def _spec(dev: dict, code: str) -> dict | None:
    return dev["functions"].get(code) or dev.get("status_range", {}).get(code)


def _first(codes, pool) -> str | None:
    for c in codes:
        if c in pool:
            return c
    return None


def _enum(dev: dict, code: str) -> list[str]:
    return list(_values(_spec(dev, code)).get("range", []))


def _json_status(value) -> dict:
    if isinstance(value, dict):
        return value
    try:
        return json.loads(value) if value else {}
    except (TypeError, ValueError):
        return {}


def _real_status(dev: dict, codes) -> float | None:
    code = _first(codes, dev["status"])
    if code is None:
        return None
    try:
        return round(IntRange(_spec(dev, code)).real(dev["status"][code]), 1)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- reading

def kind_of(dev: dict) -> str:
    f, cat = dev["functions"], dev.get("category")
    if "switch_led" in f or (cat in LIGHT_CATS and _first(("bright_value", "bright_value_v2"), f)):
        return "light"
    if "temp_set" in f or cat in AC_CATS:
        return "climate"
    if "percent_control" in f or ("control" in f and set(_enum(dev, "control")) & {"open", "close"}):
        return "cover"
    if any(SWITCH_CODE.match(c) for c in f):
        return "plug" if cat in PLUG_CATS else "switch"
    if _first(TEMP_CODES + HUMIDITY_CODES, dev["status"]):
        return "sensor"
    return "other"


def to_tile(dev: dict) -> dict[str, Any]:
    st, f = dev["status"], dev["functions"]
    kind = kind_of(dev)
    tile: dict[str, Any] = {
        "id": dev["id"], "name": dev["name"], "room": dev.get("room") or NO_ROOM,
        "online": dev.get("online") is not False, "kind": kind, "category": dev.get("category"),
    }

    if kind == "light":
        tile["on"] = bool(st.get("switch_led"))
        mode = st.get("work_mode", "white")
        tile["mode"] = "colour" if mode == "colour" else "white"
        b = _first(("bright_value_v2", "bright_value"), f)
        t = _first(("temp_value_v2", "temp_value"), f)
        c = _first(("colour_data_v2", "colour_data"), f)
        caps = []
        if b:
            caps.append("brightness")
            if b in st:
                tile["brightness"] = max(1, IntRange(_spec(dev, b)).pct(st[b]))
        if t:
            caps.append("temp")
            if t in st:
                tile["temp"] = IntRange(_spec(dev, t)).pct(st[t])
        if c:
            caps.append("color")
            col = _json_status(st.get(c))
            smax = 1000 if c.endswith("_v2") else 255
            if col:
                tile["color"] = {"h": int(col.get("h", 0)), "s": round(int(col.get("s", smax)) * 100 / smax)}
            if tile["mode"] == "colour" and col:
                tile["brightness"] = max(1, round(int(col.get("v", smax)) * 100 / smax))
        tile["caps"] = caps

    elif kind == "climate":
        power = _first(("switch",), f)
        tile["on"] = bool(st.get(power)) if power else True
        if "temp_set" in f:
            r = IntRange(_spec(dev, "temp_set"), 40)
            tile["target"] = r.real(st.get("temp_set", r.min))
            tile["min"], tile["max"] = r.real(r.min), r.real(r.max)
            tile["step"] = r.step / (10 ** r.scale)
        tile["current"] = _real_status(dev, TEMP_CODES)
        if "mode" in f:
            tile["mode"], tile["modes"] = st.get("mode"), _enum(dev, "mode")
        fan = _first(("fan_speed_enum", "windspeed", "level"), f)
        if fan and _spec(dev, fan).get("type") == "Enum":
            tile["fan"], tile["fans"] = st.get(fan), _enum(dev, fan)

    elif kind == "cover":
        if "percent_control" in f:
            pos = st.get("percent_state", st.get("percent_control"))
            tile["position"] = IntRange(_spec(dev, "percent_control"), 100).pct(pos or 0)
        tile["actions"] = [a for a in ("open", "stop", "close") if a in _enum(dev, "control")] or ["open", "stop", "close"]

    elif kind in ("switch", "plug", "other"):
        chans = []
        for code, spec in f.items():
            if spec.get("type") == "Boolean" and (SWITCH_CODE.match(code) or kind == "other"):
                chans.append({"code": code, "on": bool(st.get(code)), "label": _channel_label(code)})
        chans.sort(key=lambda c: (not c["code"].startswith("switch"), _natural(c["code"])))
        tile["channels"] = chans
        tile["on"] = any(c["on"] for c in chans)
        if chans and kind == "other":
            tile["kind"] = "switch"
        power = _first(("cur_power", "power"), st)
        if power and isinstance(st[power], (int, float)):
            tile["power_w"] = round(IntRange(_spec(dev, power)).real(st[power]), 1)

    t, h = _real_status(dev, TEMP_CODES), _real_status(dev, HUMIDITY_CODES)
    if kind != "climate" and t is not None:
        tile["temperature"] = t
    if h is not None:
        tile["humidity"] = round(h)
    if isinstance(st.get("battery_percentage"), (int, float)):
        tile["battery"] = st["battery_percentage"]
    return tile


def _natural(code: str):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", code)]


def _channel_label(code: str) -> str:
    m = re.match(r"^switch_(\d+)$", code)
    if m:
        return f"Канал {m.group(1)}"
    m = re.match(r"^switch_usb(\d+)$", code)
    if m:
        return f"USB {m.group(1)}"
    return {"switch": "Живлення", "child_lock": "Блокування від дітей", "light": "Підсвітка"}.get(code, code)


# ---------------------------------------------------------------- writing

def to_commands(dev: dict, action: str, value: Any) -> dict[str, Any]:
    """Panel action -> Tuya commands {code: value}."""
    st, f = dev["status"], dev["functions"]
    kind = kind_of(dev)

    if action == "power":
        on = bool(value)
        if kind == "light":
            return {"switch_led": on}
        if kind == "climate":
            return {"switch": on}
        chans = [c for c, s in f.items() if s.get("type") == "Boolean" and SWITCH_CODE.match(c)]
        if not chans:
            raise ValueError("Пристрій не має вимикача")
        return {c: on for c in chans}

    if action == "channel":
        code, on = value["code"], bool(value["on"])
        if code not in f:
            raise ValueError("Невідомий канал")
        return {code: on}

    if kind == "light":
        b = _first(("bright_value_v2", "bright_value"), f)
        t = _first(("temp_value_v2", "temp_value"), f)
        c = _first(("colour_data_v2", "colour_data"), f)
        smax = 1000 if c and c.endswith("_v2") else 255
        if action == "brightness":
            pct = max(1, min(100, float(value)))
            if st.get("work_mode") == "colour" and c:
                col = _json_status(st.get(c))
                col.setdefault("h", 0); col.setdefault("s", smax)
                col["v"] = max(1, round(pct * smax / 100))
                return {"switch_led": True, c: json.dumps({k: int(col[k]) for k in ("h", "s", "v")})}
            if not b:
                raise ValueError("Лампа не має регулювання яскравості")
            return {"switch_led": True, b: IntRange(_spec(dev, b)).from_pct(pct)}
        if action == "temp":
            if not t:
                raise ValueError("Лампа не має теплого/холодного білого")
            cmd = {"switch_led": True, t: IntRange(_spec(dev, t)).from_pct(float(value))}
            if "work_mode" in f:
                cmd["work_mode"] = "white"
            return cmd
        if action == "color":
            if not c:
                raise ValueError("Лампа не має кольору")
            old = _json_status(st.get(c))
            v = int(old.get("v", smax)) or smax
            col = {"h": int(value["h"]) % 360, "s": max(0, min(smax, round(float(value["s"]) * smax / 100))), "v": v}
            cmd = {"switch_led": True, c: json.dumps(col)}
            if "work_mode" in f:
                cmd["work_mode"] = "colour"
            return cmd

    if kind == "climate":
        if action == "target":
            return {"temp_set": IntRange(_spec(dev, "temp_set"), 40).raw(float(value))}
        if action == "mode":
            if value not in _enum(dev, "mode"):
                raise ValueError("Невідомий режим")
            return {"mode": value}
        if action == "fan":
            fan = _first(("fan_speed_enum", "windspeed", "level"), f)
            if not fan or value not in _enum(dev, fan):
                raise ValueError("Невідома швидкість")
            return {fan: value}

    if kind == "cover":
        if action == "cover":
            if value not in ("open", "stop", "close"):
                raise ValueError("Невідома дія")
            return {"control": value}
        if action == "position":
            return {"percent_control": IntRange(_spec(dev, "percent_control"), 100).from_pct(float(value))}

    raise ValueError(f"Дія «{action}» не підтримується цим пристроєм")
