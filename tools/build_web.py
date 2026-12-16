"""Bundle the game's pure-Python modules for the browser version (docs/play).

The page loads docs/play/deepdelve.json into Pyodide, so the web game runs the very same
rules as the terminal one. Run by the leaderboard workflow before publishing; not committed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULES = ["__init__", "mapgen", "game", "runlog", "hardcore", "coop", "chained", "webapi"]  # no curses, no network


def build(out: Path) -> int:
    files = {f"{m}.py": (ROOT / "deepdelve" / f"{m}.py").read_text(encoding="utf-8") for m in MODULES}
    out.write_text(json.dumps(files), encoding="utf-8")
    return len(files)


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "play" / "deepdelve.json"
    print(f"bundled {build(target)} modules -> {target}")
