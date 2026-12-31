"""Somfy shades through the TaHoma gateway's local API (Developer Mode), or simulated until a token exists."""
from __future__ import annotations

import asyncio
import hashlib
import ssl
from pathlib import Path

import httpx


def rts_level(level: int) -> int:
    """RTS motors only go all the way, so anything in between becomes the nearer end."""
    return 100 if level >= 50 else 0


class SimulatedShades:
    live = False

    def __init__(self, house: dict):
        self.items = [dict(s, positional="rts" not in s) for s in house["shades"]]

    async def refresh(self):
        pass

    async def move(self, levels: dict[str, int]):
        for s in self.items:
            if s["id"] in levels:
                level = levels[s["id"]]
                s["open"] = level if s["positional"] else rts_level(level)


class TahomaShades:
    live = True

    def __init__(self, house: dict, token: str, data: Path, transport: httpx.AsyncBaseTransport | None = None):
        self.house, self.token, self.transport = house, token, transport
        self.host, self.port = f"gateway-{house['tahoma_pin']}.local", 8443
        self.pin_file = data / "tahoma.pem"
        self.items: list[dict] = []
        self.urls: dict[str, str] = {}
        self.sent: dict[str, int] = {}  # RTS motors never report back, so remember what we last asked for
        self.client: httpx.AsyncClient | None = None

    def _context(self) -> ssl.SSLContext:
        # The gateway's certificate comes from Somfy's private authority. Remember the one it shows
        # the first time and accept only that one afterwards.
        if not self.pin_file.exists():
            self.pin_file.write_text(ssl.get_server_certificate((self.host, self.port), timeout=5))
        ctx = ssl.create_default_context(cadata=self.pin_file.read_text())
        ctx.check_hostname = False
        ctx.verify_flags = (ctx.verify_flags | ssl.VERIFY_X509_PARTIAL_CHAIN) & ~ssl.VERIFY_X509_STRICT
        return ctx

    async def _call(self, method: str, path: str, **kw):
        if not self.client:
            verify = True if self.transport else await asyncio.to_thread(self._context)
            self.client = httpx.AsyncClient(
                base_url=f"https://{self.host}:{self.port}/enduser-mobile-web/1/enduserAPI/", timeout=10,
                headers={"Authorization": f"Bearer {self.token}"}, verify=verify, transport=self.transport)
        r = await self.client.request(method, path, **kw)
        r.raise_for_status()
        return r.json()

    async def refresh(self):
        named = {s["name"].lower(): s["id"] for s in self.house["shades"]}
        channels = {s["rts"]: s["id"] for s in self.house["shades"] if "rts" in s}
        items, urls = [], {}
        for d in await self._call("GET", "setup/devices"):
            commands = {c["commandName"] for c in d.get("definition", {}).get("commands", [])}
            if not {"open", "close"} <= commands:
                continue
            url, label = d["deviceURL"], d.get("label", "Shade")
            # A shade that house.json lists, by RTS address or by name, joins the floor plan and scenes.
            shade_id = channels.get(url.rsplit("/", 1)[-1]) or named.get(label.lower()) or hashlib.sha1(url.encode()).hexdigest()[:10]
            closure = next((s.get("value") for s in d.get("states", []) if s["name"] == "core:ClosureState"), None)
            urls[shade_id] = url
            items.append({"id": shade_id, "name": label, "positional": "setClosure" in commands,
                          "open": self.sent.get(shade_id) if closure is None else 100 - int(closure)})
        self.items, self.urls = items, urls

    async def move(self, levels: dict[str, int]):
        actions = []
        for s in self.items:
            if s["id"] not in levels:
                continue
            level = levels[s["id"]]
            command = ({"name": "setClosure", "parameters": [100 - level]} if s["positional"]
                       else {"name": "open" if rts_level(level) else "close"})
            actions.append({"deviceURL": self.urls[s["id"]], "commands": [command]})
        if actions:
            await self._call("POST", "exec/apply", json={"label": "Home dashboard", "actions": actions})
            for s in self.items:
                if s["id"] in levels and not s["positional"]:
                    s["open"] = self.sent[s["id"]] = rts_level(levels[s["id"]])
