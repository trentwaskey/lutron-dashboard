"""Lights and keypads. Lutron RadioRA 3 over its local LEAP interface, or the simulated sample house."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import timedelta
from pathlib import Path

from pylutron_caseta import _LEAP_DEVICE_TYPES
from pylutron_caseta.pairing import async_pair
from pylutron_caseta.smartbridge import Smartbridge

from .config import load
from .programming import read_all, targets

log = logging.getLogger("home.lights")
DIMMABLE = set(_LEAP_DEVICE_TYPES["light"])
SWITCHED = set(_LEAP_DEVICE_TYPES["switch"]) - {"KeypadLED", "CCO"}


def match_room(area: str, rooms: list[dict]) -> str | None:
    """Match a Lutron area name to a room. The longest alias wins, so 'Guest Bedroom' is not 'Bedroom'."""
    area, best = area.lower(), (0, None)
    for room in rooms:
        for alias in room["aliases"]:
            if alias in area and len(alias) > best[0]:
                best = (len(alias), room["id"])
    return best[1]


def is_fan(name: str) -> bool:
    return name.lower() in ("fan", "range hood")


def zone(zone_id: str, name: str, level: int, dimmable: bool) -> dict:
    return {"id": zone_id, "name": name, "level": level, "dimmable": dimmable, "fan": is_fan(name)}


class SimulatedLights:
    live = False

    def __init__(self):
        house, demo = load("house", None), load("lights", None)
        self.rooms = [{"id": r["id"], "name": r["name"], "zones": [
            zone(z["id"], z["name"], 0, z["dimmable"]) for z in demo["rooms"][r["id"]]]} for r in house["rooms"]]
        self.keypads = [{"id": area, "name": next(r["name"] for r in house["rooms"] if r["id"] == match_room(area, house["rooms"])),
                         "buttons": [{"id": f"{area}/{b['name']}".replace(" ", "-").lower(), "lit": False, **b} for b in buttons]}
                        for area, buttons in demo["keypads"].items()]
        self._apply(self._button("kitchen/entertain")["loads"])

    def _button(self, button_id: str) -> dict:
        return next(b for k in self.keypads for b in k["buttons"] if b["id"] == button_id)

    def _apply(self, loads: dict[str, int]):
        zones = {z["id"]: z for r in self.rooms for z in r["zones"]}
        for i, level in loads.items():
            zones[i]["level"] = level
        for k in self.keypads:
            for b in k["buttons"]:
                b["lit"] = bool(b["loads"]) and all(zones[i]["level"] == v for i, v in b["loads"].items())

    async def set_zone(self, zone_id: str, level: int):
        self._apply({zone_id: level})

    async def press(self, button_id: str):
        b = self._button(button_id)
        self._apply({i: 0 for i in b["loads"]} if b["toggle"] and b["lit"] else b["loads"])


class LutronLights:
    live = True

    def __init__(self, house: dict, bridge: Smartbridge, changed, cache: Path):
        self.house, self.bridge, self.changed, self.cache = house, bridge, changed, cache
        self.rooms: list[dict] = []
        self.keypads: list[dict] = []
        self.programming: dict[str, dict] = json.loads(cache.read_text()) if cache.exists() else {}

    def load(self):
        by_id = {r["id"]: {"id": r["id"], "name": r["name"], "zones": []} for r in self.house["rooms"]}
        for dev_id, dev in self.bridge.get_devices().items():
            if dev.get("type") not in DIMMABLE | SWITCHED or not dev.get("zone"):
                continue
            area = self.bridge.areas.get(dev.get("area"), {}).get("name", "Other")
            room_id = match_room(area, self.house["rooms"]) or f"area-{dev.get('area')}"
            room = by_id.setdefault(room_id, {"id": room_id, "name": area, "zones": []})
            room["zones"].append(zone(dev_id, dev.get("device_name") or dev["name"],
                                      max(0, dev.get("current_state") or 0), dev["type"] in DIMMABLE))
            self.bridge.add_subscriber(dev_id, self._sync)
        self.rooms = [r for r in by_id.values() if r["zones"]]
        for b in self.bridge.get_buttons().values():
            if b.get("button_led"):
                self.bridge.add_subscriber(b["button_led"], self._sync)
        self._sync()

    async def read_programming(self):
        """What each button does, for the previews. About half a minute, so the last answer is kept on disk."""
        found = await read_all(self.bridge, skip=self.house.get("skip_areas", []))
        self.programming = {e["button"]: {"loads": targets(e), "toggle": k.endswith("(on)")}
                            for k, e in found.items() if not k.endswith("(off)")}
        self.cache.write_text(json.dumps(self.programming))
        self._sync()

    def _sync(self):
        devices = self.bridge.get_devices()
        for room in self.rooms:
            for z in room["zones"]:
                z["level"] = max(0, devices[z["id"]].get("current_state") or 0)
        pads: dict[str, dict] = {}
        for i, b in self.bridge.get_buttons().items():
            does = self.programming.get(i)
            if self.programming and not (does and does["loads"]):
                continue  # an unprogrammed button does nothing, so leave it off the screen
            area = (devices.get(b["parent_device"], {}).get("name") or "").split("_")[0]
            room_id = match_room(area, self.house["rooms"])
            name = next((r["name"] for r in self.house["rooms"] if r["id"] == room_id), area)
            pad = pads.setdefault(b["parent_device"], {"id": b["parent_device"], "name": name, "buttons": []})
            pad["buttons"].append({"id": i, "name": (b.get("button_name") or "").strip(), "order": b.get("button_number", 0),
                                   "lit": (devices.get(b.get("button_led"), {}).get("current_state") or 0) > 0,
                                   "toggle": bool(does and does["toggle"]), "loads": does["loads"] if does else {}})
        for pad in pads.values():
            pad["buttons"].sort(key=lambda b: b["order"])
        names = {r["id"]: r["name"] for r in self.house["rooms"]}
        order = [names[i] for i in self.house.get("keypad_order", []) if i in names] + list(names.values())
        self.keypads = sorted(pads.values(), key=lambda p: order.index(p["name"]) if p["name"] in order else 99)
        self.changed()

    async def set_zone(self, zone_id: str, level: int, fade: float = 0.4):
        z = next(z for r in self.rooms for z in r["zones"] if z["id"] == zone_id)
        await self.bridge.set_value(zone_id, level, fade_time=timedelta(seconds=fade) if z["dimmable"] else None)

    async def press(self, button_id: str):
        """Exactly what a finger on the wall does. The processor runs the scene."""
        await self.bridge.tap_button(button_id)


class Pairing:
    """Certificate files for the processor, created once by pressing its button."""

    def __init__(self, folder):
        self.folder = folder
        self.files = {k: folder / f"lutron-{k}.pem" for k in ("key", "cert", "ca")}

    @property
    def paired(self) -> bool:
        return all(f.exists() for f in self.files.values())

    async def pair(self, host: str, ready):
        data = await async_pair(host, ready)
        self.folder.mkdir(exist_ok=True)
        for k, f in self.files.items():
            fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as out:
                out.write(data[k])

    async def connect(self, house: dict, changed) -> LutronLights:
        bridge = Smartbridge.create_tls(house["lutron_host"], *(str(self.files[k]) for k in ("key", "cert", "ca")))
        try:
            await asyncio.wait_for(bridge.connect(), 30)
        except BaseException:
            await bridge.close()
            raise
        lights = LutronLights(house, bridge, changed, self.folder / "keypads.json")
        lights.load()
        return lights
