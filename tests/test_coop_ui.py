import curses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from deepdelve import leaderboard, ui
from deepdelve.coop import CoopGame

from .test_ui_submit import FakeWin, keys


class CoopUITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.object(leaderboard, "CONFIG_PATH", Path(self.tmp.name) / "cfg.json"),
                  mock.patch.object(curses, "color_pair", lambda n: n << 8, create=True)):
            p.start()
            self.addCleanup(p.stop)

    # ------------------------------------------------------------------ keys

    def test_key_maps(self):
        cases = {
            ord("d"): (0, "l"), ord("a"): (0, "h"), ord("w"): (0, "k"), ord("s"): (0, "j"),
            ord("q"): (0, "y"), ord("e"): (0, "u"), ord("z"): (0, "b"), ord("c"): (0, "n"),
            ord("f"): (0, "."), ord("r"): (0, "p"),
            curses.KEY_RIGHT: (1, "l"), curses.KEY_LEFT: (1, "h"), curses.KEY_UP: (1, "k"),
            curses.KEY_DOWN: (1, "j"), ord("7"): (1, "y"), ord("9"): (1, "u"),
            ord("1"): (1, "b"), ord("3"): (1, "n"), ord("0"): (1, "."), ord("."): (1, "."),
            10: (1, "."), ord("p"): (1, "p"),
        }
        for k, expected in cases.items():
            self.assertEqual(ui.coop_action(k), expected, k)
        self.assertIsNone(ui.coop_action(ord("x")))

    # ----------------------------------------------------------------- rounds

    def test_round_collects_both_players_in_either_order(self):
        g = CoopGame(1)
        win = FakeWin(keys("0f"))
        self.assertEqual(ui.choose_round(win, g), {0: ".", 1: "."})
        self.assertEqual(win.keys, [])

    def test_refused_action_is_ignored_and_explained(self):
        g = CoopGame(1, names=("Star", "Bob"))
        win = FakeWin(keys("rf0"))  # Star has no potions, so r does nothing
        self.assertEqual(ui.choose_round(win, g), {0: ".", 1: "."})
        self.assertIn("Star has no potions.", g.messages)

    def test_a_player_can_only_choose_once_per_round(self):
        g = CoopGame(1)
        win = FakeWin(keys("ff0"))
        self.assertEqual(ui.choose_round(win, g), {0: ".", 1: "."})
        self.assertEqual(win.keys, [])

    def test_fallen_player_does_not_choose(self):
        g = CoopGame(1)
        g.players[1].dead = True
        self.assertEqual(ui.choose_round(FakeWin(keys("f")), g), {0: "."})

    def test_escape_quits(self):
        self.assertIsNone(ui.choose_round(FakeWin([27]), CoopGame(1)))

    def test_help_key_shows_help_and_carries_on(self):
        win = FakeWin(keys("? ") + [27])
        self.assertIsNone(ui.choose_round(win, CoopGame(1)))
        self.assertEqual(win.keys, [])

    def test_play_one_round_then_quit(self):
        g = CoopGame(1)
        self.assertFalse(ui.play_coop(FakeWin(keys(" f0") + [27]), g))
        self.assertEqual((g.turns, g.actions), (1, ".."))

    def test_play_ends_on_death_and_can_restart(self):
        g = CoopGame(1)
        real = g.play_round

        def kill_both(get):
            real(get)
            for p in g.players:
                p.dead = True
        g.play_round = kill_both
        win = FakeWin(keys(" f0r"))  # first key closes the intro help
        self.assertTrue(ui.play_coop(win, g))  # the death screen's [r] starts a new run
        self.assertEqual(win.keys, [])

    # ----------------------------------------------------------------- screen

    def test_draw_shows_both_players_and_who_is_ready(self):
        g = CoopGame(1, names=("Star", "Bob"))
        win = FakeWin([])
        ui.draw_coop(win, g, {0: "."})
        screen = win.screen()
        for text in ("Star", "Bob", "@", "&", "[ready]", "KEYS: 0/5"):
            self.assertIn(text, screen)

    def test_fallen_marker_never_hides_a_living_player(self):
        g = CoopGame(1, names=("Star", "Bob"))
        a, b = g.players
        b.dead = True
        b.x, b.y = a.x, a.y  # standing on your partner's body is allowed
        cells = {}

        class Painter(FakeWin):
            def addstr(self, y, x, text, attr=0):
                for k, ch in enumerate(text):
                    cells[(y, x + k)] = ch  # later paints win, as on a real terminal

        ui.draw_coop(Painter([]), g, {})
        self.assertIn("@", cells.values())
        self.assertNotIn("x", [ch for pos, ch in cells.items() if pos[0] >= 3])

    def test_draw_shows_a_fallen_player(self):
        g = CoopGame(1, names=("Star", "Bob"))
        g.players[1].dead = True
        win = FakeWin([])
        ui.draw_coop(win, g, {})
        self.assertIn("FALLEN", win.screen())

    # ------------------------------------------------------------------- menu

    def test_menu_choices(self):
        for key, expected in [("1", "solo"), ("2", "daily"), ("3", "coop"), ("4", "chained"),
                              ("5", "hardcore")]:
            self.assertEqual(ui.menu(FakeWin(keys(key))), expected)
        self.assertIsNone(ui.menu(FakeWin(keys("q"))))
        self.assertIsNone(ui.menu(FakeWin([27])))

    def test_online_option_says_coming_soon_and_returns_to_menu(self):
        win = FakeWin(keys("6") + keys(" ") + keys("1"))
        self.assertEqual(ui.menu(win), "solo")
        self.assertEqual(win.keys, [])

    # ------------------------------------------------------------------ names

    def test_default_names(self):
        self.assertEqual(ui.ask_coop_names(FakeWin([10, 10])), ("Player1", "Player2"))

    def test_first_name_comes_from_your_account(self):
        leaderboard.save_config({"name": "Star", "key": "k" * 64})
        self.assertEqual(ui.ask_coop_names(FakeWin([10, 10])), ("Star", "Player2"))

    def test_names_can_be_edited(self):
        self.assertEqual(ui.ask_coop_names(FakeWin([10] + keys("x") + [10])), ("Player1", "Player2x"))

    def test_names_must_differ(self):
        leaderboard.save_config({"name": "Star", "key": "k" * 64})
        win = FakeWin([10] + [127] * 7 + keys("STAR") + [10, 27])
        self.assertIsNone(ui.ask_coop_names(win))

    def test_escape_cancels_names(self):
        self.assertIsNone(ui.ask_coop_names(FakeWin([27])))

    # ---------------------------------------------------------------- chained

    def test_chained_draw_shows_one_pool_and_the_chain(self):
        from deepdelve.chained import ChainedGame
        g = ChainedGame(1, names=("Star", "Bob"))
        win = FakeWin([])
        ui.draw_coop(win, g, {})
        screen = win.screen()
        for text in ("CHAINED", "Star", "Bob", "HP 30/30", "CHAIN 1/5", "POTIONS 0"):
            self.assertIn(text, screen)

    def test_chain_link_tiles_are_drawn_between_the_players(self):
        from deepdelve.chained import ChainedGame
        g = ChainedGame(3)
        y = g.level.start[1]
        x0 = g.level.start[0]
        for x in range(x0 - 2, x0 + 8):
            g.level.tiles[y][x] = "."
        a, b = g.players
        a.x, a.y, b.x, b.y = x0, y, x0 + 4, y
        g.monsters, g.items = [], {}
        g.explored = {(x, y) for x in range(x0 - 2, x0 + 8)}
        g.visible = set(g.explored)
        cells = {}

        class Painter(FakeWin):
            def addstr(self, yy, xx, text, attr=0):
                for k, ch in enumerate(text):
                    cells[(yy, xx + k)] = ch

        ui.draw_coop(Painter([]), g, {})
        row = [pos for pos, ch in cells.items() if ch == "@" and pos[0] >= 3][0][0]
        self.assertEqual(sorted(ch for pos, ch in cells.items() if pos[0] == row and ch == ":"),
                         [":", ":", ":"])

    def test_chain_never_hides_an_item_or_the_stairs(self):
        from deepdelve.chained import ChainedGame
        g = ChainedGame(3)
        y, x0 = g.level.start[1], g.level.start[0]
        for x in range(x0 - 2, x0 + 8):
            g.level.tiles[y][x] = "."
        a, b = g.players
        a.x, a.y, b.x, b.y = x0, y, x0 + 4, y
        g.monsters, g.items = [], {(x0 + 2, y): "key"}
        g.explored = {(x, y) for x in range(x0 - 2, x0 + 8)}
        g.visible = set(g.explored)
        cells = {}

        class Painter(FakeWin):
            def addstr(self, yy, xx, text, attr=0):
                for k, ch in enumerate(text):
                    cells[(yy, xx + k)] = ch

        ui.draw_coop(Painter([]), g, {})
        row = [pos for pos, ch in cells.items() if ch == "@" and pos[0] >= 3][0][0]
        self.assertEqual(sum(1 for pos, ch in cells.items() if pos[0] == row and ch == ":"), 2)

    def test_help_key_in_a_chained_game_shows_the_chained_rules(self):
        from deepdelve.chained import ChainedGame
        shown = []
        with mock.patch.object(ui, "show_text", lambda win, lines: shown.append(lines)):
            ui.choose_round(FakeWin(keys("?") + [27]), ChainedGame(1))
        self.assertEqual(shown, [ui.CHAINED_HELP])

    def test_chained_death_screen_names_the_cause(self):
        from deepdelve.chained import ChainedGame
        g = ChainedGame(1, names=("Star", "Bob"))
        g.over, g.killed_by = True, "chain"
        win = FakeWin(keys("q"))
        self.assertFalse(ui.death_screen(win, g, submit=lambda *a, **k: (True, ""),
                                         claim=None, recover=None))
        self.assertIn("Star and Bob", win.screen())
        self.assertIn("to the chain", win.screen())

    def test_next_chained_game_stays_chained(self):
        from deepdelve.chained import ChainedGame
        nxt = ui.next_coop(ChainedGame(77, daily_date="2026-12-16", names=("A", "B")))
        self.assertIsInstance(nxt, ChainedGame)

    # ---------------------------------------------------------------- restart

    def test_next_coop_game(self):
        daily = CoopGame(77, daily_date="2026-12-16", names=("A", "B"))
        nxt = ui.next_coop(daily)
        self.assertEqual((nxt.seed, nxt.daily_date, [p.name for p in nxt.players]),
                         (77, "2026-12-16", ["A", "B"]))
        free = ui.next_coop(CoopGame(77, names=("A", "B")))
        self.assertEqual((free.daily_date, [p.name for p in free.players]), (None, ["A", "B"]))


if __name__ == "__main__":
    unittest.main()
