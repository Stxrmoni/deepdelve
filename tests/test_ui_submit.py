import curses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from deepdelve import leaderboard, ui
from deepdelve.game import Game


class FakeWin:
    """Just enough of a curses window: records text, replays scripted keys."""

    def __init__(self, keys):
        self.keys = list(keys)
        self.text = []

    def getmaxyx(self):
        return 24, 80

    def erase(self):
        self.text = []

    def addstr(self, y, x, s, attr=0):
        self.text.append(s)

    def refresh(self):
        pass

    def getch(self):
        if not self.keys:
            raise AssertionError("ran out of scripted keys")
        return self.keys.pop(0)

    def screen(self):
        return "\n".join(self.text)


def keys(s):
    return [ord(c) for c in s]


def dead_game():
    g = Game(seed=3)
    g.wait()
    g.dead, g.killed_by = True, "rat"
    return g


class UISubmitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "cfg.json"
        patches = [
            mock.patch.object(leaderboard, "CONFIG_PATH", self.cfg),
            mock.patch.object(curses, "color_pair", lambda n: n << 8, create=True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_death_screen_submits_once(self):
        leaderboard.save_config({"name": "Tester"})
        calls = []
        win = FakeWin(keys("ssq"))
        again = ui.death_screen(win, dead_game(),
                                submit=lambda g, n, d: calls.append((n, d)) or (True, "ok!"))
        self.assertFalse(again)
        self.assertEqual(calls, [("Tester", None)])
        self.assertIn("ok!", win.screen())

    def test_death_screen_sends_daily_date(self):
        leaderboard.save_config({"name": "Tester"})
        calls = []
        g = dead_game()
        g.daily_date = "2026-12-16"
        ui.death_screen(FakeWin(keys("sq")), g, submit=lambda g, n, d: calls.append(d) or (True, "ok"))
        self.assertEqual(calls, ["2026-12-16"])

    def test_death_screen_offers_submit(self):
        win = FakeWin(keys("q"))
        ui.death_screen(win, dead_game(), submit=lambda *a: (True, ""))
        self.assertIn("[s] submit to leaderboard", win.screen())

    def test_first_submit_asks_for_name_and_saves_it(self):
        calls = []
        win = FakeWin(keys("s") + keys("Star") + [10] + keys("q"))
        ui.death_screen(win, dead_game(), submit=lambda g, n, d: calls.append(n) or (True, "ok"))
        self.assertEqual(calls, ["Star"])
        self.assertEqual(leaderboard.load_config(), {"name": "Star"})

    def test_cancelled_name_means_no_submit_and_can_try_again(self):
        calls = []
        win = FakeWin(keys("s") + [27] + keys("s") + keys("Bo") + [10] + keys("q"))
        ui.death_screen(win, dead_game(), submit=lambda g, n, d: calls.append(n) or (True, "ok"))
        self.assertEqual(calls, ["Bo"])

    def test_failed_submit_can_be_retried(self):
        leaderboard.save_config({"name": "Tester"})
        results = [(False, "Couldn't reach it."), (True, "Submitted!")]
        calls = []
        win = FakeWin(keys("sssq"))
        ui.death_screen(win, dead_game(), submit=lambda *a: calls.append(1) or results.pop(0))
        self.assertEqual(len(calls), 2)
        self.assertIn("Submitted!", win.screen())

    def test_failed_submit_still_lets_you_restart(self):
        leaderboard.save_config({"name": "Tester"})
        win = FakeWin(keys("sr"))
        again = ui.death_screen(win, dead_game(), submit=lambda *a: (False, "Couldn't reach it."))
        self.assertTrue(again)

    def test_ask_name_filters_and_caps(self):
        win = FakeWin(keys("a b!c") + keys("x" * 20) + [10])
        self.assertEqual(ui.ask_name(win, ""), "abc" + "x" * 13)

    def test_ask_name_backspace(self):
        win = FakeWin(keys("abc") + [curses.KEY_BACKSPACE, 127] + keys("z") + [10])
        self.assertEqual(ui.ask_name(win, ""), "az")

    def test_ask_name_escape_cancels(self):
        self.assertIsNone(ui.ask_name(FakeWin(keys("abc") + [27]), ""))

    def test_ask_name_refuses_blocked_word(self):
        # Enter on an invalid name does nothing; Esc then cancels
        self.assertIsNone(ui.ask_name(FakeWin(keys("admin") + [10, 27]), ""))

    def test_ask_name_starts_from_current(self):
        self.assertEqual(ui.ask_name(FakeWin(keys("2") + [10]), "Star"), "Star2")

    def test_daily_game_has_date(self):
        self.assertEqual(Game(1, daily_date="2026-12-16").daily_date, "2026-12-16")

    def test_restart_keeps_daily_seed(self):
        self.assertEqual(ui.next_game(Game(77, daily_date="2026-12-16")).seed, 77)
        self.assertEqual(ui.next_game(Game(77, daily_date="2026-12-16")).daily_date, "2026-12-16")
        self.assertIsNone(ui.next_game(Game(77)).daily_date)


if __name__ == "__main__":
    unittest.main()
