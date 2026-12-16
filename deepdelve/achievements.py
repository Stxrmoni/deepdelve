"""Achievements: earned from a finished run's stats, equipped as flair on the website.

To add one, append an Achievement to CATALOGUE. The verifier keeps every verified run's
stats, so a new achievement is also awarded retroactively to runs that already qualify.
Stats are plain numbers (see stats_of); None means "this mode doesn't track that".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Achievement:
    id: str
    name: str
    flair: str  # the symbol shown beside your name on the website
    description: str
    test: Callable[[dict], bool]


def _tracked(s: dict, key: str) -> bool:
    return s.get(key) is not None


def _levels(s: dict) -> int:
    """Levels descended this run (hardcore starts at level 5, so depth alone would be free)."""
    levels = s.get("levels")
    return s["depth"] if levels is None else levels


CATALOGUE: list[Achievement] = [
    # milestones
    Achievement("deep_diver", "Deep Diver", "\u2693", "Descend 5 levels (500m).", lambda s: _levels(s) >= 5),
    Achievement("abyss_walker", "Abyss Walker", "\U0001F30A", "Reach 1000m.", lambda s: s["depth"] >= 10),
    Achievement("bottomless", "Bottomless", "\U0001F573", "Reach 1500m.", lambda s: s["depth"] >= 15),
    Achievement("slayer", "Slayer", "\u2694", "Kill 50 monsters in one run.", lambda s: s["kills"] >= 50),
    Achievement("exterminator", "Exterminator", "\U0001F480", "Kill 150 monsters in one run.",
                lambda s: s["kills"] >= 150),
    Achievement("marathon", "Marathon", "\u23F3", "Survive 1000 turns in one run.", lambda s: s["turns"] >= 1000),
    # challenges
    Achievement("teetotaler", "Teetotaler", "\U0001F6AB", "Descend 5 levels without drinking a potion.",
                lambda s: _levels(s) >= 5 and _tracked(s, "potions") and s["potions"] == 0),
    Achievement("untouchable", "Untouchable", "\U0001F6E1", "Clear 3 levels in a row without taking damage.",
                lambda s: (s.get("clean_levels") or 0) >= 3),
    Achievement("close_call", "Close Call", "\U0001FA78", "Descend 5 levels after dropping to 3 HP or less.",
                lambda s: _levels(s) >= 5 and _tracked(s, "lowest_hp") and s["lowest_hp"] <= 3),
    Achievement("daily_delver", "Daily Delver", "\U0001F4C5", "Finish a daily dungeon run.", lambda s: bool(s["daily"])),
    Achievement("hardcore_initiate", "Hardcore Initiate", "\U0001F525", "Reach 800m in hardcore mode.",
                lambda s: s["mode"] == "hardcore" and s["depth"] >= 8),
    Achievement("hardcore_veteran", "Hardcore Veteran", "\U0001F608", "Reach 1400m in hardcore mode.",
                lambda s: s["mode"] == "hardcore" and s["depth"] >= 14),
    Achievement("duo", "Dynamic Duo", "\U0001F91D", "Reach 500m in co-op.",
                lambda s: s["mode"] == "coop" and s["depth"] >= 5),
    Achievement("linked", "Linked", "\u26D3", "Reach 500m in chained co-op.",
                lambda s: s["mode"] == "chained" and s["depth"] >= 5),
]

_BY_ID = {a.id: a for a in CATALOGUE}


def get(achievement_id: str) -> Achievement | None:
    return _BY_ID.get(achievement_id)


def earned(stats: dict) -> list[Achievement]:
    return [a for a in CATALOGUE if a.test(stats)]


def stats_of(game) -> dict:
    """The numbers achievements are judged on. Modes that don't track one give None."""
    return {
        "mode": getattr(game, "mode", "solo"),
        "depth": game.depth,
        "levels": game.depth - getattr(game, "start_depth", 0),
        "clean_levels": getattr(game, "best_clean", None),
        "kills": game.kills,
        "turns": game.turns,
        "daily": bool(game.daily_date),
        "potions": getattr(game, "potions_drunk", None),
        "damage": getattr(game, "damage_taken", None),
        "lowest_hp": getattr(game, "lowest_hp", None),
    }
