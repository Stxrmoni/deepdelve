"""Curses front end."""

from __future__ import annotations

import curses
import random

from .game import KEYS_NEEDED, Game, depth_label
from .mapgen import STAIRS, WALL

MIN_W, MIN_H = 60, 20

MOVE_KEYS = {
    curses.KEY_UP: (0, -1), ord("k"): (0, -1), ord("w"): (0, -1),
    curses.KEY_DOWN: (0, 1), ord("j"): (0, 1), ord("s"): (0, 1),
    curses.KEY_LEFT: (-1, 0), ord("h"): (-1, 0), ord("a"): (-1, 0),
    curses.KEY_RIGHT: (1, 0), ord("l"): (1, 0), ord("d"): (1, 0),
    ord("y"): (-1, -1), ord("u"): (1, -1), ord("b"): (-1, 1), ord("n"): (1, 1),
}

HELP = [
    "HOW TO PLAY",
    "",
    "Find all 5 keys on each level, then take the stairs (>) down.",
    "Each level is 100m deeper, and everything down there gets harder.",
    "",
    "  arrows / hjkl / wasd   move (walk into monsters to attack)",
    "  y u b n                move diagonally",
    "  . or space             wait a turn",
    "  p                      drink a healing potion",
    "  ?                      this help",
    "  q                      quit",
    "",
    "  @ you   k key   ! potion   / whetstone   & charm   > stairs",
    "",
    "Press any key to continue.",
]

# colour pair ids
C_KEY, C_POTION, C_DANGER, C_STAIRS_OK, C_MONSTER, C_PLAYER, C_ITEM = range(1, 8)


def init_colors() -> None:
    if not curses.has_colors():
        return
    curses.start_color()
    background = -1
    try:
        curses.use_default_colors()
    except curses.error:
        background = curses.COLOR_BLACK  # some consoles can't keep their own background
    pairs = {
        C_KEY: curses.COLOR_YELLOW,
        C_POTION: curses.COLOR_GREEN,
        C_DANGER: curses.COLOR_RED,
        C_STAIRS_OK: curses.COLOR_GREEN,
        C_MONSTER: curses.COLOR_RED,
        C_PLAYER: curses.COLOR_CYAN,
        C_ITEM: curses.COLOR_MAGENTA,
    }
    for pair, color in pairs.items():
        curses.init_pair(pair, color, background)


def put(win, y: int, x: int, text: str, attr: int = 0) -> None:
    h, w = win.getmaxyx()
    if 0 <= y < h and 0 <= x < w:
        try:
            win.addstr(y, x, text[: max(0, w - x)], attr)
        except curses.error:
            pass  # writing the bottom-right cell raises; harmless


ITEM_GLYPHS = {
    "key": ("k", lambda: curses.color_pair(C_KEY) | curses.A_BOLD),
    "potion": ("!", lambda: curses.color_pair(C_POTION) | curses.A_BOLD),
    "whetstone": ("/", lambda: curses.color_pair(C_ITEM) | curses.A_BOLD),
    "charm": ("&", lambda: curses.color_pair(C_ITEM) | curses.A_BOLD),
}


def draw(win, g: Game) -> None:
    win.erase()
    h, w = win.getmaxyx()
    if h < MIN_H or w < MIN_W:
        put(win, 0, 0, f"Terminal too small: need {MIN_W}x{MIN_H}, have {w}x{h}.")
        win.refresh()
        return

    # HUD
    hp_frac = g.hp / g.max_hp
    hp_attr = curses.color_pair(C_DANGER if hp_frac <= 0.3 else C_POTION)
    put(win, 0, 1, f"DEPTH: {depth_label(g.depth)}", curses.A_BOLD)
    put(win, 0, 22, f"HP: {g.hp}/{g.max_hp}", hp_attr | curses.A_BOLD)
    bar = int(round(10 * hp_frac))
    put(win, 0, 34, "[" + "#" * bar + "-" * (10 - bar) + "]", hp_attr)
    put(win, 0, 48, f"KEYS: {g.keys}/{KEYS_NEEDED}", curses.color_pair(C_KEY) | curses.A_BOLD)
    put(win, 1, 1, f"ATK: {g.attack}-{g.attack + 2}   POTIONS: {g.potions}   KILLS: {g.kills}"
                   f"   TURN: {g.turns}   ?=help")

    # map viewport (scrolls if the terminal is smaller than the map)
    view_h, view_w = h - 6, w
    lv = g.level
    ox = max(0, min(g.px - view_w // 2, lv.width - view_w))
    oy = max(0, min(g.py - view_h // 2, lv.height - view_h))
    unlocked = g.keys >= KEYS_NEEDED
    for sy in range(min(view_h, lv.height)):
        for sx in range(min(view_w, lv.width)):
            pos = (ox + sx, oy + sy)
            if pos not in g.explored:
                continue
            t = lv.tile(*pos)
            lit = pos in g.visible
            dim = 0 if lit else curses.A_DIM
            if t == WALL:
                put(win, 2 + sy, sx, "#", dim)
            elif t == STAIRS:
                col = C_STAIRS_OK if unlocked else C_DANGER
                put(win, 2 + sy, sx, ">", curses.color_pair(col) | curses.A_BOLD)
            else:
                put(win, 2 + sy, sx, ".", dim)
            if lit and pos in g.items:
                glyph, attr = ITEM_GLYPHS[g.items[pos]]
                put(win, 2 + sy, sx, glyph, attr())
    for m in g.monsters:
        if (m.x, m.y) in g.visible:
            put(win, 2 + m.y - oy, m.x - ox, m.kind.glyph,
                curses.color_pair(C_MONSTER) | curses.A_BOLD)
    put(win, 2 + g.py - oy, g.px - ox, "@", curses.color_pair(C_PLAYER) | curses.A_BOLD)

    # message log
    for i, msg in enumerate(g.messages[-3:]):
        put(win, h - 3 + i, 1, msg)
    win.refresh()


def show_text(win, lines: list[str]) -> None:
    win.erase()
    for i, line in enumerate(lines):
        put(win, 1 + i, 2, line, curses.A_BOLD if i == 0 else 0)
    win.refresh()
    win.getch()


def death_screen(win, g: Game) -> bool:
    """Returns True to play again."""
    lines = [
        "YOU DIED",
        "",
        f"Killed by a {g.killed_by} at {depth_label(g.depth)}.",
        f"Kills: {g.kills}    Turns: {g.turns}    Seed: {g.seed}",
        "",
        "[r] descend again    [q] quit",
    ]
    while True:
        win.erase()
        for i, line in enumerate(lines):
            put(win, 2 + i, 4, line, curses.color_pair(C_DANGER) | curses.A_BOLD if i == 0 else 0)
        win.refresh()
        k = win.getch()
        if k in (ord("r"), ord("R")):
            return True
        if k in (ord("q"), ord("Q"), 27):
            return False


def run(win, seed: int | None) -> None:
    try:
        curses.curs_set(0)
    except curses.error:
        pass  # not every console can hide the cursor
    init_colors()
    win.keypad(True)
    g = Game(seed)
    show_text(win, HELP)
    while True:
        draw(win, g)
        k = win.getch()
        if k in MOVE_KEYS:
            g.move_player(*MOVE_KEYS[k])
        elif k in (ord("."), ord(" ")):
            g.wait()
        elif k == ord("p"):
            g.drink_potion()
        elif k == ord("?"):
            show_text(win, HELP)
        elif k in (ord("q"), ord("Q")):
            return
        if g.dead:
            draw(win, g)
            if death_screen(win, g):
                g = Game(random.randrange(2**32))
            else:
                return
