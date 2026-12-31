"""Make keypad buttons match a scenes file (see sample/scenes.json).

    uv run python tools/lutron_apply.py data/scenes.json           show the plan, change nothing
    uv run python tools/lutron_apply.py data/scenes.json --first   ... one add and one removal only
    uv run python tools/lutron_apply.py data/scenes.json --go      save it to the processor

Each button lists every load it should have: a level, "On"/"Off" for a switch, or null to leave a load as it is.
A load that isn't listed is removed from the button. The old programming is saved in data/backups/ first.
LEAP isn't a published API, and the installer's next transfer overwrites this unless they sync first.
"""
import asyncio, json, sys
from datetime import datetime
from pathlib import Path
from lutron import DATA, ask, connect, level, read_all

WARM = {"CurveDimming": {"Curve": {"href": "/curve/5"}}}  # the warm-dim curve on our processor; check yours


def body(b, zone, value):
    if isinstance(value, str):
        return "SwitchedLevelAssignment", {"DelayTime": "0", "SwitchedLevel": value}
    out = {"Level": value, "FadeTime": "2", "DelayTime": "0"}
    if b.devices[zone]["type"] == "ColorTune":
        return "ColorTuningLevelAssignment", {**out, **({"ColorTuningStatus": WARM} if value else {})}
    return "DimmedLevelAssignment", out


def plan(want, now, zones):
    steps = []
    for button, loads in want.items():
        if button not in now:
            raise SystemExit(f"No button called {button!r}")
        have = now[button]["loads"]
        for n, v in loads.items():
            if n not in zones:
                raise SystemExit(f"No load called {n!r}")
            if v is None:
                continue
            if n not in have:
                steps.append(("add", button, n, v))
            elif have[n].get("Level", have[n].get("SwitchedLevel")) != v:
                steps.append(("set", button, n, v))
        steps += [("remove", button, n, None) for n in have if n not in loads]
    return steps


async def main(path: Path, go: bool, first: bool):
    want = json.loads(path.read_text())
    b = await connect()
    try:
        zones = {v["name"].replace("_", " / "): v["zone"] for v in b.devices.values() if v.get("zone")}
        now = await read_all(b, want)
        steps = plan(want, now, zones)
        if first:
            steps = [s for op in ("add", "remove") for s in [x for x in steps if x[0] == op][:1]]
        if go and steps:
            backup = DATA / "backups" / f"{datetime.now():%Y-%m-%d-%H%M%S}.json"
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_text(json.dumps(now, indent=1))
            print("Saved the old programming to", backup)
        for op, button, n, v in steps:
            was = level(now[button]["loads"][n]) if n in now[button]["loads"] else "nothing"
            print(op, "|", button, "|", n, "|", was, "->", "nothing" if v is None else v, end=" ")
            if not go:
                print()
                continue
            href = now[button]["loads"].get(n, {}).get("href")
            if op == "remove":
                s, r = await ask(b, "DeleteRequest", href)
            else:
                key, payload = body(b, zones[n], v)
                if op == "add":
                    payload["AssignableResource"] = {"href": f"/zone/{zones[n]}"}
                    s, r = await ask(b, "CreateRequest", f"{now[button]['preset']}/{key.lower()}", {key: payload})
                else:
                    s, r = await ask(b, "UpdateRequest", href, {key: payload})
            print("->", s, "" if s.startswith("2") else r)
            if not s.startswith("2"):
                raise SystemExit("Stopped at the first refusal; nothing after this was sent.")
        print(len(steps), "steps" if go else "steps to make")
    finally:
        await b.close()

if __name__ == "__main__":
    files = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(files) != 1:
        raise SystemExit(__doc__)
    asyncio.run(main(Path(files[0]), "--go" in sys.argv, "--first" in sys.argv))
