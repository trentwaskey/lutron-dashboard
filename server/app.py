"""One small server that owns every device connection and pushes state to every screen."""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import os
import secrets
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import weather as weather_api
from .board import BoardError, Vestaboard, art, clean, layout
from .config import ROOT, load
from .lights import Pairing, SimulatedLights
from .music import SimulatedSonos, Sonos
from .relay import Relay
from .shades import SimulatedShades, TahomaShades

log = logging.getLogger("home")
LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}
COOKIE = "home_key"


def read_env(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and not line.startswith("#"))
    return {k.strip(): v.strip().strip("\"'") for k, v in pairs}


class Home:
    def __init__(self, data: Path, simulate: bool, env: dict[str, str]):
        self.house, self.plan = (load(n, None if simulate else data) for n in ("house", "plan"))
        self.data, self.simulate = data, simulate
        self.data.mkdir(parents=True, exist_ok=True)
        self.tz = ZoneInfo(self.house["timezone"])
        self.pairing = Pairing(data)
        self.pair_state: dict = {"step": "idle", "message": ""}
        self.lights = SimulatedLights()
        self.music = SimulatedSonos() if simulate else Sonos()
        self.board = Vestaboard(None, data / "board.json")
        self.shades = SimulatedShades(self.house)
        self.weather: dict | None = None
        # "setup" means nothing real is connected yet, and the dashboard shows no controls for it.
        self.sources = {k: {"mode": "simulated" if simulate else "setup", "detail": "" if simulate else d} for k, d in {
            "lights": "Lutron isn't paired yet.", "board": "Add VESTABOARD_TOKEN to connect the board.",
            "music": "", "shades": "Add TAHOMA_TOKEN to connect the shades."}.items()}
        if not simulate:
            self.sources["music"] = {"mode": "connecting", "detail": "Looking for Sonos"}
        self.tokens: dict[str, str] = {}
        self.polls: dict[str, asyncio.Task] = {}
        self.relay = None if simulate else Relay.from_env(env)
        self.env = env
        self.sockets: set[WebSocket] = set()
        self.dirty = asyncio.Event()
        self.tasks: set[asyncio.Task] = set()
        self.key = self._key()

    def _key(self) -> str:
        f = self.data / "access.key"
        if not f.exists():
            fd = os.open(f, os.O_WRONLY | os.O_CREAT, 0o600)
            with os.fdopen(fd, "w") as out:
                out.write(secrets.token_urlsafe(24))
        return f.read_text().strip()

    def state(self) -> dict:
        return {**{k: self.house.get(k, "") for k in ("name", "building", "timezone")}, "rooms": self.lights.rooms, "keypads": self.lights.keypads,
                "board": {"rows": self.board.rows, "cols": self.board.cols, "grid": self.board.grid},
                "players": self.music.players, "shades": self.shades.items, "weather": self.weather,
                "sources": self.sources, "pairing": self.pair_state}

    def changed(self):
        self.dirty.set()

    def spawn(self, coro):
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)
        return t

    def use_tokens(self, tokens: dict[str, str]):
        """Connect (or reconnect) whatever just got a new token, without a restart."""
        for name, source, job, every in (("VESTABOARD_TOKEN", "board", self._board, 60), ("TAHOMA_TOKEN", "shades", self._shades, 10)):
            token = (tokens.get(name) or "").strip()
            if not token or token == self.tokens.get(name):
                continue
            self.tokens[name] = token
            if name == "TAHOMA_TOKEN":
                self.shades = TahomaShades(self.house, token, self.data)
            else:
                self.board = Vestaboard(token, self.data / "board.json")
            self.sources[source] = {"mode": "connecting", "detail": ""}
            if source in self.polls:
                self.polls[source].cancel()
            self.polls[source] = self.spawn(self._poll(job, every))
        self.changed()

    def start(self):
        self.spawn(self._broadcast())
        self.spawn(self._poll(self._weather, 900))
        if not self.simulate:
            self.spawn(self._poll(self._music, 3))
            if self.pairing.paired:
                self.spawn(self._connect_lights())
            self.use_tokens(self.env)

    async def _broadcast(self):
        last = None
        while True:
            await self.dirty.wait()
            self.dirty.clear()
            msg = json.dumps(self.state())
            if msg != last:
                last = msg
                if self.relay:
                    self.relay.publish(msg)
                for ws in list(self.sockets):
                    try:
                        await asyncio.wait_for(ws.send_text(msg), 2)
                    except Exception:
                        self.sockets.discard(ws)
            await asyncio.sleep(0.05)

    async def _poll(self, job, every: float):
        while True:
            await job()
            self.changed()
            await asyncio.sleep(every)

    async def _source(self, name: str, job, detail: str, failed: str):
        try:
            await job()
            self.sources[name] = {"mode": "live", "detail": detail}
        except Exception as e:
            log.warning("%s: %r", name, e)
            self.sources[name] = {"mode": "offline", "detail": str(e) if isinstance(e, BoardError) else failed}

    async def _music(self):
        await self._source("music", self.music.refresh, "Sonos", "Can't find Sonos. Check this Mac is on your home Wi-Fi, and that the app running this program is allowed under Privacy & Security, Local Network.")

    async def _board(self):
        await self._source("board", self.board.refresh, "Vestaboard", "Can't reach Vestaboard.")

    async def _shades(self):
        await self._source("shades", self.shades.refresh, "Somfy TaHoma", "The TaHoma gateway isn't answering. Check Developer Mode and the token.")

    async def _weather(self):
        try:
            self.weather = await weather_api.fetch(self.house)
        except Exception as e:
            log.warning("weather: %r", e)
            self.weather = None

    async def _connect_lights(self):
        while True:
            self.sources["lights"] = {"mode": "connecting", "detail": "Connecting to Lutron"}
            self.changed()
            try:
                self.lights = await self.pairing.connect(self.house, self.changed)
                self.sources["lights"] = {"mode": "live", "detail": "Lutron RadioRA 3"}
                self.changed()
                self.spawn(self._programming())
                return
            except Exception as e:
                log.warning("lutron: %r", e)
                self.sources["lights"] = {"mode": "offline", "detail": "Paired, but the processor isn't answering. Retrying."}
                self.changed()
                await asyncio.sleep(30)

    async def _programming(self):
        while True:
            try:
                await self.lights.read_programming()
            except Exception as e:
                log.warning("keypad programming: %r", e)
            await asyncio.sleep(6 * 3600)

    async def pair(self):
        def ready():
            self.pair_state = {"step": "press", "message": "Press the button on the Lutron processor now. You have three minutes."}
            self.changed()
        try:
            await self.pairing.pair(self.house["lutron_host"], ready)
            self.pair_state = {"step": "done", "message": "Paired."}
            self.spawn(self._connect_lights())
        except TimeoutError:
            self.pair_state = {"step": "failed", "message": "The button wasn't pressed in time. Try again."}
        except Exception as e:
            log.warning("pairing: %r", e)
            self.pair_state = {"step": "failed", "message": "Couldn't reach the Lutron processor. Is this Mac on your home Wi-Fi?"}
        self.changed()

    def compose(self, kind: str, text: str = "") -> list[list[int]]:
        rows, cols = self.board.rows, self.board.cols
        small = rows < 6
        now = datetime.now(self.tz)
        if kind == "text":
            return layout(text, rows, cols)
        if kind == "art":
            return art(rows, cols)
        if kind == "playing":
            p = next((p for p in self.music.players if p["playing"] and p["title"] and not p["tv"]), None)
            if not p:
                raise BoardError("Nothing is playing")
            title, artist = clean(p["title"])[:cols], clean(p["artist"])[:cols]
            return layout(f"{artist}\n{title}" if small else f"NOW PLAYING\n\n{artist}\n{title}", rows, cols)
        if not self.weather:
            raise BoardError("Weather isn't available right now")
        sunset = datetime.fromisoformat(self.weather["sunset"][0]).strftime("%-I:%M %p")
        if kind == "golden":
            return layout(f"GOLDEN HOUR\n{sunset}" if small else f"GOLDEN HOUR\nSUNSET {sunset}\n\n🟨🟨🟧🟧🟥🟥🟪🟪🟥🟥🟧🟧🟨🟨", rows, cols)
        if kind == "weather":
            part = "MORNING" if now.hour < 12 else "AFTERNOON" if now.hour < 17 else "EVENING"
            w, city = self.weather, self.house["city"].upper()
            deg = "" if small else "°"
            if small:
                return layout(f"{city} {w['temp']}{deg}\nRAIN {w['rain']}%", rows, cols)
            return layout(f"GOOD {part}\n\n{city} {w['temp']}{deg}\nRAIN {w['rain']}%\nSUNSET {sunset}", rows, cols)
        raise BoardError("Unknown message")


class Level(BaseModel):
    level: int = Field(ge=0, le=100)


class Compose(BaseModel):
    kind: str
    text: str = Field("", max_length=400)


class Grid(BaseModel):
    grid: list[list[int]]


class Music(BaseModel):
    action: str = Field(pattern="^(play|pause|next|previous|volume)$")
    volume: int | None = Field(None, ge=0, le=100)


def hostname(value: str) -> str:
    return urlparse(f"//{value}").hostname or ""


def allowed(home: Home, conn) -> bool:
    """This Mac is trusted. Every other device needs the key. Going by Host as well as address keeps
    proxied requests (Tailscale) and DNS-rebinding pages from passing as local."""
    local = conn.client and conn.client.host in LOCAL_NAMES and hostname(conn.headers.get("host", "")) in LOCAL_NAMES
    return bool(local) or hmac.compare_digest(conn.cookies.get(COOKIE, "").encode(), home.key.encode())


def same_origin(conn) -> bool:
    origin = conn.headers.get("origin")
    return origin is None or urlparse(origin).netloc == conn.headers.get("host")


def create_app(data: Path | None = None, simulate: bool | None = None, background: bool = True) -> FastAPI:
    env = {**read_env(ROOT / ".env"), **os.environ}
    simulate = env.get("HOME_SIMULATE") == "1" if simulate is None else simulate

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.home = home = Home(data or ROOT / ("data/demo" if simulate else "data"), simulate, env)
        if background:
            home.start()
            if home.relay:
                home.spawn(home.relay.run(app, home))
        yield
        for t in list(home.tasks):
            t.cancel()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def home() -> Home:
        return app.state.home

    @app.middleware("http")
    async def guard(request: Request, call_next):
        key = request.query_params.get("key")
        if key and request.method == "GET" and hmac.compare_digest(key.encode(), home().key.encode()):
            r = RedirectResponse("/", 303)
            r.set_cookie(COOKIE, key, max_age=31536000, httponly=True, samesite="lax",
                         secure=request.headers.get("x-forwarded-proto") == "https")
            return r
        if request.url.path.startswith("/h/") and hmac.compare_digest(request.url.path[3:].encode(), home().key.encode()):
            r = await call_next(request)
            r.set_cookie(COOKIE, home().key, max_age=31536000, httponly=True, samesite="lax")
            return r
        if not allowed(home(), request):
            return Response("Open the private link printed by ./home lan.", 401)
        if request.method != "GET" and not same_origin(request):
            return Response("Wrong origin", 403)
        return await call_next(request)

    @app.exception_handler(BoardError)
    async def board_error(_, e: BoardError):
        return JSONResponse({"detail": str(e)}, 409)

    @app.websocket("/api/live")
    async def live(ws: WebSocket):
        if not allowed(home(), ws) or not same_origin(ws):
            await ws.close(4401)
            return
        await ws.accept()
        await ws.send_text(json.dumps(home().state()))
        home().sockets.add(ws)
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            home().sockets.discard(ws)

    @app.get("/api/state")
    async def state():
        return home().state()

    @app.get("/api/plan")
    async def plan():
        return home().plan

    @app.post("/api/buttons/{button_id:path}/press")
    async def press(button_id: str):
        h = home()
        if not any(b["id"] == button_id for k in h.lights.keypads for b in k["buttons"]):
            raise HTTPException(404, "No such button")
        try:
            await h.lights.press(button_id)
        except Exception as e:
            log.warning("press: %r", e)
            raise HTTPException(502, "Lutron didn't respond") from e
        h.changed()

    @app.post("/api/zones/{zone_id:path}")
    async def zone(zone_id: str, body: Level):
        h = home()
        if not any(z["id"] == zone_id for r in h.lights.rooms for z in r["zones"]):
            raise HTTPException(404, "No such light")
        try:
            await h.lights.set_zone(zone_id, body.level)
        except Exception as e:
            log.warning("zone: %r", e)
            raise HTTPException(502, "Lutron didn't respond") from e
        h.changed()

    @app.post("/api/shades/{shade_id}")
    async def shade(shade_id: str, body: Level):
        h = home()
        if not any(s["id"] == shade_id for s in h.shades.items):
            raise HTTPException(404, "No such shade")
        try:
            await h.shades.move({shade_id: body.level})
        except Exception as e:
            log.warning("shade: %r", e)
            raise HTTPException(502, "The shade didn't respond") from e
        h.changed()

    @app.post("/api/music/{player_id}")
    async def music(player_id: str, body: Music):
        h = home()
        if not any(p["id"] == player_id for p in h.music.players):
            raise HTTPException(404, "No such speaker")
        if body.action == "volume" and body.volume is None:
            raise HTTPException(422, "Volume is missing")
        try:
            await h.music.command(player_id, body.action, body.volume)
        except Exception as e:
            log.warning("music: %r", e)
            raise HTTPException(502, "Sonos couldn't do that") from e
        with contextlib.suppress(Exception):
            await h.music.refresh()
        h.changed()

    @app.get("/api/art/{player_id}")
    async def album_art(player_id: str):
        url = home().music.art.get(player_id)  # only ever a URL Sonos reported
        if not url:
            raise HTTPException(404)
        try:
            async with httpx.AsyncClient(timeout=8, follow_redirects=True) as c:
                r = await c.get(url)
        except httpx.HTTPError as e:
            raise HTTPException(502) from e
        kind = r.headers.get("content-type", "")
        if r.is_error or not kind.startswith("image/") or "svg" in kind:
            raise HTTPException(404)
        return Response(r.content, media_type=kind, headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/api/board/preview")
    async def preview(body: Compose):
        return {"grid": home().compose(body.kind, body.text)}

    @app.post("/api/board")
    async def send(body: Grid):
        if any(not 0 <= c <= 71 for row in body.grid for c in row):
            raise BoardError("That isn't a board message")
        await home().board.send(body.grid)
        home().changed()

    @app.post("/api/lights/pair")
    async def pair():
        h = home()
        if h.simulate:
            raise HTTPException(409, "Pairing is off in demo mode")
        if h.lights.live or h.pairing.paired:
            raise HTTPException(409, "Lutron is already paired")
        if h.pair_state["step"] not in ("connecting", "press"):
            h.pair_state = {"step": "connecting", "message": "Contacting the processor"}
            h.changed()
            h.spawn(h.pair())

    dist = ROOT / "web" / "dist"
    if dist.exists():
        @app.get("/h/{key}")
        async def private_link(key: str):
            return FileResponse(dist / "index.html")

        app.mount("/", StaticFiles(directory=dist, html=True))
    return app
