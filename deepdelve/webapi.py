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
_mode = "solo"
_picks: dict[int, str] = {}
_GLYPHS = ("@", "&")
_VALID = set(ACTION_KEYS) | {".", "p"}
_ITEM = {"key": "k", "potion": "!", "whetstone": "/", "charm": "&"}
_COOP_ITEM = {**_ITEM, "whetstone": "|", "charm": "*"}  # '&' is player 2 (as in the terminal)


def start(seed: int | None = None, daily: bool = False, mode: str = "solo") -> None:
    global _game, _mode
    _mode = mode if mode in ("hardcore", "coop", "chained") else "solo"
    _picks.clear()
    if mode in ("coop", "chained"):
        from .chained import ChainedGame
        from .coop import CoopGame
        cls = ChainedGame if mode == "chained" else CoopGame
        if daily:
            today = today_utc()
            _game = cls(daily_seed(today), daily_date=today.isoformat())
        else:
            _game = cls(seed)
    elif mode == "hardcore":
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
    if _mode in ("coop", "chained"):
        _pick(g, c)
        return
    apply_action(g, c)


def _turn(g) -> int | None:
    """Index of the living player who must pick now, or None."""
    for i, p in enumerate(g.players):
        if not p.dead and i not in _picks:
            return i
    return None


def _pick(g, c: str) -> None:
    i = _turn(g)
    if i is None:
        return
    why = g.refusal_after(i, c, _picks)
    if why:
        g.log(why)  # a refused pick does nothing, so it isn't consumed
        return
    _picks[i] = c
    if _turn(g) is None:
        chosen = dict(_picks)
        _picks.clear()
        g.play_round(lambda j: chosen[j])


def view(cols: int, rows: int) -> str:
    """The map window around the player plus everything the HUD shows, as JSON."""
    g = current()
    lv = g.level
    multi = _mode in ("coop", "chained")
    if multi:
        shown = g.living or g.players
        cx = sum(p.x for p in shown) // len(shown)
        cy = sum(p.y for p in shown) // len(shown)
    else:
        cx, cy = g.px, g.py
    ox = max(0, min(cx - cols // 2, lv.width - cols))
    oy = max(0, min(cy - rows // 2, lv.height - rows))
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
                    ch = (_COOP_ITEM if multi else _ITEM)[g.items[pos]]
                    kind = ch
            grow.append(ch)
            crow.append(kind)
        glyphs.append(grow)
        cls.append(crow)

    def put(x: int, y: int, ch: str, kind: str) -> None:
        sx, sy = x - ox, y - oy
        if 0 <= sx < cols and 0 <= sy < rows:
            glyphs[sy][sx], cls[sy][sx] = ch, kind

    if multi:
        if _mode == "chained":
            for x, y in g.chain_path():
                if ((x, y) in g.explored and (x, y) not in g.items
                        and lv.tile(x, y) != STAIRS):
                    put(x, y, ":", ":")
        for p in g.players:
            if p.dead:
                put(p.x, p.y, "x", "x")
    for m in g.monsters:
        if (m.x, m.y) in g.visible:
            put(m.x, m.y, m.kind.glyph, "M")
    if multi:
        for p, ch in zip(g.players, _GLYPHS):
            if not p.dead:
                put(p.x, p.y, ch, ch)
        p0 = g.players[0]
        hp, max_hp, attack, potions = ((g.hp, g.max_hp, p0.attack, g.potions)
                                       if _mode == "chained" else
                                       (p0.hp, p0.max_hp, p0.attack, p0.potions))
        coop = {
            "turn": None if g.dead else _turn(g),
            "picked": [i in _picks for i in range(2)],
            "players": [{"name": p.name, "glyph": ch, "hp": p.hp, "max_hp": p.max_hp,
                         "attack": p.attack, "potions": p.potions, "dead": p.dead}
                        for p, ch in zip(g.players, _GLYPHS)],
            "shared": None, "chain": None,
        }
        if _mode == "chained":
            from .chained import CHAIN_MAX
            coop["shared"] = {"hp": g.hp, "max_hp": g.max_hp, "potions": g.potions}
            coop["chain"] = {"dist": g.chain_distance(), "max": CHAIN_MAX}
            coop["players"] = [{**q, "hp": g.hp, "max_hp": g.max_hp, "potions": g.potions}
                               for q in coop["players"]]
    else:
        put(g.px, g.py, "@", "@")
        hp, max_hp, attack, potions, coop = g.hp, g.max_hp, g.attack, g.potions, None
    return json.dumps({
        "mode": _mode, "coop": coop,
        "glyphs": ["".join(r) for r in glyphs],
        "cls": ["".join(r) for r in cls],
        "messages": g.messages[-3:],
        "hud": {
            "depth": depth_label(g.depth), "hp": hp, "max_hp": max_hp,
            "keys": g.keys, "need": KEYS_NEEDED, "attack": attack,
            "potions": potions, "kills": g.kills, "turns": g.turns,
            "dead": g.dead, "killed_by": g.killed_by, "seed": g.seed,
            "daily": g.daily_date or "", "level": g.depth, "version": __version__,
        },
    })
