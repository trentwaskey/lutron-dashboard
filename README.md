# Lutron dashboard

A wall-tablet and phone dashboard built around the keypads of a Lutron RadioRA 3 system, with Somfy shades, Sonos and a Vestaboard beside them.

![The dashboard, showing four keypads and what the lit scene does](docs/dashboard.jpg)

The keypads on screen are the ones on the wall. The program reads each button, what it does and its LED from the processor, and a tap presses the real button, so the processor still runs every scene. If the dashboard is off, the house works as before.

The band across the top has one thread per light. A thread turns warm when its light comes on.

![The floor plan with dimmers for each room](docs/plan.jpg)

## Try it

You need Python 3.12 or 3.13 with [uv](https://docs.astral.sh/uv/), and Node 22 or later. The launcher is a zsh script, written on a Mac.

```bash
./home demo
```

Open http://localhost:8000. Demo mode runs the made-up home in `sample/` and touches nothing real.

## Use it with your house

1. Copy `sample/house.json` and `sample/plan.json` into `data/` and edit them. Git ignores `data/`.
2. Run `./home`, choose **Pair Lutron**, and press the button on the processor within three minutes.
3. For shades and the Vestaboard, copy `.env.example` to `.env` and add their tokens.

| System | What it needs |
|---|---|
| Lutron RadioRA 3 | `lutron_host` in `data/house.json`, and one press of the processor's button |
| Sonos | Nothing. It is found on the network |
| Somfy | The gateway PIN in `data/house.json`, and a TaHoma Developer Mode token as `TAHOMA_TOKEN` |
| Vestaboard | A Read and Write token as `VESTABOARD_TOKEN` |

`./home lan` opens it to phones and tablets on the same Wi-Fi and prints a private link for them.

RTS shades never report where they are, so the dashboard shows the last thing it sent.

## How it talks to Lutron

It uses LEAP, the processor's local protocol, through [pylutron-caseta](https://github.com/gurumitts/pylutron-caseta). Pairing creates a certificate that stays in `data/`.

| | |
|---|---|
| Dashboard | Reads programming, levels and LEDs. Presses buttons and sets levels. It never edits programming |
| `tools/lutron.py` | Prints what every button does, and saves it to a file |
| `tools/lutron_apply.py` | Edits scenes: adds or removes loads, sets levels and warm dim. Shows a plan first, and backs up before saving |

Editing scenes this way isn't a published Lutron API, so a firmware update could break it. An installer's next transfer from Designer also overwrites the edits unless they sync from the processor first. Button types, such as toggle or single action, are not handled here.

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

The Mac at home only ever connects outward, so no router port is opened. A page and a small relay run on Vercel, and messages pass through Redis. The relay forwards a short list of actions and nothing else.

Deploy `web/` to Vercel with these environment variables:

| Name | What it is |
|---|---|
| `HOME_KEY` | The secret in your private link, `https://<site>/h/<HOME_KEY>`. 24 characters or more |
| `HOME_AGENT_KEY` | A different secret, used only by the Mac. 24 characters or more |
| `REDIS_URL` | A Redis with pub/sub, over TLS (`rediss://`) |
| `VITE_HOME_NAME` | Optional. The name on the browser tab |
| `TAHOMA_TOKEN`, `VESTABOARD_TOKEN` | Optional. The Mac collects them from here |

Then set `CLOUD_URL` and `CLOUD_AGENT_KEY` (the same value as `HOME_AGENT_KEY`) in `.env` and restart. There is no login: anyone with the link can control the house. To cancel a link, change `HOME_KEY` and redeploy.

This part has been tested locally, not yet on Vercel.

## Tests

```bash
uv run pytest
```

This is a personal project. It isn't affiliated with Lutron, Somfy, Sonos or Vestaboard.
