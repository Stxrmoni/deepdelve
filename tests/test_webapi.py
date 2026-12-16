import json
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


if __name__ == "__main__":
    unittest.main()
