import json
from app import devices as dv
from app.demo import DEVICES


def by_id(i):
    return next(d for d in DEVICES if d["id"] == i)


def test_kinds():
    kinds = {d["id"]: dv.kind_of(d) for d in DEVICES}
    assert kinds["demo-1"] == "light" and kinds["demo-3"] == "climate"
    assert kinds["demo-4"] == "sensor" and kinds["demo-6"] == "cover"
    assert kinds["demo-7"] == "plug" and kinds["demo-8"] == "switch"


def test_light_tiles_and_commands():
    t = dv.to_tile(by_id("demo-1"))
    assert t["on"] and t["brightness"] == 80 and t["temp"] == 30
    assert dv.to_commands(by_id("demo-1"), "brightness", 100) == {"switch_led": True, "bright_value_v2": 1000}
    assert dv.to_commands(by_id("demo-1"), "brightness", 1)["bright_value_v2"] == 20
    c = dv.to_commands(by_id("demo-1"), "color", {"h": 120, "s": 50})
    assert c["work_mode"] == "colour" and json.loads(c["colour_data_v2"]) == {"h": 120, "s": 500, "v": 1000}
    # colour mode: brightness goes into the colour's v
    c = dv.to_commands(by_id("demo-2"), "brightness", 50)
    assert json.loads(c["colour_data_v2"])["v"] == 500
    # v1 bulb 25..255
    assert dv.to_commands(by_id("demo-5"), "brightness", 100)["bright_value"] == 255
    assert dv.to_tile(by_id("demo-5"))["brightness"] == 41


def test_climate_and_sensor():
    t = dv.to_tile(by_id("demo-3"))
    assert t["target"] == 23 and t["min"] == 16 and t["current"] == 25 and "cold" in t["modes"]
    assert dv.to_commands(by_id("demo-3"), "target", 24) == {"temp_set": 24}
    assert dv.to_commands(by_id("demo-3"), "fan", "high") == {"windspeed": "high"}
    s = dv.to_tile(by_id("demo-4"))
    assert s["temperature"] == 23.1 and s["humidity"] == 46 and s["battery"] == 80


def test_scaled_target():
    d = {"id": "x", "name": "x", "category": "wk", "status": {"temp_set": 215, "switch": True},
         "functions": {"switch": {"type": "Boolean", "values": "{}"},
                       "temp_set": {"type": "Integer", "values": json.dumps({"min": 50, "max": 350, "scale": 1, "step": 5})}},
         "status_range": {}}
    assert dv.to_tile(d)["target"] == 21.5 and dv.to_tile(d)["step"] == 0.5
    assert dv.to_commands(d, "target", 22) == {"temp_set": 220}


def test_switches():
    t = dv.to_tile(by_id("demo-8"))
    assert [c["code"] for c in t["channels"]] == ["switch_1", "switch_2"] and t["on"]
    assert dv.to_commands(by_id("demo-8"), "power", False) == {"switch_1": False, "switch_2": False}
    assert dv.to_commands(by_id("demo-8"), "channel", {"code": "switch_2", "on": True}) == {"switch_2": True}
    p = dict(by_id("demo-7")); p["status"] = {"switch_1": True, "cur_power": 15230}
    assert dv.to_tile(p)["power_w"] == 1523.0


def test_light_with_partial_status():
    # A real bulb that reported only its switch: no made-up values, but its controls stay available.
    d = {"id": "b", "name": "b", "category": "dj", "online": True, "status": {"switch_led": True},
         "functions": {"switch_led": {"type": "Boolean", "values": "{}"},
                       "bright_value_v2": {"type": "Integer", "values": json.dumps({"min": 10, "max": 1000, "scale": 0, "step": 1})},
                       "temp_value_v2": {"type": "Integer", "values": json.dumps({"min": 0, "max": 1000, "scale": 0, "step": 1})}},
         "status_range": {}}
    t = dv.to_tile(d)
    assert "brightness" not in t and "temp" not in t and t["caps"] == ["brightness", "temp"]
    assert dv.to_commands(d, "brightness", 50) == {"switch_led": True, "bright_value_v2": 505}
