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


def replay_coop(seed: int, actions: str, daily_date: str | None = None):
    """Re-run a recorded co-op game. Raises ValueError for bad or half-finished rounds."""
    from .coop import CoopGame

    return _replay_pairs(CoopGame(seed, daily_date=daily_date), actions)


def replay_hardcore(seed: int, actions: str, daily_date: str | None = None) -> Game:
    """Re-run a recorded hardcore game."""
    from .hardcore import HardcoreGame

    game = HardcoreGame(seed, daily_date=daily_date)
    for c in actions:
        apply_action(game, c)
    return game


def replay_chained(seed: int, actions: str, daily_date: str | None = None):
    """Re-run a recorded chained co-op game."""
    from .chained import ChainedGame

    return _replay_pairs(ChainedGame(seed, daily_date=daily_date), actions)


def _replay_pairs(game, actions: str):
    it = iter(actions)
    pos = 0

    def next_action(i: int) -> str:
        nonlocal pos
        try:
            c = next(it)
        except StopIteration:
            raise ValueError("run ends in the middle of a round") from None
        pos += 1
        return c

    while pos < len(actions) and not game.dead:
        game.play_round(next_action)
    if pos < len(actions):
        raise ValueError("actions after the end of the run")
    return game
