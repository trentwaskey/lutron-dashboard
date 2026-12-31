"""Where the house is described. Yours lives in data/, which git ignores; sample/ is a made-up one."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "sample"
DATA = ROOT / "data"


def load(name: str, folder: Path | None = DATA) -> dict:
    """name.json from your folder, or the sample when you haven't written one (or folder is None)."""
    mine = folder / f"{name}.json" if folder else None
    return json.loads((mine if mine and mine.exists() else SAMPLE / f"{name}.json").read_text())
