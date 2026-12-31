"""Dump what every keypad button does: uv run python tools/lutron.py <out.json>"""
import asyncio, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.programming import DATA, ask, connect, level, read_all  # noqa: F401 (re-exported for lutron_apply)


async def main():
    b = await connect()
    try:
        now = await read_all(b)
    finally:
        await b.close()
    Path(sys.argv[1]).write_text(json.dumps(now, indent=1))
    for k in sorted(now):
        print(f"{k}: " + "; ".join(f"{n}={level(z)}" for n, z in sorted(now[k]["loads"].items())))

if __name__ == "__main__":
    asyncio.run(main())
