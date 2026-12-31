"""Read what each Lutron keypad button does. Lookups only: nothing here changes the system."""
import asyncio
from pylutron_caseta.smartbridge import Smartbridge

from .config import DATA, load

KINDS = ["dimmedlevelassignment", "switchedlevelassignment", "colortuninglevelassignment",
         "whitetuninglevelassignment", "spectrumtuninglevelassignment", "warmdimassignment"]


async def connect():
    b = Smartbridge.create_tls(load("house")["lutron_host"], *(str(DATA / f"lutron-{k}.pem") for k in ("key", "cert", "ca")))
    await asyncio.wait_for(b.connect(), 20)
    return b


async def ask(b, verb, url, body=None):
    r = await asyncio.wait_for(b._leap.request(verb, url, body), 10)
    return str(r.Header.StatusCode), r.Body


async def read_all(b, only=None, skip=None):
    """{"Room / Button": {"href", "type", "loads": {name: assignment}}}. Filter is a lookup; it changes nothing."""
    zones = {v["zone"]: v["name"].replace("_", " / ") for v in b.devices.values() if v.get("zone")}
    skip = load("house").get("skip_areas", []) if skip is None else skip  # areas with no lights, to save lookups
    areas = [a for a, v in b.areas.items() if v["name"] not in skip]
    gate, out = asyncio.Semaphore(6), {}

    async def lookup(preset, kind, area):
        where = {"Binary": {"Operator": "=", "Left": {"Resource": {"href": "$1/assignableresource/associatedarea"}},
                            "Right": {"Resource": {"href": f"/area/{area}"}}}}
        async with gate:
            s, body = await ask(b, "CreateRequest", f"{preset}/{kind}/commandprocessor",
                                {"Command": {"CommandType": "Filter", "FilterParameters": {"Where": where}}})
        if not s.startswith("2"):
            raise RuntimeError(f"{preset} {kind} {s}")
        return [x for v in (body or {}).values() for x in v]

    async def button(i, x):
        _, body = await ask(b, "ReadRequest", f"/button/{i}")
        info = body["Button"]
        _, body = await ask(b, "ReadRequest", info["ProgrammingModel"]["href"])
        pm = body["ProgrammingModel"]
        toggle = pm.get("AdvancedToggleProperties")
        presets = ({"on": toggle["PrimaryPreset"], "off": toggle["SecondaryPreset"]} if toggle else {"": pm["Preset"]})
        room = b.devices[x["parent_device"]]["name"].split("_")[0]
        label = (info.get("Engraving") or {}).get("Text", "").strip() or info["Name"]
        if only and f"{room} / {label}" not in only:
            return
        for side, p in presets.items():
            found = await asyncio.gather(*(lookup(p["href"], k, a) for k in KINDS for a in areas))
            loads = {zones.get(z["AssignableResource"]["href"].split("/")[-1], "?"): z for f in found for z in f}
            out[f"{room} / {label}" + (f" ({side})" if side else "")] = {"button": i, "preset": p["href"], "type": pm["ProgrammingModelType"], "loads": loads}

    await asyncio.gather(*(button(i, x) for i, x in b.buttons.items()))
    return out


def level(z):
    s = str(z.get("Level", z.get("SwitchedLevel")))
    c = z.get("ColorTuningStatus") or {}
    return s + (" warm-dim" if "CurveDimming" in c else f" {c}" if c else "") + (f" after {z['DelayTime']}" if z.get("DelayTime", "0") != "0" else "")



def targets(entry):
    """{zone id: level} for one button; switched loads become 0 or 100."""
    out = {}
    for z in entry["loads"].values():
        level = z.get("Level", z.get("SwitchedLevel"))
        out[z["AssignableResource"]["href"].split("/")[-1]] = {"On": 100, "Off": 0}.get(level, level)
    return out
