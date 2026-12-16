"""Sending finished runs to the online leaderboard.

Only the name, seed, daily date, recorded commands, claimed depth and turns, and
game version are sent. The server re-plays the commands before a run counts.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__

# Set to the public server address when the leaderboard goes live.
DEFAULT_SERVER = "https://gifts.tailb5c3b9.ts.net:8443"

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
        # Holds the secret key for your name: readable only by you where the OS allows.
        # Written to a temporary file first, so a crash can't leave it half-written.
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            if hasattr(os, "fchmod"):
                os.fchmod(f.fileno(), 0o600)
            f.write(json.dumps(cfg))
        os.replace(tmp, path)
    except OSError:
        pass  # not being able to remember the name is not worth crashing over


CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L lookalikes
CODE_LENGTH = 12


def new_key() -> str:
    return secrets.token_hex(32)


def new_recovery_code() -> str:
    c = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    return f"{c[:4]}-{c[4:8]}-{c[8:]}"


def normalise_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch not in "- ")


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def recovery_hash(code: str, name: str) -> str:
    salt = b"deepdelve:" + name.lower().encode()
    return hashlib.pbkdf2_hmac("sha256", normalise_code(code).encode(), salt, 200_000).hex()


def _post(url: str, collection: str, body: dict, opener) -> None:
    """POST a new record. Raises HTTPError for refusals, anything else for no connection."""
    req = urllib.request.Request(
        url.rstrip("/") + f"/api/collections/{collection}/records",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener(req, timeout=TIMEOUT):
        pass


def claim_name(name: str, url: str | None = None, opener=urllib.request.urlopen,
               attempt: tuple[str, str] | None = None) -> tuple[str, str, str]:
    """Claim a name. Returns (status, key, recovery code).

    status is ok, taken, busy (rate limited) or offline. The key and code are returned
    whatever happens: if the reply was lost, the server may have saved the claim, so the
    caller keeps them and passes them back as `attempt` next time.
    """
    key, code = attempt or (new_key(), new_recovery_code())
    url = server_url() if url is None else url
    if not url:
        return "offline", key, code
    try:
        _post(url, "players", {"name": name, "key_hash": key_hash(key),
                               "recovery_hash": recovery_hash(code, name)}, opener)
    except urllib.error.HTTPError as e:
        return {400: "taken", 429: "busy"}.get(e.code, "offline"), key, code
    except Exception:
        return "offline", key, code
    return "ok", key, code


def recover_name(name: str, code: str, url: str | None = None,
                 opener=urllib.request.urlopen) -> tuple[bool, str, str | None]:
    """Ask to move a name to this computer. Returns (ok, message, new key)."""
    clean = normalise_code(code)
    if len(clean) != CODE_LENGTH or not set(clean) <= set(CODE_ALPHABET):
        return False, "That doesn't look like a recovery code (12 letters and numbers).", None
    url = server_url() if url is None else url
    if not url:
        return False, "Leaderboard isn't set up yet.", None
    key = new_key()
    try:
        _post(url, "recoveries", {"name": name, "code": clean, "new_key_hash": key_hash(key),
                                  "status": "pending"}, opener)
    except urllib.error.HTTPError:
        return False, "The leaderboard refused that. Try again in a minute.", None
    except Exception:
        return False, "Couldn't reach the leaderboard. Check your internet.", None
    return True, "Recovery sent. If the code is right, the name is yours within ~15 minutes.", key


SITE_URL = "https://stxrmoni.github.io/deepdelve"


def equip(name: str, key: str, flair: str, url: str | None = None,
          opener=urllib.request.urlopen) -> tuple[bool, str]:
    """Ask to wear an achievement ('' to take it off). It applies within ~15 minutes."""
    url = server_url() if url is None else url
    if not url:
        return False, "Leaderboard isn't set up yet."
    try:
        _post(url, "equips", {"name": name, "key": key, "flair": flair, "status": "pending"}, opener)
    except urllib.error.HTTPError:
        return False, "The leaderboard refused that. Try again in a minute."
    except Exception:
        return False, "Couldn't reach the leaderboard. Check your internet."
    return True, "Sent. It shows on the website within ~15 minutes."


def fetch_earned(name: str, opener=urllib.request.urlopen) -> tuple[list[str], str] | None:
    """(earned achievement ids, equipped id) from the public board, or None if offline."""
    try:
        with opener(SITE_URL + "/leaderboard.json", timeout=TIMEOUT) as r:
            data = json.loads(r.read())
    except Exception:
        return None
    p = (data.get("players") or {}).get(name.lower()) or {}
    return list(p.get("achievements", [])), p.get("flair", "")


def _partner(game, account: str) -> str:
    """The co-op player who isn't the account holder ('' for solo)."""
    if getattr(game, "mode", "solo") not in ("coop", "chained"):
        return ""
    first, second = (p.name for p in game.players)
    return first if second.lower() == account.lower() else second


def build_payload(game, name: str, daily_date: str | None, key: str = "",
                  partner: str | None = None) -> dict:
    return {
        "name": name,
        "key": key,
        "seed": game.seed,
        "daily_date": daily_date or "",
        "actions": game.actions,
        "claimed_depth": game.depth,
        "claimed_turns": game.turns,
        "version": __version__,
        "status": "pending",
        "mode": getattr(game, "mode", "solo"),
        "partner": _partner(game, name) if partner is None else partner,
    }


def submit(game, name: str, daily_date: str | None, url: str | None = None,
           opener=urllib.request.urlopen, key: str = "",
           partner: str | None = None) -> tuple[bool, str]:
    """Send a finished run. Never raises: returns (ok, message for the player)."""
    url = server_url() if url is None else url
    if not url:
        return False, "Leaderboard isn't set up yet."
    if len(game.actions) > MAX_ACTIONS:
        return False, "This run is too long to submit."
    try:
        _post(url, "runs", build_payload(game, name, daily_date, key, partner), opener)
    except urllib.error.HTTPError:
        return False, "The leaderboard refused this run."
    except Exception:  # offline, timeout, bad address: never crash the game
        return False, "Couldn't reach the leaderboard. Check your internet."
    return True, "Submitted! It'll show up once it's verified."
