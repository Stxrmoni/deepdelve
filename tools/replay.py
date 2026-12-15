"""Record a bot playing Deep Delve and build the web replay and README GIF.

    python3 tools/replay.py --seed 5

Writes docs/index.html (the GitHub Pages replay) and docs/demo.gif.
The GIF needs Pillow (pip install pillow); the page needs nothing extra.
Every frame is drawn by the game's own ui.draw, so the replay is the real game.
"""

from __future__ import annotations

import argparse
import base64
import curses
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Let ui.draw run without a real terminal: encode colour pairs into attrs.
curses.color_pair = lambda n: n << 8
curses.A_BOLD, curses.A_DIM = 1, 2

from deepdelve import ui  # noqa: E402
from deepdelve.game import KEYS_NEEDED, Game  # noqa: E402
from deepdelve.mapgen import DIRS8, distance_map  # noqa: E402

CODE = {ui.C_KEY: "k", ui.C_POTION: "g", ui.C_DANGER: "r", ui.C_STAIRS_OK: "g",
        ui.C_MONSTER: "r", ui.C_PLAYER: "c", ui.C_ITEM: "m"}
H, W = 24, 80


class Recorder:
    """A fake curses window that saves a frame every time it is refreshed."""

    def __init__(self):
        self.frames: list[list[str]] = []
        self.erase()

    def getmaxyx(self):
        return (H, W)

    def erase(self):
        self.ch = [[" "] * W for _ in range(H)]
        self.co = [["0"] * W for _ in range(H)]

    def addstr(self, y, x, s, attr=0):
        code = CODE.get(attr >> 8, "D" if attr & 2 else "B" if attr & 1 else "0")
        for i, c in enumerate(s):
            if x + i < W:
                self.ch[y][x + i] = c
                self.co[y][x + i] = code

    def refresh(self):
        # first H strings are characters, next H are colour codes
        self.frames.append(["".join(r) for r in self.ch] + ["".join(r) for r in self.co])

    def getch(self):
        return ord("q")


def play(seed: int, win: Recorder | None = None, max_turns: int = 4000) -> Game:
    """A simple bot: grab nearby potions, then keys, then the stairs; fight what's adjacent."""
    g = Game(seed)
    draw = (lambda: ui.draw(win, g)) if win else (lambda: None)
    draw()
    while not g.dead and g.turns < max_turns:
        acted = False
        if g.hp < g.max_hp * 0.45 and g.potions:
            acted = g.drink_potion()
        if not acted:
            adj = [m for m in g.monsters if max(abs(m.x - g.px), abs(m.y - g.py)) <= 1]
            if adj:
                g.move_player(adj[0].x - g.px, adj[0].y - g.py)
                acted = True
        if not acted:
            here = (g.px, g.py)
            if g.keys < KEYS_NEEDED:
                d0 = distance_map(g.level, here)
                pots = [p for p, k in g.items.items() if k != "key" and d0.get(p, 99) < 6]
                keys = [p for p, k in g.items.items() if k == "key"]
                target = min(pots or keys, key=lambda p: d0.get(p, 999))
            else:
                target = g.level.stairs
            dist = distance_map(g.level, target)
            for dx, dy in sorted(DIRS8, key=lambda d: dist.get((g.px + d[0], g.py + d[1]), 999)):
                if dist.get((g.px + dx, g.py + dy), 999) < dist[here] and g.move_player(dx, dy):
                    acted = True
                    break
        if not acted:
            g.wait()
        draw()
    return g


def build_page(data: dict, out: Path) -> None:
    raw = json.dumps(data, separators=(",", ":")).encode()
    blob = base64.b64encode(gzip.compress(raw, 9)).decode()
    template = (ROOT / "tools" / "replay_template.html").read_text()
    out.write_text(template.replace("__DATA__", blob))
    print(f"wrote {out} ({out.stat().st_size // 1024} KB, {len(data['frames'])} frames)")


COLORS = {"0": (201, 196, 184), "D": (77, 72, 86), "B": (255, 255, 255), "k": (255, 211, 77),
          "g": (111, 220, 122), "r": (255, 92, 92), "c": (95, 212, 255), "m": (217, 150, 255)}
BG = (7, 6, 10)


def build_gif(frames: list[list[str]], out: Path) -> None:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("Pillow not installed; skipping the GIF (pip install pillow)")
        return
    fonts = "/usr/share/fonts/truetype/dejavu/"
    reg = ImageFont.truetype(fonts + "DejaVuSansMono.ttf", 14)
    bold = ImageFont.truetype(fonts + "DejaVuSansMono-Bold.ttf", 14)
    cw = round(reg.getlength("M"))
    lh, pad = 17, 12

    # The clip: the end of the Entrance through the whole of 100m, where the fighting starts.
    depth_of = [f[0][8:20].strip() for f in frames]
    first_100 = depth_of.index("100m")
    end = depth_of.index("200m") if "200m" in depth_of else len(frames)
    clip = frames[max(0, first_100 - 40):end + 12:2][:240]

    palette_img = None
    images = []
    for f in clip:
        im = Image.new("RGB", (W * cw + 2 * pad, H * lh + 2 * pad), BG)
        d = ImageDraw.Draw(im)
        for y in range(H):
            text, col = f[y], f[y + H]
            for x, ch in enumerate(text):
                if ch != " ":
                    c = col[x]
                    d.text((pad + x * cw, pad + y * lh), ch, fill=COLORS[c],
                           font=reg if c in "0D" else bold)
        p = im.quantize(colors=16, palette=palette_img) if palette_img else im.quantize(colors=16)
        palette_img = palette_img or p
        images.append(p)
    durations = [90] * len(images)
    durations[-1] = 2500
    images[0].save(out, save_all=True, append_images=images[1:], duration=durations,
                   loop=0, optimize=True, disposal=1)
    print(f"wrote {out} ({out.stat().st_size // 1024} KB, {len(images)} frames)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--out", type=Path, default=ROOT / "docs")
    args = ap.parse_args()
    args.out.mkdir(exist_ok=True)

    rec = Recorder()
    g = play(args.seed, rec)
    ui.death_screen(rec, g)
    print(f"seed {args.seed}: reached {g.depth * 100}m in {g.turns} turns, killed by a {g.killed_by}")
    data = {"seed": args.seed, "depth": g.depth, "turns": g.turns, "kills": g.kills,
            "killedBy": g.killed_by, "frames": rec.frames}
    build_page(data, args.out / "index.html")
    build_gif(rec.frames, args.out / "demo.gif")


if __name__ == "__main__":
    main()
