"""Bridge between the game and the browser version (docs/play), run inside Pyodide.

Everything crosses the boundary as JSON strings so the page needs no Python knowledge.
"""

from __future__ import annotations

import json

from . import __version__
from .game import KEYS_NEEDED, Game, depth_label
from .mapgen import STAIRS, WALL
from .runlog import ACTION_KEYS, apply_action, daily_seed, today_utc

_game: Game | None = None
_VALID = set(ACTION_KEYS) | {".", "p"}
_ITEM = {"key": "k", "potion": "!", "whetstone": "/", "charm": "&"}


def start(seed: int | None = None, daily: bool = False, mode: str = "solo") -> None:
    global _game
    if mode == "hardcore":
        from .hardcore import HardcoreGame
        _game = HardcoreGame(seed)
    elif daily:
        today = today_utc()
        _game = Game(daily_seed(today), daily_date=today.isoformat())
    else:
        _game = Game(seed)


def current() -> Game:
    assert _game is not None, "call start() first"
    return _game


def act(c: str) -> None:
    g = current()
    if g.dead or c not in _VALID:
        return
    apply_action(g, c)


def view(cols: int, rows: int) -> str:
    """The map window around the player plus everything the HUD shows, as JSON."""
    g = current()
    lv = g.level
    ox = max(0, min(g.px - cols // 2, lv.width - cols))
    oy = max(0, min(g.py - rows // 2, lv.height - rows))
    unlocked = g.keys >= KEYS_NEEDED
    glyphs, cls = [], []
    for sy in range(rows):
        grow, crow = [], []
        for sx in range(cols):
            pos = (ox + sx, oy + sy)
            ch, kind = " ", " "
            if pos in g.explored:
                lit = pos in g.visible
                t = lv.tile(*pos)
                if t == WALL:
                    ch, kind = "#", "#" if lit else "w"
                elif t == STAIRS:
                    ch, kind = ">", ">" if unlocked else "X"
                else:
                    ch, kind = ".", "." if lit else ","
                if lit and pos in g.items:
                    ch = _ITEM[g.items[pos]]
                    kind = ch
            grow.append(ch)
            crow.append(kind)
        glyphs.append(grow)
        cls.append(crow)

    def put(x: int, y: int, ch: str, kind: str) -> None:
        sx, sy = x - ox, y - oy
        if 0 <= sx < cols and 0 <= sy < rows:
            glyphs[sy][sx], cls[sy][sx] = ch, kind

    for m in g.monsters:
        if (m.x, m.y) in g.visible:
            put(m.x, m.y, m.kind.glyph, "M")
    put(g.px, g.py, "@", "@")
    return json.dumps({
        "glyphs": ["".join(r) for r in glyphs],
        "cls": ["".join(r) for r in cls],
        "messages": g.messages[-3:],
        "hud": {
            "depth": depth_label(g.depth), "hp": g.hp, "max_hp": g.max_hp,
            "keys": g.keys, "need": KEYS_NEEDED, "attack": g.attack,
            "potions": g.potions, "kills": g.kills, "turns": g.turns,
            "dead": g.dead, "killed_by": g.killed_by, "seed": g.seed,
            "daily": g.daily_date or "", "level": g.depth, "version": __version__,
        },
    })
