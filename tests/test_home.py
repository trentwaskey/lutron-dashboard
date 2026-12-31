import json

import httpx
import pytest
from fastapi.testclient import TestClient

from server.app import create_app
from server.board import BoardError, Vestaboard, art, layout
from server.lights import LutronLights, match_room

LOCAL = "http://localhost"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "d", simulate=True, background=False), base_url=LOCAL, client=("127.0.0.1", 1)) as c:
        yield c


def test_layout_centers_and_wraps():
    g = layout("hi", 6, 22)
    assert g[2][10:12] == [8, 9] and sum(map(sum, g)) == 17
    with pytest.raises(BoardError, match="Too long by 1 line"):
        layout("a\n" * 6 + "b", 6, 22)
    with pytest.raises(BoardError, match="no flap"):
        layout("héllo", 6, 22)


@pytest.mark.parametrize("size", [(6, 22), (3, 15)])
def test_art_fits(size):
    for seed in range(60):
        g = art(*size, seed)
        assert (len(g), len(g[0])) == size and any(map(any, g))
        assert all(c == 0 or 63 <= c <= 70 for r in g for c in r)


def pads(state):
    return {f"{k['name']}/{b['name']}": b for k in state["keypads"] for b in k["buttons"]}


def test_buttons_act_like_the_wall(client):
    assert client.post("/api/buttons/foyer/all-off/press").status_code == 200
    s = client.get("/api/state").json()
    assert all(z["level"] == 0 for r in s["rooms"] for z in r["zones"])
    assert pads(s)["Foyer/All Off"]["lit"] and not pads(s)["Kitchen/Entertain"]["lit"]
    client.post("/api/buttons/foyer/foyer/press")
    assert pads(client.get("/api/state").json())["Foyer/Foyer"]["lit"]
    client.post("/api/buttons/foyer/foyer/press")  # a toggle: the second press turns it off
    assert not pads(client.get("/api/state").json())["Foyer/Foyer"]["lit"]
    assert client.post("/api/buttons/nope/press").status_code == 404


def test_sample_home_is_complete(client):
    plan, state = client.get("/api/plan").json(), client.get("/api/state").json()
    assert set(plan["rooms"]) == {r["id"] for r in state["rooms"]}
    assert set(plan["shades"]) == {s["id"] for s in state["shades"]}
    zones = {z["id"] for r in state["rooms"] for z in r["zones"]}
    assert all(set(b["loads"]) <= zones for k in state["keypads"] for b in k["buttons"])


def test_zone_and_validation(client):
    assert client.post("/api/zones/110", json={"level": 42}).status_code == 200
    kitchen = next(r for r in client.get("/api/state").json()["rooms"] if r["id"] == "kitchen")
    assert kitchen["zones"][1]["level"] == 42
    assert client.post("/api/zones/110", json={"level": 101}).status_code == 422
    assert client.post("/api/zones/nope", json={"level": 1}).status_code == 404


def test_board_round_trip(client):
    grid = client.post("/api/board/preview", json={"kind": "text", "text": "Drinks in the kitchen"}).json()["grid"]
    assert client.post("/api/board", json={"grid": grid}).status_code == 200
    assert client.get("/api/state").json()["board"]["grid"] == grid
    assert client.post("/api/board", json={"grid": [[0] * 22] * 6}).status_code == 409


def test_access(client):
    key = client.app.state.home.key
    far = TestClient(client.app, base_url="http://mac.local", client=("192.168.4.50", 1), follow_redirects=False)
    assert far.get("/api/state").status_code == 401
    assert far.get("/?key=wrong").status_code == 401
    # Tailscale proxies from loopback, and a rebinding page has a foreign Host: neither counts as local.
    proxied = TestClient(client.app, base_url="http://mac.ts.net", client=("127.0.0.1", 1))
    assert proxied.get("/api/state").status_code == 401
    assert far.get(f"/?key={key}").status_code == 303
    assert far.get("/api/state").status_code == 200
    linked = TestClient(client.app, base_url="http://mac.local", client=("192.168.4.51", 1))
    assert linked.get("/h/wrong").status_code == 401
    assert client.post("/api/buttons/foyer/all-off/press", headers={"origin": "https://evil.example"}).status_code == 403


def test_vestaboard_cloud(tmp_path):
    import asyncio
    seen = []

    def handler(req):
        seen.append(req)
        if req.method == "GET":
            return httpx.Response(200, json={"currentMessage": {"layout": json.dumps([[0] * 15] * 3), "id": "x"}})
        return httpx.Response(200, json={"status": "ok"})

    async def go():
        b = Vestaboard("tok", tmp_path / "b.json", httpx.MockTransport(handler))
        await b.refresh()
        assert (b.rows, b.cols) == (3, 15)  # a Note is recognised by its size
        await b.send(layout("hi", 3, 15))
        with pytest.raises(BoardError, match="more seconds"):
            await b.send(layout("yo", 3, 15))
        b.last_sent, b.transport = 0, httpx.MockTransport(lambda r: httpx.Response(423))
        with pytest.raises(BoardError, match="quiet hours"):
            await b.send(layout("yo", 3, 15))
    asyncio.run(go())
    assert seen[0].headers["x-vestaboard-token"] == "tok"


class FakeBridge:
    areas = {"1": {"name": "Guest Bedroom"}, "2": {"name": "Laundry"}}

    def __init__(self):
        self.devices = {"10": {"type": "Dimmed", "zone": "10", "area": "1", "device_name": "Cans", "current_state": 50},
                        "11": {"type": "Switched", "zone": "11", "area": "2", "device_name": "Fan", "current_state": -1},
                        "20": {"type": "SunnataKeypad", "zone": None, "name": "Guest Bedroom_Position 1 Keypad"},
                        "30": {"type": "KeypadLED", "zone": None, "name": "LED", "current_state": 100},
                        "31": {"type": "KeypadLED", "zone": None, "name": "LED", "current_state": 0}}
        self.buttons = {"8": {"button_name": " Off", "button_number": 2, "parent_device": "20", "button_led": "31"},
                        "7": {"button_name": "Relax", "button_number": 1, "parent_device": "20", "button_led": "30"},
                        "9": {"button_name": "Button 3", "button_number": 3, "parent_device": "20", "button_led": None}}
        self.calls, self.subs = [], {}

    def get_devices(self): return self.devices
    def get_buttons(self): return self.buttons
    def add_subscriber(self, i, cb): self.subs[i] = cb
    async def tap_button(self, i): self.calls.append(("tap", i))
    async def set_value(self, i, v, fade_time=None): self.calls.append((i, v))


def test_lutron_mapping(tmp_path):
    import asyncio
    from server.config import load
    house = load("house", None)
    cache = tmp_path / "k.json"
    cache.write_text(json.dumps({"7": {"loads": {"10": 30}, "toggle": True}, "8": {"loads": {"10": 0}, "toggle": False},
                                 "9": {"loads": {}, "toggle": False}}))
    bridge = FakeBridge()
    lights = LutronLights(house, bridge, lambda: None, cache)
    lights.load()
    assert [(r["name"], r["zones"][0]["fan"]) for r in lights.rooms] == [("Guest bedroom", False), ("Laundry", True)]
    assert match_room("Primary Bath", house["rooms"]) == "bath" and match_room("Primary WIC", house["rooms"]) == "closet"
    pad, = lights.keypads  # the button that does nothing is left out
    assert [(b["name"], b["lit"], b["toggle"]) for b in pad["buttons"]] == [("Relax", True, True), ("Off", False, False)]
    bridge.devices["31"]["current_state"] = 100
    bridge.subs["31"]()  # the wall changed
    assert lights.keypads[0]["buttons"][1]["lit"]
    asyncio.run(lights.press("7"))
    assert bridge.calls == [("tap", "7")]


def test_relay(tmp_path):
    """A press from the public page reaches the house, and nothing outside the allowed list does."""
    import asyncio, base64
    from fakeredis import FakeAsyncRedis, FakeServer
    from server.relay import REPLIES, REQUESTS, STATE, Relay

    async def go():
        app = create_app(tmp_path / "d", simulate=True, background=False)
        store = FakeServer()
        r, phone = FakeAsyncRedis(server=store), FakeAsyncRedis(server=store)
        relay = Relay("https://x", "k")
        async with app.router.lifespan_context(app):
            tasks = [asyncio.create_task(relay._send(r)), asyncio.create_task(relay._receive(r, app))]
            replies = phone.pubsub()
            await replies.subscribe(REPLIES)
            relay.publish('{"a":1}')
            await asyncio.sleep(0.3)
            assert await phone.get(STATE) == b'{"a":1}' and 0 < await phone.ttl(STATE) <= 75

            async def ask(method, path, body=""):
                assert await phone.publish(REQUESTS, json.dumps({"id": "1", "method": method, "path": path, "body": body})) == 1
                async for m in replies.listen():
                    if m["type"] == "message":
                        a = json.loads(m["data"])
                        return a["status"], base64.b64decode(a["body"])
            assert (await ask("POST", "/api/zones/110", '{"level": 42}'))[0] == 200
            assert next(z for x in app.state.home.lights.rooms for z in x["zones"] if z["id"] == "110")["level"] == 42
            assert (await ask("POST", "/api/zones/110", '{"level": 420}'))[0] == 422
            assert (await ask("GET", "/api/plan"))[0] == 200
            for method, path in (("POST", "/api/lights/pair"), ("GET", "/api/state"), ("POST", "/api/zones/../lights/pair"), ("GET", "/h/x")):
                assert (await ask(method, path))[0] == 404
            for t in tasks:
                t.cancel()
    asyncio.run(go())


def test_tokens_connect_without_a_restart(tmp_path):
    from server.app import Home

    async def go():
        h = Home(tmp_path / "d", False, {})
        assert h.sources["shades"]["mode"] == "setup" and not h.shades.live
        h.use_tokens({"TAHOMA_TOKEN": " tok ", "VESTABOARD_TOKEN": ""})
        assert h.shades.live and h.shades.token == "tok" and not h.board.live
        first = h.polls["shades"]
        h.use_tokens({"TAHOMA_TOKEN": "tok"})
        assert h.polls["shades"] is first
        for t in h.tasks:
            t.cancel()
    import asyncio
    asyncio.run(go())


def test_tahoma(tmp_path):
    import asyncio
    from server.shades import TahomaShades
    sent = []
    cmd = lambda *names: {"commands": [{"commandName": n} for n in names]}
    devices = [
        {"deviceURL": "io://1/1", "label": "Bedroom", "definition": cmd("open", "close", "setClosure"),
         "states": [{"name": "core:ClosureState", "value": 30}]},
        {"deviceURL": "rts://1/2", "label": "Den", "definition": cmd("open", "close", "my"), "states": []},
        {"deviceURL": "internal://1/0", "label": "Box", "definition": cmd("getName")}]

    def handler(req):
        if req.method == "GET":
            return httpx.Response(200, json=devices)
        sent.append(json.loads(req.content))
        return httpx.Response(200, json={"execId": "x"})

    async def go():
        house = {"tahoma_pin": "1", "shades": [{"id": "bedroom", "name": "Bedroom"}, {"id": "den", "name": "Study", "rts": "2"}]}
        t = TahomaShades(house, "tok", tmp_path, httpx.MockTransport(handler))
        await t.refresh()
        assert [(s["name"], s["open"], s["positional"]) for s in t.items] == [("Bedroom", 70, True), ("Den", None, False)]
        await t.move({"bedroom": 0, "den": 100})  # the den matched by RTS address, not by name
        await t.refresh()
        assert t.items[1]["open"] == 100  # RTS reports nothing, so the last command stands
    asyncio.run(go())
    assert [a["commands"][0]["name"] for a in sent[0]["actions"]] == ["setClosure", "open"]
    assert sent[0]["actions"][0]["commands"][0]["parameters"] == [100]
