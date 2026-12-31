"""The link to the public dashboard. This Mac only ever connects outward, so no router port is opened.

Vercel holds the page and the tokens. A Redis channel carries messages between it and this Mac:
state goes up when something changes, and button presses come down. Presses are never stored, so one
sent while this Mac is offline is refused on the spot instead of running later.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import re

import httpx
import redis.asyncio as redis

log = logging.getLogger("home.relay")
STATE, REQUESTS, REPLIES = "home:state", "home:requests", "home:replies"
BEAT, EXPIRES = 30, 75
# Everything the public page may do. Pairing Lutron stays on the home network.
ALLOWED = re.compile(r"(GET /api/plan|GET /api/art/[\w-]+|POST /api/(buttons/[\w/-]+/press|zones/[\w/-]+|shades/[\w-]+|music/[\w-]+|board|board/preview))")


class Relay:
    def __init__(self, url: str, key: str):
        self.url, self.key = url.rstrip("/"), key
        self.latest: str | None = None
        self.wake = asyncio.Event()

    @classmethod
    def from_env(cls, env: dict[str, str]) -> Relay | None:
        url, key = env.get("CLOUD_URL"), env.get("CLOUD_AGENT_KEY")
        return cls(url, key) if url and key else None

    def publish(self, state: str):
        self.latest = state
        self.wake.set()

    async def config(self) -> dict[str, str]:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f"{self.url}/api/agent", headers={"Authorization": f"Bearer {self.key}"})
        r.raise_for_status()
        return r.json()

    async def run(self, app, home):
        wait = 2
        while True:
            try:
                config = await self.config()
                home.use_tokens(config)
                async with redis.from_url(config["REDIS_URL"], health_check_interval=30) as r:
                    log.info("connected to %s", self.url)
                    wait = 2
                    async with asyncio.TaskGroup() as g:
                        g.create_task(self._send(r))
                        g.create_task(self._receive(r, app))
                        g.create_task(self._watch_tokens(home, config["REDIS_URL"]))
            except* Exception as e:
                log.warning("relay: %s", "; ".join(type(x).__name__ for x in e.exceptions))  # never log the URL: it holds a password
            await asyncio.sleep(wait)
            wait = min(wait * 2, 60)

    async def _watch_tokens(self, home, redis_url: str):
        while True:
            await asyncio.sleep(300)
            with contextlib.suppress(httpx.HTTPError):
                config = await self.config()
                home.use_tokens(config)
                if config["REDIS_URL"] != redis_url:
                    raise ConnectionError("The relay moved")

    async def _send(self, r: redis.Redis):
        sent = None
        while True:
            self.wake.clear()
            state = self.latest
            if state:
                await r.set(STATE, state, ex=EXPIRES)  # doubles as the heartbeat: no state means nobody is home
                if state != sent:
                    await r.publish(STATE, state)
                    sent = state
                    await asyncio.sleep(0.15)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), BEAT)

    async def _receive(self, r: redis.Redis, app):
        local = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 0)), base_url="http://localhost", timeout=12)
        async with local, r.pubsub() as channel, asyncio.TaskGroup() as g:
            await channel.subscribe(REQUESTS)
            async for m in channel.listen():
                if m["type"] == "message":
                    g.create_task(self._answer(r, local, m["data"]))

    async def _answer(self, r: redis.Redis, local: httpx.AsyncClient, raw: bytes):
        try:
            q = json.loads(raw)
            reply = {"id": q["id"], "status": 404, "type": "application/json", "body": ""}
            if ALLOWED.fullmatch(f"{q['method']} {q['path']}"):
                a = await local.request(q["method"], q["path"], content=q.get("body") or "", headers={"Content-Type": "application/json"})
                reply |= {"status": a.status_code, "type": a.headers.get("content-type", "application/json"), "body": base64.b64encode(a.content).decode()}
            await r.publish(REPLIES, json.dumps(reply))
        except (ValueError, KeyError, httpx.HTTPError) as e:
            log.warning("relay request: %r", e)
