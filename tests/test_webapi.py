import json
import os
import unittest

from deepdelve import webapi
from deepdelve.runlog import replay


class WebApiTests(unittest.TestCase):
    def test_view_is_requested_size_and_centred_on_player(self):
        webapi.start(seed=5)
        v = json.loads(webapi.view(21, 13))
        self.assertEqual(len(v["glyphs"]), 13)
        self.assertTrue(all(len(r) == 21 and len(c) == 21 for r, c in zip(v["glyphs"], v["cls"])))
        flat = "".join("".join(r) for r in v["glyphs"])
        self.assertEqual(flat.count("@"), 1)

    def test_hud_and_messages(self):
        webapi.start(seed=5)
        v = json.loads(webapi.view(21, 13))
        h = v["hud"]
        self.assertEqual((h["hp"], h["max_hp"], h["keys"], h["need"]), (20, 20, 0, 5))
        self.assertFalse(h["dead"])
        self.assertTrue(v["messages"])

    def test_act_matches_replay_and_records_actions(self):
        webapi.start(seed=7)
        for c in "llhhjjkk.p":
            webapi.act(c)
        g = webapi.current()
        self.assertEqual(g.actions, "llhhjjkk.p")
        self.assertEqual(replay(7, g.actions).turns, g.turns)

    def test_unknown_action_is_ignored(self):
        webapi.start(seed=7)
        webapi.act("Z")
        self.assertEqual(webapi.current().actions, "")

    def test_daily_uses_todays_seed(self):
        from deepdelve.runlog import daily_seed, today_utc
        webapi.start(daily=True)
        g = webapi.current()
        self.assertEqual(g.seed, daily_seed(today_utc()))
        self.assertEqual(g.daily_date, today_utc().isoformat())

    def test_dead_game_stops_and_reports(self):
        webapi.start(seed=3)
        g = webapi.current()
        g.hp, g.dead, g.killed_by = 0, True, "rat"
        webapi.act("l")
        v = json.loads(webapi.view(21, 13))
        self.assertTrue(v["hud"]["dead"])
        self.assertEqual(v["hud"]["killed_by"], "rat")
        self.assertEqual(g.actions, "")

    def test_cls_marks_player_and_unseen_is_blank(self):
        webapi.start(seed=5)
        v = json.loads(webapi.view(61, 19))
        cells = [(r, c) for rg, rc in zip(v["glyphs"], v["cls"]) for r, c in zip(rg, rc)]
        self.assertIn(("@", "@"), cells)
        self.assertIn((" ", " "), cells)


def _wall_dir(g, i):
    """Put player i next to a wall; return a move key into it."""
    from deepdelve.coop import ACTIONS
    lv = g.level
    for y in range(lv.height):
        for x in range(lv.width):
            if not lv.walkable(x, y) or g.monster_at(x, y) or g.player_at(x, y):
                continue
            for key, (dx, dy) in ACTIONS.items():
                if not lv.walkable(x + dx, y + dy) and not g.player_at(x + dx, y + dy):
                    g.players[i].x, g.players[i].y = x, y
                    return key
    return None


class CoopWebTests(unittest.TestCase):
    def test_coop_and_chained_start(self):
        from deepdelve.chained import ChainedGame
        from deepdelve.coop import CoopGame
        webapi.start(seed=5, mode="coop")
        self.assertIs(type(webapi.current()), CoopGame)
        webapi.start(seed=5, mode="chained")
        self.assertIs(type(webapi.current()), ChainedGame)
        g = webapi.current()
        self.assertEqual([p.name for p in g.players], ["Player 1", "Player 2"])

    def test_daily_coop(self):
        from deepdelve.runlog import daily_seed, today_utc
        webapi.start(daily=True, mode="coop")
        g = webapi.current()
        self.assertEqual(g.seed, daily_seed(today_utc()))
        self.assertEqual(g.daily_date, today_utc().isoformat())

    def test_turns_alternate_and_round_plays(self):
        webapi.start(seed=5, mode="coop")
        g = webapi.current()
        c = lambda: json.loads(webapi.view(21, 13))["coop"]
        self.assertEqual(c()["turn"], 0)
        self.assertEqual(c()["picked"], [False, False])
        webapi.act(".")
        self.assertEqual(c()["turn"], 1)
        self.assertEqual(c()["picked"], [True, False])
        self.assertEqual(g.turns, 0)
        webapi.act(".")
        self.assertEqual(g.turns, 1)
        self.assertEqual(c()["turn"], 0)
        self.assertEqual(c()["picked"], [False, False])
        self.assertEqual(g.actions, "..")

    def test_refused_pick_not_consumed(self):
        webapi.start(seed=5, mode="coop")
        g = webapi.current()
        k = _wall_dir(g, 0)
        self.assertIsNotNone(k)
        webapi.act(k)
        co = json.loads(webapi.view(21, 13))["coop"]
        self.assertEqual((co["turn"], co["picked"]), (0, [False, False]))
        self.assertEqual(g.messages[-1], "That's a wall.")

    def test_players_cannot_share_a_tile(self):
        from deepdelve.coop import ACTIONS
        webapi.start(seed=5, mode="coop")
        g = webapi.current()
        a, b = g.players
        key = next(k for k, (dx, dy) in ACTIONS.items() if (a.x + dx, a.y + dy) == (b.x, b.y))
        webapi.act(key)  # player 1 walks onto player 2: refused
        self.assertEqual(g.messages[-1], "Player 2 is in the way.")
        self.assertEqual(webapi.current().actions, "")
        # player 1 wanders off, then player 2 may not step onto player 1's destination
        free = next(k for k, (dx, dy) in ACTIONS.items()
                    if g.refusal(0, k) is None and (a.x + dx, a.y + dy) != (b.x, b.y))
        dx, dy = ACTIONS[free]
        webapi.act(free)
        for k, (ex, ey) in ACTIONS.items():
            if (b.x + ex, b.y + ey) == (a.x + dx, a.y + dy):
                webapi.act(k)
                self.assertEqual(g.messages[-1], "Player 1 is moving there.")
                self.assertEqual(json.loads(webapi.view(21, 13))["coop"]["turn"], 1)
                break

    def test_dead_player_is_skipped(self):
        webapi.start(seed=5, mode="coop")
        g = webapi.current()
        g.players[0].dead = True
        self.assertEqual(json.loads(webapi.view(21, 13))["coop"]["turn"], 1)
        webapi.act(".")
        self.assertEqual(g.turns, 1)
        self.assertEqual(g.actions, ".")
        g.players[1].dead = True
        self.assertIsNone(json.loads(webapi.view(21, 13))["coop"]["turn"])
        webapi.act(".")
        self.assertEqual(g.actions, ".")

    def test_dead_game_ignores_act_chained(self):
        webapi.start(seed=5, mode="chained")
        g = webapi.current()
        g.over = True
        webapi.act(".")
        self.assertEqual(g.actions, "")
        self.assertIsNone(json.loads(webapi.view(21, 13))["coop"]["turn"])

    def test_view_shape_all_modes(self):
        for mode, want in (("solo", "solo"), ("hardcore", "hardcore"),
                           ("coop", "coop"), ("chained", "chained")):
            webapi.start(seed=5, mode=mode)
            v = json.loads(webapi.view(31, 15))
            self.assertEqual(v["mode"], want)
            self.assertEqual(set(v), {"glyphs", "cls", "messages", "hud", "mode", "coop"})
            if mode in ("solo", "hardcore"):
                self.assertIsNone(v["coop"])
                continue
            co = v["coop"]
            self.assertEqual(set(co), {"turn", "picked", "players", "shared", "chain"})
            self.assertEqual([p["glyph"] for p in co["players"]], ["@", "&"])
            self.assertEqual(set(co["players"][0]),
                             {"name", "glyph", "hp", "max_hp", "attack", "potions", "dead"})
            cells = {(a, b) for rg, rc in zip(v["glyphs"], v["cls"]) for a, b in zip(rg, rc)}
            self.assertIn(("@", "@"), cells)
            self.assertIn(("&", "&"), cells)
            for k in ("depth", "keys", "need", "turns", "dead", "killed_by", "seed", "daily",
                      "level", "version", "kills", "hp", "max_hp", "attack", "potions"):
                self.assertIn(k, v["hud"])
            if mode == "coop":
                self.assertIsNone(co["shared"])
                self.assertIsNone(co["chain"])
            else:
                g = webapi.current()
                self.assertEqual(co["shared"], {"hp": g.hp, "max_hp": g.max_hp, "potions": g.potions})
                self.assertEqual(co["chain"], {"dist": g.chain_distance(), "max": 5})
                self.assertEqual(v["hud"]["hp"], g.hp)

    def test_fallen_player_drawn_as_x(self):
        webapi.start(seed=5, mode="coop")
        webapi.current().players[1].dead = True
        v = json.loads(webapi.view(31, 15))
        cells = {(a, b) for rg, rc in zip(v["glyphs"], v["cls"]) for a, b in zip(rg, rc)}
        self.assertIn(("x", "x"), cells)
        self.assertIn(("@", "@"), cells)
        self.assertEqual(v["coop"]["players"][1]["dead"], True)

    def test_coop_items_never_look_like_player_two(self):
        # A charm is '&' in solo, which is player 2's glyph in co-op (the terminal uses '*').
        webapi.start(seed=5, mode="coop")
        g = webapi.current()
        p = g.players[0]
        spots = [(p.x + dx, p.y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                 if g.level.walkable(p.x + dx, p.y + dy) and (p.x + dx, p.y + dy) in g.visible
                 and (p.x + dx, p.y + dy) != (g.players[1].x, g.players[1].y)]
        self.assertGreaterEqual(len(spots), 2)
        g.items[spots[0]], g.items[spots[1]] = "charm", "whetstone"
        v = json.loads(webapi.view(31, 15))
        cells = {(a, b) for rg, rc in zip(v["glyphs"], v["cls"]) for a, b in zip(rg, rc)}
        self.assertIn(("*", "*"), cells)
        self.assertIn(("|", "|"), cells)
        self.assertEqual(sum(1 for rg in v["glyphs"] for c in rg if c == "&"), 1)  # player 2 only

    def test_chained_view_has_chain_tiles(self):
        from deepdelve.coop import ACTIONS
        webapi.start(seed=5, mode="chained")
        g = webapi.current()
        # walk player 1 away from player 2 until the chain is 2+ steps long
        for _ in range(30):
            if g.chain_distance() >= 3:
                break
            key = next((k for k in ACTIONS if g.refusal(0, k) is None
                        and g.player_at(g.players[0].x + ACTIONS[k][0],
                                        g.players[0].y + ACTIONS[k][1]) is None
                        and g.monster_at(g.players[0].x + ACTIONS[k][0],
                                         g.players[0].y + ACTIONS[k][1]) is None), None)
            if key is None:
                break
            before = g.players[0].x, g.players[0].y
            g.players[0].x += ACTIONS[key][0]
            g.players[0].y += ACTIONS[key][1]
            if g.chain_distance() > 4 or g.chain_distance() <= 2 and (g.players[0].x, g.players[0].y) == before:
                break
        g.update_fov()
        self.assertGreaterEqual(g.chain_distance(), 3)
        v = json.loads(webapi.view(41, 21))
        self.assertEqual(v["coop"]["chain"]["dist"], g.chain_distance())
        cells = {(a, b) for rg, rc in zip(v["glyphs"], v["cls"]) for a, b in zip(rg, rc)}
        self.assertIn((":", ":"), cells)


class BundleTests(unittest.TestCase):
    def test_bundle_plays_coop_with_only_bundled_modules(self):
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
        import build_web
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "deepdelve.json"
            build_web.build(out)
            files = json.loads(out.read_text())
            pkg = Path(d) / "site" / "deepdelve"
            pkg.mkdir(parents=True)
            for name, src in files.items():
                (pkg / name).write_text(src)
            code = (
                "import json\n"
                "from deepdelve import webapi\n"
                "for mode in ('coop', 'chained'):\n"
                "    webapi.start(seed=5, mode=mode)\n"
                "    webapi.act('.'); webapi.act('.')\n"
                "    assert webapi.current().turns == 1, mode\n"
                "    assert json.loads(webapi.view(21, 13))['mode'] == mode\n"
                "print('ok')\n")
            r = subprocess.run([sys.executable, "-c", code], cwd=str(Path(d) / "site"),
                               # Windows can't start Python with an empty environment.
                               env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
                               capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr)


if __name__ == "__main__":
    unittest.main()
