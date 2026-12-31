"""Sonos over the local network."""
from __future__ import annotations

import asyncio

import soco
from soco.discovery import scan_network


class Sonos:
    def __init__(self):
        self.zones: dict[str, soco.SoCo] = {}
        self.players: list[dict] = []
        self.art: dict[str, str] = {}

    def _find(self):
        found = soco.discover(timeout=3) or scan_network() or set()
        self.zones = {z.uid: z for z in found if z.is_visible}
        if not self.zones:
            raise RuntimeError("No Sonos speakers found")

    def _read(self) -> list[dict]:
        if not self.zones:
            self._find()
        players, art = [], {}
        for uid, zone in sorted(self.zones.items(), key=lambda kv: (kv[1].player_name != "Living Room", kv[1].player_name)):
            lead = zone.group.coordinator if zone.group else zone
            track = lead.get_current_track_info()
            state = lead.get_current_transport_info()["current_transport_state"]
            tv = lead.is_playing_tv
            if track.get("album_art") and not tv:
                art[uid] = track["album_art"]
            players.append({
                "id": uid, "name": zone.player_name, "playing": state in ("PLAYING", "TRANSITIONING"), "tv": tv,
                "title": "TV audio" if tv else track.get("title") or "", "artist": "" if tv else track.get("artist") or "",
                "album": "" if tv else track.get("album") or "", "volume": zone.volume,
                "art": f"/api/art/{uid}?v={abs(hash(art[uid]))}" if uid in art else None})
        self.art = art
        return players

    async def refresh(self):
        try:
            self.players = await asyncio.to_thread(self._read)
        except Exception:
            self.zones, self.players = {}, []  # look for the speakers again next time
            raise

    async def command(self, uid: str, action: str, volume: int | None = None):
        def run():
            zone = self.zones[uid]
            lead = zone.group.coordinator if zone.group else zone
            if action == "volume":
                zone.volume = volume
            else:
                {"play": lead.play, "pause": lead.pause, "next": lead.next, "previous": lead.previous}[action]()
        await asyncio.to_thread(run)

    async def pause_all(self):
        for p in self.players:
            if p["playing"] and not p["tv"]:
                await self.command(p["id"], "pause")


class SimulatedSonos(Sonos):
    def __init__(self):
        super().__init__()
        self.players = [
            {"id": "sim-living", "name": "Living Room", "playing": True, "tv": False, "title": "The Rapture Pt.III",
             "artist": "&ME", "album": "", "volume": 24, "art": None},
            {"id": "sim-bedroom", "name": "Bedroom", "playing": False, "tv": False, "title": "", "artist": "",
             "album": "", "volume": 12, "art": None}]

    async def refresh(self):
        pass

    async def command(self, uid, action, volume=None):
        p = next(p for p in self.players if p["id"] == uid)
        if action == "volume":
            p["volume"] = volume
        elif action in ("play", "pause"):
            p["playing"] = action == "play"
