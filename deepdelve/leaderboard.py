"""Sending finished runs to the online leaderboard.

Only the name, seed, daily date, recorded commands, claimed depth and turns, and
game version are sent. The server re-plays the commands before a run counts.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__

# Set to the public server address when the leaderboard goes live.
DEFAULT_SERVER = ""

CONFIG_PATH = Path.home() / ".deepdelve.json"
MAX_ACTIONS = 200_000
TIMEOUT = 5

BLOCKED_WORDS = (
    "admin", "moderator", "official",
    "fuck", "shit", "cunt", "bitch", "nigg", "fag", "rape", "nazi", "hitler", "porn",
)

_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,16}")


def valid_name(name: str) -> bool:
    if not _NAME_RE.fullmatch(name):
        return False
    low = name.lower()
    return not any(word in low for word in BLOCKED_WORDS)


def server_url() -> str:
    return os.environ.get("DEEPDELVE_SERVER", DEFAULT_SERVER)


def load_config(path: Path | None = None) -> dict:
    path = path or CONFIG_PATH
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_config(cfg: dict, path: Path | None = None) -> None:
    path = path or CONFIG_PATH
    try:
        path.write_text(json.dumps(cfg))
    except OSError:
        pass  # not being able to remember the name is not worth crashing over


def build_payload(game, name: str, daily_date: str | None) -> dict:
    return {
        "name": name,
        "seed": game.seed,
        "daily_date": daily_date or "",
        "actions": game.actions,
        "claimed_depth": game.depth,
        "claimed_turns": game.turns,
        "version": __version__,
        "status": "pending",
    }


def submit(game, name: str, daily_date: str | None, url: str | None = None,
           opener=urllib.request.urlopen) -> tuple[bool, str]:
    """Send a finished run. Never raises: returns (ok, message for the player)."""
    url = server_url() if url is None else url
    if not url:
        return False, "Leaderboard isn't set up yet."
    if len(game.actions) > MAX_ACTIONS:
        return False, "This run is too long to submit."
    try:
        req = urllib.request.Request(
            url.rstrip("/") + "/api/collections/runs/records",
            data=json.dumps(build_payload(game, name, daily_date)).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener(req, timeout=TIMEOUT):
            pass
    except urllib.error.HTTPError:
        return False, "The leaderboard refused this run."
    except Exception:  # offline, timeout, bad address: never crash the game
        return False, "Couldn't reach the leaderboard. Check your internet."
    return True, "Submitted! It'll show up once it's verified."
