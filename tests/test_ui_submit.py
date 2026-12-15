import curses
import json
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


KEY = "k" * 64
CODE = "ABCD-2345-EFGH"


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
        leaderboard.save_config({"name": "Tester", "key": KEY})
        calls = []
        win = FakeWin(keys("ssq"))
        again = ui.death_screen(win, dead_game(),
                                submit=lambda g, n, d, key: calls.append((n, d, key)) or (True, "ok!"))
        self.assertFalse(again)
        self.assertEqual(calls, [("Tester", None, KEY)])
        self.assertIn("ok!", win.screen())

    def test_death_screen_sends_daily_date(self):
        leaderboard.save_config({"name": "Tester", "key": KEY})
        calls = []
        g = dead_game()
        g.daily_date = "2026-12-16"
        ui.death_screen(FakeWin(keys("sq")), g, submit=lambda g, n, d, key: calls.append(d) or (True, "ok"))
        self.assertEqual(calls, ["2026-12-16"])

    def test_death_screen_offers_submit(self):
        win = FakeWin(keys("q"))
        ui.death_screen(win, dead_game(), submit=lambda *a, **k: (True, ""))
        self.assertIn("[s] submit to leaderboard", win.screen())

    def test_failed_submit_can_be_retried(self):
        leaderboard.save_config({"name": "Tester", "key": KEY})
        results = [(False, "Couldn't reach it."), (True, "Submitted!")]
        calls = []
        win = FakeWin(keys("sssq"))
        ui.death_screen(win, dead_game(), submit=lambda *a, **k: calls.append(1) or results.pop(0))
        self.assertEqual(len(calls), 2)
        self.assertIn("Submitted!", win.screen())

    def test_failed_submit_still_lets_you_restart(self):
        leaderboard.save_config({"name": "Tester", "key": KEY})
        win = FakeWin(keys("sr"))
        again = ui.death_screen(win, dead_game(), submit=lambda *a, **k: (False, "Couldn't reach it."))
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


class AccountUITests(unittest.TestCase):
    setUp = UISubmitTests.setUp

    def death(self, keylist, claim=None, recover=None):
        self.calls = []
        win = FakeWin(keylist)
        ui.death_screen(win, dead_game(),
                        submit=lambda g, n, d, key: self.calls.append((n, key)) or (True, "ok"),
                        claim=claim or (lambda n: ("ok", KEY, CODE)),
                        recover=recover or (lambda n, c: (True, "Recovery sent.", "r" * 64)))
        return win

    def test_first_submit_claims_name_shows_code_and_submits(self):
        win = self.death(keys("s") + keys("Star") + [10] + keys("x") + [10] + keys("q"))
        self.assertEqual(self.calls, [("Star", KEY)])
        self.assertEqual(leaderboard.load_config(), {"name": "Star", "key": KEY})
        self.assertNotIn("code", json.dumps(leaderboard.load_config()).lower())

    def test_recovery_code_screen_waits_for_enter(self):
        win = FakeWin(keys("abc") + [10])
        ui.show_recovery_code(win, CODE)
        self.assertIn(CODE, win.screen())
        self.assertEqual(win.keys, [])

    def test_claim_offline_saves_nothing(self):
        self.death(keys("s") + keys("Star") + [10] + keys(" ") + keys("q"),
                   claim=lambda n: ("offline", None, None))
        self.assertEqual(self.calls, [])
        self.assertEqual(leaderboard.load_config(), {})

    def test_taken_name_pick_another(self):
        answers = [("taken", None, None), ("ok", KEY, CODE)]
        self.death(keys("s") + keys("Star") + [10] + keys("n") + keys("2") + [10] + [10]
                   + keys("q"), claim=lambda n: answers.pop(0))
        self.assertEqual(self.calls, [("Star2", KEY)])

    def test_taken_name_recover_with_code(self):
        seen = []
        self.death(keys("s") + keys("Star") + [10] + keys("r") + keys("abcd2345efgh") + [10]
                   + keys(" ") + keys("q"),
                   claim=lambda n: ("taken", None, None),
                   recover=lambda n, c: seen.append((n, c)) or (True, "Recovery sent.", "r" * 64))
        self.assertEqual(seen, [("Star", "ABCD2345EFGH")])
        self.assertEqual(leaderboard.load_config(), {"name": "Star", "key": "r" * 64})
        self.assertEqual(self.calls, [("Star", "r" * 64)])

    def test_failed_recovery_goes_back_to_name(self):
        self.death(keys("s") + keys("Star") + [10] + keys("r") + keys("x") + [10] + keys(" ")
                   + [27] + keys("q"),
                   claim=lambda n: ("taken", None, None),
                   recover=lambda n, c: (False, "That doesn't look like a recovery code.", None))
        self.assertEqual(self.calls, [])
        self.assertEqual(leaderboard.load_config(), {})

    def test_change_name_from_death_screen(self):
        # Runs not showing up (say a mistyped recovery code)? [n] starts over with the name.
        leaderboard.save_config({"name": "Star", "key": "old" + "0" * 61})
        win = self.death(keys("n") + [10] + keys("r") + keys("abcd2345efgh") + [10] + keys(" ")
                         + keys("s") + keys("q"),
                         claim=lambda n: ("taken", None, None),
                         recover=lambda n, c: (True, "Recovery sent.", "r" * 64))
        self.assertEqual(leaderboard.load_config(), {"name": "Star", "key": "r" * 64})
        self.assertEqual(self.calls, [("Star", "r" * 64)])

    def test_death_screen_offers_change_name(self):
        win = self.death(keys("q"))
        self.assertIn("[n] change name", win.screen())

    def test_lost_claim_reply_is_retried_with_same_key_then_recovered(self):
        # The server saved the claim but the reply timed out; on retry the name looks taken.
        attempts, recovered = [], []

        def claim(n, attempt=None):
            attempts.append(attempt)
            return ("offline", "a" * 64, CODE) if len(attempts) == 1 else ("taken", None, None)

        self.death(keys("s") + keys("Star") + [10] + keys(" ")  # offline
                   + keys("s") + keys("Star") + [10]  # retry: taken -> auto-recover
                   + keys(" ") + [10] + keys("q"),
                   claim=claim,
                   recover=lambda n, c: recovered.append((n, c)) or (True, "sent", "a" * 64))
        self.assertEqual(attempts, [None, ("a" * 64, CODE)])
        self.assertEqual(recovered, [("Star", leaderboard.normalise_code(CODE))])
        self.assertEqual(leaderboard.load_config(), {"name": "Star", "key": "a" * 64})
        self.assertEqual(self.calls, [("Star", "a" * 64)])

    def test_escape_on_name_cancels(self):
        self.death(keys("s") + [27] + keys("q"))
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
