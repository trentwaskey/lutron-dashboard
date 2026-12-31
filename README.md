# Lutron dashboard

A starting point for building your own dashboard on a Lutron RadioRA 3 system, and for bringing the rest of your house into it.

![The dashboard, showing four keypads and what the lit scene does](docs/dashboard.jpg)

RadioRA 3 already knows your rooms, loads, keypads and scenes. This reads all of that from the processor over your own network, keeps it live, and gives you a page and a small web API to build on.

- **Your real keypads, on screen.** Every programmed button, what it does, and whether its LED is lit. A tap presses the real button, so the processor still runs the scene. If the dashboard is off, the house works as before.
- **Every light, live.** Dimmers for each room, and a floor plan that glows with what's on.
- **Your other systems beside it.** I use Somfy shades, Sonos and a Vestaboard. Each is one file, and you can leave out or replace any of them.
- **Tools for the programming itself.** Print what every button does, or edit scenes from a file.

I built it for my own home, so the choice of systems is mine. The Lutron side reads your setup from your processor.

![The floor plan with dimmers for each room](docs/plan.jpg)

## Try it

You need Python 3.12 or 3.13 with [uv](https://docs.astral.sh/uv/), and Node 22 or later. The launcher is a zsh script, and I've only run it on a Mac.

```bash
./home demo
```

Open http://localhost:8000. Demo mode runs the made-up home in `sample/` and touches nothing real. You don't need any Lutron hardware.

## Connect your RadioRA 3

1. Copy `sample/house.json` and `sample/plan.json` into `data/`. Git ignores that folder, so your details stay private.
2. In `data/house.json`, set `lutron_host` to your processor's address, and list your rooms. `aliases` are words to look for in your Lutron area names. An area that matches nothing still appears, under its own name.
3. Run `./home`, choose **Pair Lutron**, and press the button on the processor within three minutes. You only do this once.

That's all the Lutron part needs. Your loads, keypads and scenes come from the processor.

The floor plan is optional work. `data/plan.json` holds SVG paths, one per room, using the room ids from `house.json`. To skip it, set `"rooms": {}` in that file and your rooms appear as buttons instead.

I've tested this on one RadioRA 3 system. The library underneath also supports HomeWorks QSX and Caseta, but I haven't tried them here.

## Make it yours

| To change | Edit |
|---|---|
| Rooms, names, keypad order, city | `data/house.json` |
| The floor plan | `data/plan.json` |
| Colours | The top of `web/src/styles.css`, day first and then night |
| What's on the page | `web/src/App.tsx`. Each section is one block you can move or delete |

### Add another system

The three extra systems all follow the same shape, so copy the closest one. `server/music.py` is the shortest.

1. **Write a file in `server/`** with a class that has `refresh()` to read the device, and a method to control it.
2. **Connect it in `server/app.py`:** add it to `sources`, poll it from `start()`, include it in `state()`, and add a route for its controls.
3. **Show it in `web/src/App.tsx`** with a `Panel`, and add its type to `web/src/home.ts`.
4. **If you use the remote link,** add its route to `ALLOWED` in `server/relay.py`. Anything not listed there is refused.

The page updates by itself whenever the state changes.

### The systems included

| System | What it needs |
|---|---|
| Sonos | Nothing. It is found on the network |
| Somfy, through a TaHoma gateway | The gateway PIN in `data/house.json`, and a Developer Mode token as `TAHOMA_TOKEN` in `.env` |
| Vestaboard | A Read and Write token as `VESTABOARD_TOKEN` in `.env` |

Copy `.env.example` to `.env` to add tokens. A system you haven't connected shows as "Not connected". Somfy RTS shades never report where they are, so the dashboard shows the last thing it sent.

### Use only the API

You can ignore the page and build your own, or call this from something else:

| | |
|---|---|
| `GET /api/state` | Rooms, levels, keypads, LEDs and the other systems |
| `/api/live` | The same as a WebSocket, sent again on every change |
| `POST /api/buttons/{id}/press` | Press a keypad button |
| `POST /api/zones/{id}` | Set a light, with `{"level": 40}` |

For example, from the computer it runs on:

```bash
curl -X POST localhost:8000/api/zones/110 -H 'Content-Type: application/json' -d '{"level": 40}'
```

Other devices need the private link that `./home lan` prints. That command also opens the dashboard to phones and tablets on the same Wi-Fi.

## Read and edit the programming

```bash
uv run python tools/lutron.py programming.json
uv run python tools/lutron_apply.py scenes.json
```

The first prints what every button does and saves it. The second compares your buttons with a scenes file (see `sample/scenes.json`) and shows what it would change. It saves nothing until you add `--go`, and it backs up the old programming first. It can add and remove loads, and set levels and warm dim.

Read this before you edit a real system:

- **A listed button is matched exactly.** Any load you leave out of that button is removed from it. Use `null` to keep a load as it is.
- **Your installer can overwrite it.** The next transfer from Lutron Designer replaces your edits unless they sync from the processor first, so tell them.
- **It isn't an official API.** This uses LEAP, the processor's local protocol, through [pylutron-caseta](https://github.com/gurumitts/pylutron-caseta). Editing scenes this way isn't something Lutron publishes, and a firmware update could break it.
- **Check the warm-dim curve.** `WARM` in `tools/lutron_apply.py` points at the curve on my processor, and yours may differ.
- **Button types aren't handled.** Changing toggle to single action, for example, still needs Designer.

The dashboard itself never edits programming. It only reads it, presses buttons and sets levels.

## Layout

```
home            starts everything
server/         one file per system; app.py ties them together
web/src/        the page (React)
web/api/        the relay, for reaching the house from anywhere
tools/          reading and editing Lutron programming
sample/         a made-up home, used by demo mode and the tests
tests/
data/           your home, certificates and backups; never committed
```

## From anywhere

Optional. The computer at home only ever connects outward, so no router port is opened. A page and a small relay run on Vercel, and messages pass through Redis. The relay forwards a short list of actions and nothing else.

Deploy `web/` to Vercel with these environment variables:

| Name | What it is |
|---|---|
| `HOME_KEY` | The secret in your private link, `https://<site>/h/<HOME_KEY>`. 24 characters or more |
| `HOME_AGENT_KEY` | A different secret, used only by the computer at home. 24 characters or more |
| `REDIS_URL` | A Redis with pub/sub, over TLS (`rediss://`) |
| `VITE_HOME_NAME` | Optional. The name on the browser tab |
| `TAHOMA_TOKEN`, `VESTABOARD_TOKEN` | Optional. The computer at home collects them from here |

Then set `CLOUD_URL` and `CLOUD_AGENT_KEY` (the same value as `HOME_AGENT_KEY`) in `.env` and restart. There is no login: anyone with the link can control the house. To cancel a link, change `HOME_KEY` and redeploy.

This part has been tested locally, not yet on Vercel.

## Tests

```bash
uv run pytest
```

This is a personal project. It isn't affiliated with Lutron, Somfy, Sonos or Vestaboard.
