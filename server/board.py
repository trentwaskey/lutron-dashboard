"""Vestaboard: character codes, message layout, generated art, and the Cloud API client."""
from __future__ import annotations

import asyncio
import json
import math
import random
import textwrap
import time

import httpx

RED, ORANGE, YELLOW, GREEN, BLUE, VIOLET, WHITE, BLACK = range(63, 71)
CODES = {" ": 0, **{chr(64 + i): i for i in range(1, 27)}, **{c: 27 + i for i, c in enumerate("1234567890")}}
CODES |= {"!": 37, "@": 38, "#": 39, "$": 40, "(": 41, ")": 42, "-": 44, "+": 46, "&": 47, "=": 48, ";": 49,
          ":": 50, "'": 52, '"': 53, "%": 54, ",": 55, ".": 56, "/": 59, "?": 60, "°": 62,
          "🟥": 63, "🟧": 64, "🟨": 65, "🟩": 66, "🟦": 67, "🟪": 68, "⬜": 69, "⬛": 70}
SWAPS = {"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...", "\ufe0f": ""}
MIN_GAP = 15.0  # Vestaboard drops messages sent faster than one per 15 seconds


class BoardError(Exception):
    pass


def layout(text: str, rows: int, cols: int) -> list[list[int]]:
    """Center text on the board, wrapping words. Raises if it cannot fit or be shown."""
    for a, b in SWAPS.items():
        text = text.replace(a, b)
    text = text.upper()
    bad = sorted({c for c in text if c not in CODES and c != "\n"})
    if bad:
        raise BoardError(f"The board has no flap for {' '.join(bad)}")
    lines: list[str] = []
    for raw in text.strip("\n").split("\n"):
        lines += textwrap.wrap(raw, cols, break_on_hyphens=False) or [""]
    if not any(line.strip() for line in lines):
        raise BoardError("Write something first")
    if len(lines) > rows:
        over = len(lines) - rows
        raise BoardError(f"Too long by {over} line{'s' if over > 1 else ''}")
    grid = [[0] * cols for _ in range(rows)]
    top = (rows - len(lines)) // 2
    for r, line in enumerate(lines):
        left = (cols - len(line)) // 2
        for c, ch in enumerate(line):
            grid[top + r][left + c] = CODES[ch]
    return grid


def clean(text: str) -> str:
    """Drop characters the board cannot show (for track titles, not for typed messages)."""
    for a, b in SWAPS.items():
        text = text.replace(a, b)
    return " ".join("".join(c for c in text.upper() if c in CODES).split())


def art(rows: int, cols: int, seed: int | None = None) -> list[list[int]]:
    rng = random.Random(seed)
    return rng.choice([_sunset, _skyline, _tide])(rows, cols, rng)


def _sunset(rows, cols, rng):
    sky = [VIOLET, RED, ORANGE, YELLOW]
    horizon = max(2, rows - 2)
    cx, radius = rng.uniform(cols * .3, cols * .7), rng.uniform(cols * .12, cols * .18)
    grid = []
    for r in range(rows):
        row = []
        for c in range(cols):
            if r < horizon:
                d = math.hypot(c - cx, (horizon - .3 - r) * 2)
                band = min(3, int(r / horizon * 4 + rng.random() * .5))
                row.append(WHITE if d < radius else YELLOW if d < radius + 2 else sky[band])
            else:
                row.append(ORANGE if abs(c - cx) < radius and (c + r) % 2 else BLUE)
        grid.append(row)
    return grid


def _skyline(rows, cols, rng):
    heights: list[int] = []
    while len(heights) < cols:
        heights += [rng.randint(1, max(1, rows - 2))] * rng.randint(2, 4)
    grid = [[VIOLET if r < rows / 3 else BLUE if r < rows - 1 else 0 for _ in range(cols)] for r in range(rows)]
    for c in range(cols):
        for r in range(rows - heights[c], rows):
            grid[r][c] = YELLOW if rng.random() < .16 else 0
    return grid


def _tide(rows, cols, rng):
    phase, length = rng.uniform(0, 6), rng.uniform(5, 9)
    ramp = [WHITE, BLUE, BLUE, GREEN, BLUE, 0]
    return [[ramp[int((r * 1.4 + 1.6 * math.sin((c + phase) / length * math.tau)) + 2) % len(ramp)]
             for c in range(cols)] for r in range(rows)]


class Vestaboard:
    URL = "https://cloud.vestaboard.com/"

    def __init__(self, token: str | None, cache, transport: httpx.AsyncBaseTransport | None = None):
        self.token, self.cache = token, cache
        self.rows, self.cols, self.grid = 6, 22, [[0] * 22 for _ in range(6)]
        self.last_sent, self.transport, self.lock = 0.0, transport, asyncio.Lock()
        if cache.exists():
            self._take(json.loads(cache.read_text()))
        elif not token:
            self.grid = layout("GOOD EVENING\n\nWELCOME HOME", 6, 22)

    @property
    def live(self) -> bool:
        return bool(self.token)

    def _take(self, grid):
        self.grid, self.rows, self.cols = grid, len(grid), len(grid[0])

    async def _call(self, method: str, **kw) -> dict:
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as c:
                r = await c.request(method, self.URL, headers={"X-Vestaboard-Token": self.token}, **kw)
        except httpx.HTTPError as e:
            raise BoardError("Couldn't reach Vestaboard") from e
        if r.status_code == 423:
            raise BoardError("The board is in quiet hours")
        if r.status_code in (401, 403):
            raise BoardError("Vestaboard rejected the token")
        if r.is_error:
            raise BoardError(f"Vestaboard answered with an error ({r.status_code})")
        return r.json()

    async def refresh(self):
        if not self.live:
            return
        raw = (await self._call("GET"))["currentMessage"]["layout"]
        self._take(json.loads(raw) if isinstance(raw, str) else raw)

    async def send(self, grid: list[list[int]]):
        if len(grid) != self.rows or any(len(r) != self.cols for r in grid):
            raise BoardError(f"This board is {self.rows} by {self.cols}")
        if not any(any(r) for r in grid):
            raise BoardError("The board doesn't accept a blank message")
        async with self.lock:
            if self.live:
                wait = MIN_GAP - (time.monotonic() - self.last_sent) if self.last_sent else 0
                if wait > 0:
                    raise BoardError(f"The board needs {math.ceil(wait)} more seconds")
                await self._call("POST", json={"characters": grid})
                self.last_sent = time.monotonic()
            self._take(grid)
            self.cache.parent.mkdir(exist_ok=True)
            self.cache.write_text(json.dumps(grid))
