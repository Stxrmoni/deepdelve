"""Curses front end."""

from __future__ import annotations

import curses
import random

from . import achievements, leaderboard, runlog
from .chained import CHAIN_MAX, ChainedGame
from .coop import CoopGame
from .game import KEYS_NEEDED, Game, depth_label
from .hardcore import HardcoreGame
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
    put(win, 0, 1, f"DEPTH: {depth_label(g.depth)}" + (" DAILY" if g.daily_date else ""),
        curses.A_BOLD)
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


def show_text(win, lines: list[str], room=None) -> None:
    """Show a screen until a key. With an online `room`, keep pinging the partner meanwhile."""
    win.erase()
    for i, line in enumerate(lines):
        put(win, 1 + i, 2, line, curses.A_BOLD if i == 0 else 0)
    win.refresh()
    if room is None:
        win.getch()
        return
    win.timeout(1000)
    try:
        while win.getch() == -1:
            room.ping()
    finally:
        win.timeout(-1)


ENTER_KEYS = (10, 13, curses.KEY_ENTER)
BACKSPACE_KEYS = (8, 127, curses.KEY_BACKSPACE)
NAME_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")


def text_entry(win, title: str, value: str, hint: str, allowed: set, max_len: int,
               accept=lambda v: True, refusal: str = "") -> str | None:
    """A one-line text box. Enter returns the text if `accept` likes it; Esc returns None."""
    while True:
        win.erase()
        put(win, 2, 4, title, curses.A_BOLD)
        put(win, 4, 4, "> " + value + "_")
        put(win, 6, 4, hint)
        win.refresh()
        k = win.getch()
        if k == 27:
            return None
        if k in ENTER_KEYS:
            if accept(value):
                return value
            hint = refusal
        elif k in BACKSPACE_KEYS:
            value = value[:-1]
        elif 0 <= k < 256 and chr(k) in allowed and len(value) < max_len:
            value += chr(k)


def ask_name(win, current: str, hint: str | None = None) -> str | None:
    """Prompt for a leaderboard name. Returns None if cancelled with Esc."""
    return text_entry(win, "LEADERBOARD NAME", current,
                      hint or "Letters, numbers, _ and -, up to 16. Enter to save, Esc to cancel.",
                      NAME_CHARS, 16, leaderboard.valid_name,
                      "That name can't be used. Try another, or Esc to cancel.")


def message(win, lines: list[str]) -> None:
    """Show a few lines and wait for any key."""
    win.erase()
    for i, line in enumerate(lines + ["", "Press any key."]):
        put(win, 2 + i, 4, line, curses.A_BOLD if i == 0 else 0)
    win.refresh()
    win.getch()


def show_recovery_code(win, code: str) -> None:
    """Show the recovery code once. Only Enter moves on, so it can't be skipped by accident."""
    lines = [
        "YOUR NAME IS YOURS",
        "",
        "Your recovery code:",
        "",
        "    " + code,
        "",
        "Write it down. It's the only way to use this name on another computer,",
        "and it won't be shown again.",
        "",
        "Press Enter when you've saved it.",
    ]
    while True:
        win.erase()
        for i, line in enumerate(lines):
            attr = curses.A_BOLD if i in (0, 4) else 0
            if i == 4:
                attr |= curses.color_pair(C_KEY)
            put(win, 2 + i, 4, line, attr)
        win.refresh()
        if win.getch() in ENTER_KEYS:
            return


def _save_account(name: str, key: str) -> None:
    cfg = leaderboard.load_config()
    cfg.pop("claim_attempt", None)
    leaderboard.save_config({**cfg, "name": name, "key": key})


def get_account(win, claim, recover, name: str = "") -> tuple[str, str] | None:
    """Claim a name (or recover one) and save it. Returns (name, key), or None if not set up."""
    hint = None
    while True:
        name = ask_name(win, name, hint)
        if name is None:
            return None
        # An earlier claim of this name whose reply never arrived: try again with the same
        # key and code, since the server may already have it.
        earlier = leaderboard.load_config().get("claim_attempt") or {}
        reuse = None
        if str(earlier.get("name", "")).lower() == name.lower():
            reuse = (earlier.get("key"), earlier.get("code"))
        status, key, code = claim(name, attempt=reuse) if reuse else claim(name)
        if status in ("offline", "busy"):
            if key and code:
                cfg = leaderboard.load_config()
                cfg["claim_attempt"] = {"name": name, "key": key, "code": code}
                leaderboard.save_config(cfg)
            message(win, ["COULDN'T REACH THE LEADERBOARD" if status == "offline"
                          else "THE LEADERBOARD IS BUSY",
                          "Check your internet and press s to try again." if status == "offline"
                          else "Too many tries. Wait a minute, then press s to try again."])
            return None
        if status == "ok":
            _save_account(name, key)
            show_recovery_code(win, code)
            return name, key
        if reuse:
            # Taken, probably by our own earlier claim: recover it with the code we made.
            ok, msg, new_key = recover(name, leaderboard.normalise_code(reuse[1]))
            message(win, ["RECOVERY SENT" if ok else "RECOVERY FAILED", msg])
            if not ok:
                return None
            _save_account(name, new_key)
            show_recovery_code(win, reuse[1])
            return name, new_key
        # taken
        win.erase()
        put(win, 2, 4, f"{name} IS TAKEN", curses.A_BOLD)
        put(win, 4, 4, "[r] it's mine: enter my recovery code")
        put(win, 5, 4, "[n] pick another name")
        put(win, 6, 4, "[Esc] cancel")
        win.refresh()
        while True:
            k = win.getch()
            if k in (ord("r"), ord("R"), ord("n"), ord("N"), 27):
                break
        if k == 27:
            return None
        if k in (ord("n"), ord("N")):
            hint = f"{name} is taken. Pick another name."
            continue
        entered = text_entry(win, f"RECOVER {name}", "",
                             "Type the code you saved (like ABCD-2345-EFGH). Esc to go back.",
                             set(leaderboard.CODE_ALPHABET + leaderboard.CODE_ALPHABET.lower()
                                 + "- "), 16)
        if entered is None:
            continue
        ok, msg, new_key = recover(name, leaderboard.normalise_code(entered))
        message(win, ["RECOVERY SENT" if ok else "RECOVERY FAILED", msg])
        if ok:
            _save_account(name, new_key)
            return name, new_key


def death_screen(win, g: Game, submit=leaderboard.submit, claim=leaderboard.claim_name,
                 recover=leaderboard.recover_name, again: bool = True,
                 partner: str | None = None) -> bool:
    """Returns True to play again (never, when `again` is False: online runs end here).
    `partner` names the other player when the caller knows (online); else it is guessed."""
    coop = g.mode in ("coop", "chained")
    lines = [
        "BOTH FALLEN" if coop else "YOU DIED",
        "",
        (f"{g.players[0].name} and {g.players[1].name} fell at {depth_label(g.depth)}, "
         f"to {'the chain' if g.killed_by == 'chain' else 'a ' + g.killed_by}.") if coop
        else f"Killed by a {g.killed_by} at {depth_label(g.depth)}.",
        f"Kills: {g.kills}    {'Rounds' if coop else 'Turns'}: {g.turns}    Seed: {g.seed}"
        + ("    DAILY " + g.daily_date if g.daily_date else ""),
        "",
        ("[r] descend again    " if again else "") + "[q] quit    [a] achievements",
    ]
    won = [a.name for a in achievements.earned(achievements.stats_of(g))]
    if won:
        lines.insert(4, "Achievements this run: " + ", ".join(won))
    submit_line = "[s] submit to leaderboard    [n] change name"
    submitted = False
    while True:
        win.erase()
        for i, line in enumerate(lines + [submit_line]):
            put(win, 2 + i, 4, line, curses.color_pair(C_DANGER) | curses.A_BOLD if i == 0 else 0)
        win.refresh()
        k = win.getch()
        if k in (ord("r"), ord("R")) and again:
            return True
        if k in (ord("q"), ord("Q"), 27):
            return False
        if k in (ord("a"), ord("A")):
            achievements_screen(win)
            continue
        if k in (ord("n"), ord("N")):
            # Also the way back if runs stop showing up (say, a mistyped recovery code).
            get_account(win, claim, recover, leaderboard.load_config().get("name", ""))
            continue
        if k in (ord("s"), ord("S")) and not submitted:
            cfg = leaderboard.load_config()
            name, key = cfg.get("name", ""), cfg.get("key", "")
            if not (leaderboard.valid_name(name) and key):
                account = get_account(win, claim, recover, name)
                if account is None:
                    continue
                name, key = account
            submit_line = "Submitting..."
            win.erase()
            put(win, 2, 4, submit_line)
            win.refresh()
            extra = {} if partner is None else {"partner": partner}
            submitted, submit_line = submit(g, name, g.daily_date, key=key, **extra)
            if not submitted:
                submit_line += "  [s] try again"


def achievements_screen(win, fetch=leaderboard.fetch_earned, equip=leaderboard.equip) -> None:
    """List the achievements; Enter wears (or removes) the selected one on the website."""
    cfg = leaderboard.load_config()
    name, key = cfg.get("name", ""), cfg.get("key", "")
    if not (leaderboard.valid_name(name) and key):
        message(win, ["ACHIEVEMENTS",
                      "Submit a run first to claim a name. Your achievements will show up here."])
        return
    got = fetch(name)
    if got is None:
        message(win, ["ACHIEVEMENTS", "Couldn't reach the website. Check your internet."])
        return
    earned, worn = set(got[0]), got[1]
    cur, status = 0, "Enter: wear or remove the selected one    q: back"
    while True:
        win.erase()
        put(win, 1, 2, f"ACHIEVEMENTS for {name}  ({len(earned)}/{len(achievements.CATALOGUE)})",
            curses.A_BOLD)
        for i, a in enumerate(achievements.CATALOGUE):
            mark = "[x]" if a.id in earned else "[ ]"
            tag = "  (worn)" if a.id == worn else ""
            put(win, 3 + i, 2, f"{'>' if i == cur else ' '} {mark} {a.name}: {a.description}{tag}",
                curses.A_BOLD if i == cur else 0)
        put(win, 4 + len(achievements.CATALOGUE), 2, status)
        win.refresh()
        k = win.getch()
        if k in (ord("q"), ord("Q"), 27):
            return
        if k in (ord("j"), curses.KEY_DOWN):
            cur = min(cur + 1, len(achievements.CATALOGUE) - 1)
        elif k in (ord("k"), curses.KEY_UP):
            cur = max(cur - 1, 0)
        elif k in (10, 13, curses.KEY_ENTER):
            a = achievements.CATALOGUE[cur]
            if a.id not in earned:
                status = f"{a.name} is not earned yet."
                continue
            flair = "" if a.id == worn else a.id
            ok, status = equip(name, key, flair)
            if ok:
                worn = flair


def next_game(g: Game) -> Game:
    """The run after `g`: daily mode replays the same dungeon, otherwise a new one."""
    if g.daily_date:
        return type(g)(g.seed, daily_date=g.daily_date)
    return type(g)(random.randrange(2**32))


# ------------------------------------------------------------------- co-op

# One device, two players. Player 1 has the left side of the keyboard, player 2 the
# arrows and numpad. Each key maps to one recorded action character (see runlog).
COOP_P1 = {ord("w"): "k", ord("s"): "j", ord("a"): "h", ord("d"): "l",
           ord("q"): "y", ord("e"): "u", ord("z"): "b", ord("c"): "n",
           ord("f"): ".", ord("r"): "p"}
COOP_P2 = {curses.KEY_UP: "k", curses.KEY_DOWN: "j", curses.KEY_LEFT: "h", curses.KEY_RIGHT: "l",
           ord("8"): "k", ord("2"): "j", ord("4"): "h", ord("6"): "l",
           ord("7"): "y", ord("9"): "u", ord("1"): "b", ord("3"): "n",
           ord("0"): ".", ord("."): ".", 10: ".", 13: ".", curses.KEY_ENTER: ".", ord("p"): "p"}

COOP_HELP = [
    "CO-OP: HOW TO PLAY",
    "",
    "Each round, both players pick one action. Then the monsters move.",
    "Find the 5 keys together (either of you can grab them). To go down, both",
    "of you must stand next to the stairs. If one of you falls, the other can",
    "carry on: take the stairs and the fallen player gets back up. If you both",
    "fall, the run is over.",
    "",
    "  PLAYER 1 (@)  w a s d  move      q e z c  diagonals",
    "                f  wait            r  drink a potion",
    "  PLAYER 2 (&)  arrows   move      7 9 1 3  diagonals (numpad)",
    "                0 / Enter  wait    p  drink a potion",
    "",
    "  ?  this help      Esc  quit",
    "  k key   ! potion   | whetstone   * charm   > stairs",
    "",
    "Press any key to continue.",
]

CHAINED_HELP = [
    "CHAINED CO-OP: HOW TO PLAY",
    "",
    "Same as co-op, but you are tied together and share one life.",
    "  Both of you share one health bar and one stock of potions.",
    "  The chain follows the floor. 3 steps apart is fine. At 4 it strains",
    "  (-1 HP a round), at 5 it is stretched (-2 HP a round), and you can't",
    "  go further. You can always walk back together.",
    "  No reviving: when the shared health is gone, the run is over.",
    "  Use the stairs only when you are both next to them.",
    "",
] + COOP_HELP[8:]

COOP_ITEM_GLYPHS = {**ITEM_GLYPHS,
                    "whetstone": ("|", ITEM_GLYPHS["whetstone"][1]),
                    "charm": ("*", ITEM_GLYPHS["charm"][1])}


def coop_action(k: int) -> tuple[int, str] | None:
    """(player index, action character) for a key, or None."""
    if k in COOP_P1:
        return 0, COOP_P1[k]
    if k in COOP_P2:
        return 1, COOP_P2[k]
    return None


def draw_coop(win, g: CoopGame, chosen: dict) -> None:
    win.erase()
    h, w = win.getmaxyx()
    if h < MIN_H or w < MIN_W:
        put(win, 0, 0, f"Terminal too small: need {MIN_W}x{MIN_H}, have {w}x{h}.")
        win.refresh()
        return
    put(win, 0, 1, f"DEPTH: {depth_label(g.depth)}" + (" DAILY" if g.daily_date else "")
        + ("   CHAINED CO-OP" if g.mode == "chained" else "   CO-OP"), curses.A_BOLD)
    put(win, 0, 48, f"KEYS: {g.keys}/{KEYS_NEEDED}", curses.color_pair(C_KEY) | curses.A_BOLD)
    colours = (C_PLAYER, C_KEY)
    if g.mode == "chained":
        d = g.chain_distance()
        pool = f"SHARED HP {g.hp}/{g.max_hp}  POTIONS {g.potions}  CHAIN {d}/{CHAIN_MAX}"
        put(win, 1, 1, pool + ("  TAUT!" if d >= CHAIN_MAX - 1 else ""),
            curses.color_pair(C_DANGER if d >= CHAIN_MAX - 1 or g.hp / g.max_hp <= 0.3
                              else C_PLAYER) | curses.A_BOLD)
        put(win, 2, 1, "   ".join(
            f"{p.glyph} {p.name} ATK {p.attack}-{p.attack + 2}" + (" [ready]" if i in chosen else "")
            for i, p in enumerate(g.players)), curses.A_BOLD)
    for i, p in enumerate(g.players if g.mode != "chained" else []):
        status = "FALLEN" if p.dead else f"HP {p.hp}/{p.max_hp}  ATK {p.attack}-{p.attack + 2}" \
            f"  POTIONS {p.potions}"
        ready = "  [ready]" if i in chosen else ""
        low = not p.dead and p.hp / p.max_hp <= 0.3
        put(win, 1 + i, 1, f"{p.glyph} {p.name}: {status}{ready}",
            curses.color_pair(C_DANGER if p.dead or low else colours[i]) | curses.A_BOLD)

    view_h, view_w = h - 7, w
    lv = g.level
    shown = g.living or g.players
    cx = sum(p.x for p in shown) // len(shown)
    cy = sum(p.y for p in shown) // len(shown)
    ox = max(0, min(cx - view_w // 2, lv.width - view_w))
    oy = max(0, min(cy - view_h // 2, lv.height - view_h))
    unlocked = g.keys >= KEYS_NEEDED
    top = 3
    for sy in range(min(view_h, lv.height)):
        for sx in range(min(view_w, lv.width)):
            pos = (ox + sx, oy + sy)
            if pos not in g.explored:
                continue
            t = lv.tile(*pos)
            lit = pos in g.visible
            dim = 0 if lit else curses.A_DIM
            if t == WALL:
                put(win, top + sy, sx, "#", dim)
            elif t == STAIRS:
                col = C_STAIRS_OK if unlocked else C_DANGER
                put(win, top + sy, sx, ">", curses.color_pair(col) | curses.A_BOLD)
            else:
                put(win, top + sy, sx, ".", dim)
            if lit and pos in g.items:
                glyph, attr = COOP_ITEM_GLYPHS[g.items[pos]]
                put(win, top + sy, sx, glyph, attr())
    if g.mode == "chained":
        for x, y in g.chain_path():
            if ((x, y) in g.explored and (x, y) not in g.items and lv.tile(x, y) != STAIRS
                    and 0 <= x - ox < view_w and 0 <= y - oy < view_h):
                put(win, top + y - oy, x - ox, ":", curses.A_BOLD)
    # Fallen first, then monsters, then the living: nothing alive is ever hidden by a body.
    for i, p in enumerate(g.players):
        if p.dead:
            put(win, top + p.y - oy, p.x - ox, "x", curses.color_pair(colours[i]) | curses.A_BOLD)
    for m in g.monsters:
        if (m.x, m.y) in g.visible:
            put(win, top + m.y - oy, m.x - ox, m.kind.glyph,
                curses.color_pair(C_MONSTER) | curses.A_BOLD)
    for i, p in enumerate(g.players):
        if not p.dead:
            put(win, top + p.y - oy, p.x - ox, p.glyph, curses.color_pair(colours[i]) | curses.A_BOLD)
    for i, msg in enumerate(g.messages[-3:]):
        put(win, h - 3 + i, 1, msg)
    win.refresh()


def choose_round(win, g: CoopGame) -> dict | None:
    """Collect one action from each living player, in either order. None means quit."""
    need = [i for i, p in enumerate(g.players) if not p.dead]
    chosen: dict[int, str] = {}
    while len(chosen) < len(need):
        draw_coop(win, g, chosen)
        k = win.getch()
        if k == 27:
            return None
        if k == ord("?"):
            show_text(win, CHAINED_HELP if g.mode == "chained" else COOP_HELP)
            continue
        hit = coop_action(k)
        if hit is None:
            continue
        i, c = hit
        if i not in need or i in chosen:
            continue
        why = g.refusal_after(i, c, chosen)
        if why:
            g.log(why)  # it would do nothing, so it doesn't use up the action
            continue
        chosen[i] = c
        if i == 0 and 1 in chosen:
            # Player 1 moves first, so player 2's earlier pick may no longer work.
            why = g.refusal_after(1, chosen[1], chosen)
            if why:
                del chosen[1]
                g.log(why + f" {g.players[1].name}, pick again.")
    return chosen


def play_coop(win, g: CoopGame) -> bool:
    """Play one co-op run. Returns True if the players want another."""
    show_text(win, CHAINED_HELP if g.mode == "chained" else COOP_HELP)
    while True:
        chosen = choose_round(win, g)
        if chosen is None:
            return False
        g.play_round(lambda i: chosen[i])
        if g.dead:
            draw_coop(win, g, {})
            return death_screen(win, g)


def next_coop(g: CoopGame) -> CoopGame:
    names = tuple(p.name for p in g.players)
    if g.daily_date:
        return type(g)(g.seed, daily_date=g.daily_date, names=names)
    return type(g)(random.randrange(2**32), names=names)


def ask_coop_names(win) -> tuple[str, str] | None:
    """Names to show for the two players. Player 1 defaults to your leaderboard name."""
    saved = leaderboard.load_config().get("name", "")
    first = text_entry(win, "PLAYER 1 (@): NAME", saved if leaderboard.valid_name(saved) else "Player1",
                       "Letters, numbers, _ and -, up to 16. Enter to accept, Esc to cancel.",
                       NAME_CHARS, 16, leaderboard.valid_name,
                       "That name can't be used. Try another, or Esc to cancel.")
    if first is None:
        return None
    second = text_entry(win, "PLAYER 2 (&): NAME", "Player2",
                        "Your partner's name. Enter to accept, Esc to cancel.",
                        NAME_CHARS, 16,
                        lambda v: leaderboard.valid_name(v) and v.lower() != first.lower(),
                        "That name can't be used, or it's the same as player 1. Try another.")
    if second is None:
        return None
    return first, second


# ---------------------------------------------------------------- online co-op

# One keyboard layout for whoever you are: your own character is the only one you move.
ONLINE_KEYS = {
    curses.KEY_UP: "k", ord("k"): "k", ord("w"): "k",
    curses.KEY_DOWN: "j", ord("j"): "j", ord("s"): "j",
    curses.KEY_LEFT: "h", ord("h"): "h", ord("a"): "h",
    curses.KEY_RIGHT: "l", ord("l"): "l", ord("d"): "l",
    ord("y"): "y", ord("u"): "u", ord("b"): "b", ord("n"): "n",
    ord("."): ".", ord(" "): ".", ord("p"): "p",
}
ONLINE_HINT = "arrows/hjkl move  yubn diagonals  . wait  p potion  ? help  Esc leave"


def _online():
    from . import online  # lazy: the menu and its tests work without the network module
    return online


class _Leave(Exception):
    """You pressed Esc: leave the room quietly."""


def draw_online(win, g: CoopGame, chosen: dict, status: str = "") -> None:
    draw_coop(win, g, chosen)
    h, w = win.getmaxyx()
    if h >= MIN_H and w >= MIN_W:
        put(win, h - 4, 1, status or ONLINE_HINT, curses.A_BOLD if status else curses.A_DIM)
        win.refresh()


def _poll_esc(win) -> bool:
    """True if Esc is waiting, without blocking."""
    win.nodelay(True)
    try:
        return win.getch() == 27
    finally:
        win.nodelay(False)


def online_pick(win, g: CoopGame, room, chosen: dict) -> str:
    """Choose my own action. A refused action is explained and re-asked, never returned."""
    me = room.slot
    try:
        while True:
            draw_online(win, g, chosen)
            room.ping()  # every pass (the room throttles it), so refused keys can't starve it
            win.timeout(1000)  # so the partner keeps seeing us while we think
            k = win.getch()
            if k == -1:
                room.check()  # a partner who left (or went silent) ends the run, even mid-think
                continue
            if k == 27:
                raise _Leave
            if k == ord("?"):
                win.timeout(-1)
                show_text(win, CHAINED_HELP if g.mode == "chained" else COOP_HELP, room)
                continue
            c = ONLINE_KEYS.get(k)
            if c is None:
                continue
            why = g.refusal_after(me, c, chosen)
            if why:
                g.log(why)
                continue
            return c
    finally:
        win.timeout(-1)


def play_online(win, room, online=None) -> None:
    """Play one online run to its end. Always returns to the menu afterwards."""
    online = online or _online()
    g = (ChainedGame if room.mode == "chained" else CoopGame)(
        room.seed, daily_date=room.daily_date, names=tuple(room.names))
    cancelled = []

    def wait(rnd, chosen):
        partner = g.players[1 - room.slot].name

        def tick():
            draw_online(win, g, chosen, f"waiting for {partner}...  (Esc leaves)")
            if _poll_esc(win):
                cancelled.append(1)
                return False
            return True
        return room.wait_pick(rnd, tick)

    try:
        show_text(win, CHAINED_HELP if g.mode == "chained" else COOP_HELP, room)
        rnd = 0
        while True:
            room.check()  # even when the partner is dead and we never read their picks
            need = [i for i, p in enumerate(g.players) if not p.dead]
            chosen: dict[int, str] = {}
            for i in (0, 1):
                if i not in need:
                    continue
                if i == room.slot:
                    chosen[i] = online_pick(win, g, room, chosen)
                    room.send_pick(rnd, chosen[i])
                else:
                    chosen[i] = wait(rnd, chosen)
            g.play_round(lambda i: chosen[i])
            rnd += 1
            if g.dead:
                draw_coop(win, g, {})
                death_screen(win, g, again=False, partner=room.names[1 - room.slot])
                return
    except _Leave:
        return
    except online.PartnerLeft as e:
        if not cancelled:
            message(win, ["RUN ENDED", str(e)])
    finally:
        room.leave()


def _online_name(win) -> str | None:
    saved = leaderboard.load_config().get("name", "")
    if leaderboard.valid_name(saved):
        return saved
    return ask_name(win, "", "Your name in the room. Enter to accept, Esc to cancel.")


def _pick_key(win, title: str, options: list[tuple[str, str]]) -> str | None:
    """Show [key] label lines; return the key pressed, or None on Esc."""
    while True:
        win.erase()
        put(win, 2, 4, title, curses.A_BOLD)
        for i, (key, label) in enumerate(options):
            put(win, 4 + i, 4, f"[{key}] {label}")
        put(win, 5 + len(options), 4, "[Esc] back")
        win.refresh()
        k = win.getch()
        if k == 27:
            return None
        for key, _ in options:
            if 0 <= k < 256 and chr(k).lower() == key:
                return key


def _host(win, name: str, online) -> None:
    mode = _pick_key(win, "ONLINE CO-OP: HOST", [("c", "Co-op (separate lives)"),
                                                   ("n", "Chained co-op (tied together, one life)")])
    if mode is None:
        return
    try:
        win.erase()
        put(win, 2, 4, "Opening a room...")
        win.refresh()
        room = online.create_room(name, "coop" if mode == "c" else "chained")
    except online.RoomError as e:
        message(win, ["CAN'T OPEN A ROOM", str(e)])
        return

    def tick():
        win.erase()
        put(win, 2, 4, "ONLINE CO-OP: HOST", curses.A_BOLD)
        put(win, 4, 4, f"Room code: {room.code} - tell your partner.")
        put(win, 6, 4, "Waiting for a player...    (Esc cancels)")
        win.refresh()
        return not _poll_esc(win)
    try:
        try:
            room.wait_for_guest(tick)
        except online.PartnerLeft:
            return  # Esc, or the room went away before anyone joined
        except online.RoomError as e:
            message(win, ["CAN'T START", str(e)])
            return
        play_online(win, room, online)
    finally:
        room.leave()


def _join(win, name: str, online) -> None:
    code = ""
    hint = "The 5-letter code your partner sees. Enter to join, Esc to go back."
    while True:
        code = text_entry(win, "ONLINE CO-OP: JOIN", code, hint,
                          set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"), 5,
                          lambda v: len(v.strip()) == 5, "A room code has 5 letters or numbers.")
        if code is None:
            return
        code = code.strip().upper()
        win.erase()
        put(win, 2, 4, "Joining...")
        win.refresh()
        try:
            room = online.join_room(code, name)
        except online.RoomError as e:
            message(win, ["CAN'T JOIN", str(e)])
            continue
        play_online(win, room, online)
        return


def online_menu(win, online=None) -> None:
    """Host or join an online room, then play. Returns to the start menu when done."""
    online = online or _online()
    name = _online_name(win)
    if name is None:
        return
    choice = _pick_key(win, "ONLINE CO-OP", [("h", "Host a room (you get a code)"),
                                              ("j", "Join with a code")])
    if choice == "h":
        _host(win, name, online)
    elif choice == "j":
        _join(win, name, online)


MENU = [
    ("1", "Solo"),
    ("2", "Daily dungeon (the same for everyone today)"),
    ("3", "Co-op: one device (two players, one keyboard)"),
    ("4", "Chained co-op: one device (tied together, one life)"),
    ("5", "Hardcore (start at 500m, drop 3 levels a staircase, one life)"),
    ("6", "Online co-op: two computers, with a room code"),
]


def menu(win) -> str | None:
    """The start menu: 'solo', 'daily', 'coop', or None to quit."""
    while True:
        win.erase()
        put(win, 2, 4, "DEEP DELVE", curses.A_BOLD)
        for i, (key, label) in enumerate(MENU):
            put(win, 5 + i, 4, f"[{key}] {label}")
        put(win, 6 + len(MENU), 4, "[a] achievements    [q] quit")
        win.refresh()
        k = win.getch()
        if k == ord("1"):
            return "solo"
        if k == ord("2"):
            return "daily"
        if k == ord("3"):
            return "coop"
        if k == ord("4"):
            return "chained"
        if k in (ord("a"), ord("A")):
            achievements_screen(win)
            continue
        if k == ord("5"):
            return "hardcore"
        if k == ord("6"):
            return "online"
        if k in (ord("q"), ord("Q"), 27):
            return None


def run(win, seed: int | None, daily: bool = False, coop: bool = False,
        chained: bool = False, hardcore: bool = False) -> None:
    try:
        curses.curs_set(0)
    except curses.error:
        pass  # not every console can hide the cursor
    init_colors()
    win.keypad(True)
    if seed is None and not daily and not coop and not chained and not hardcore:
        choice = menu(win)  # `--seed`, `--daily`, `--coop` and `--chained` skip the menu
        if choice is None:
            return
        daily, coop, chained = choice == "daily", choice == "coop", choice == "chained"
        hardcore = choice == "hardcore"
        if choice == "online":
            online_menu(win)
            return
    if daily:
        today = runlog.today_utc()
        seed, day = runlog.daily_seed(today), today.isoformat()
    else:
        day = None
    if coop or chained:
        names = ask_coop_names(win)
        if names is None:
            return
        g = (ChainedGame if chained else CoopGame)(seed, daily_date=day, names=names)
        while play_coop(win, g):
            g = next_coop(g)
        return
    g = (HardcoreGame if hardcore else Game)(seed, daily_date=day)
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
                g = next_game(g)
            else:
                return
