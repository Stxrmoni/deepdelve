"""Re-playing recorded runs, and the daily seed.

A run is fully described by its seed and `Game.actions`, because every random
choice comes from the game's own seeded RNG. The leaderboard verifier uses
`replay` to check that a submitted depth is real.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timezone

from .game import _DIR_KEY, Game

ACTION_KEYS: dict[str, tuple[int, int]] = {key: d for d, key in _DIR_KEY.items()}


def apply_action(game: Game, c: str) -> None:
    """Perform one recorded command on `game`."""
    if c in ACTION_KEYS:
        game.move_player(*ACTION_KEYS[c])
    elif c == ".":
        game.wait()
    elif c == "p":
        game.drink_potion()
    else:
        raise ValueError(f"unknown action {c!r}")


def replay(seed: int, actions: str, daily_date: str | None = None) -> Game:
    """Re-run a recorded game from its seed and commands."""
    game = Game(seed, daily_date=daily_date)
    for c in actions:
        apply_action(game, c)
    return game


def daily_seed(day: date) -> int:
    """Everyone gets the same dungeon on the same (UTC) day."""
    digest = hashlib.sha256(f"deepdelve-daily-{day.isoformat()}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def today_utc() -> date:
    return datetime.now(timezone.utc).date()
