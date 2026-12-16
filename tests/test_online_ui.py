import curses
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from deepdelve import leaderboard, ui
from deepdelve.chained import ChainedGame
from deepdelve.coop import CoopGame

from .test_ui_submit import FakeWin, keys


class PartnerLeft(Exception):
    pass


class RoomError(Exception):
    pass


class OnlineWin(FakeWin):
    """FakeWin with the timeout/nodelay calls a real window has. A non-blocking read with
    no keys left returns -1, like curses does."""

    def __init__(self, ks, polls=()):
        super().__init__(ks)
        self.polls = list(polls)  # what non-blocking reads (Esc checks while waiting) see
        self.nonblocking = False

    def nodelay(self, flag):
        self.nonblocking = bool(flag)

    def timeout(self, ms):
        pass  # reads still come from the script

    def getch(self):
        if self.nonblocking:
            return self.polls.pop(0) if self.polls else -1
        return super().getch()


class FakeRoom:
    def __init__(self, slot=0, mode="coop", seed=1, daily_date=None, names=("Star", "Bob"),
                 partner_picks=(), leave_after=None, guest_cancelled=False):
        self.code, self.seed, self.mode, self.daily_date = "ABCDE", seed, mode, daily_date
        self.slot, self.names = slot, list(names)
        self.partner_picks = list(partner_picks)
        self.leave_after = leave_after  # raise PartnerLeft when this many waits are done
        self.guest_cancelled = guest_cancelled
        self.sent, self.waits, self.left = [], [], False
        self.pings = 0
        self.checks = 0

    def check(self):
        self.checks += 1

    def wait_for_guest(self, tick=None):
        if tick is not None and tick() is False:
            raise PartnerLeft("cancelled")
        return self.names[1]

    def send_pick(self, rnd, action):
        self.sent.append((rnd, action))

    def wait_pick(self, rnd, tick=None):
        if not self.partner_picks and tick is not None and tick() is False:
            raise PartnerLeft("cancelled")  # nothing more scripted: the player pressed Esc
        if self.leave_after is not None and len(self.waits) >= self.leave_after:
            raise PartnerLeft("Your partner left. Run ended.")
        self.waits.append(rnd)
        return self.partner_picks.pop(0)

    def ping(self):
        self.pings += 1

    def leave(self):
        self.left = True


def fake_online(create=None, join=None):
    return types.SimpleNamespace(RoomError=RoomError, PartnerLeft=PartnerLeft,
                                 create_room=create, join_room=join)


class OnlineUITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.object(leaderboard, "CONFIG_PATH", Path(self.tmp.name) / "cfg.json"),
                  mock.patch.object(curses, "color_pair", lambda n: n << 8, create=True)):
            p.start()
            self.addCleanup(p.stop)
        leaderboard.save_config({"name": "Star", "key": "k" * 64})
        self.submitted = []
        patcher = mock.patch.object(
            ui, "death_screen",
            lambda win, g, **kw: self.submitted.append((g, kw)) or False)
        patcher.start()
        self.addCleanup(patcher.stop)

    # ------------------------------------------------------------------ menu

    def test_menu_key_6_chooses_online(self):
        self.assertEqual(ui.menu(FakeWin(keys("6"))), "online")

    def test_host_or_join_screen_offers_both_and_esc_leaves(self):
        win = OnlineWin([27])
        ui.online_menu(win, fake_online())
        self.assertEqual(win.keys, [])

    # ------------------------------------------------------------------ host

    def test_host_shows_the_code_and_starts_when_a_guest_joins(self):
        room = FakeRoom(slot=0)
        seen = []
        real = room.wait_for_guest

        def wait(tick=None):
            tick()
            seen.append(win.screen())
            return real(tick)
        room.wait_for_guest = wait
        created = []
        online = fake_online(create=lambda name, mode, daily_date=None: created.append(
            (name, mode)) or room)
        win = OnlineWin(keys("hc") + keys(" ") + [27])  # host, co-op, help key, Esc in the game
        ui.online_menu(win, online)
        self.assertEqual(created, [("Star", "coop")])
        self.assertIn("ABCDE", seen[0])
        self.assertIn("Waiting for a player", seen[0])
        self.assertTrue(room.left)

    def test_host_can_choose_chained(self):
        room = FakeRoom(slot=0, mode="chained")
        created = []
        online = fake_online(create=lambda name, mode, daily_date=None: created.append(mode) or room)
        ui.online_menu(OnlineWin(keys("hn") + keys(" ") + [27]), online)
        self.assertEqual(created, ["chained"])

    def test_esc_while_waiting_for_a_guest_cancels_quietly(self):
        room = FakeRoom(slot=0)
        online = fake_online(create=lambda *a, **k: room)
        win = OnlineWin(keys("hc"), polls=[27])
        # The host screen's tick sees Esc; the FakeRoom turns that into PartnerLeft.
        ui.online_menu(win, online)
        self.assertTrue(room.left)
        self.assertEqual(self.submitted, [])

    def test_unsaved_name_is_asked(self):
        leaderboard.save_config({})
        room = FakeRoom(slot=0)
        names = []
        online = fake_online(create=lambda name, mode, daily_date=None: names.append(name) or room)
        ui.online_menu(OnlineWin(keys("Zed") + [10] + keys("hc") + keys(" ") + [27]), online)
        self.assertEqual(names, ["Zed"])

    def test_create_room_failure_is_shown(self):
        def boom(*a, **k):
            raise RoomError("Can't reach the server.")
        win = OnlineWin(keys("hc") + keys(" "))
        ui.online_menu(win, fake_online(create=boom, ))
        self.assertEqual(win.keys, [])

    # ------------------------------------------------------------------ join

    def test_bad_code_shows_the_error_then_a_good_one_is_accepted(self):
        room = FakeRoom(slot=1)
        calls = []

        def join(code, name):
            calls.append(code)
            if code != "ABCDE":
                raise RoomError("No such room.")
            return room
        # j, "zzzzz" Enter, any key to dismiss, clear code, "abcde" (lower-case) Enter, Esc in game
        win = OnlineWin(keys("j") + keys("zzzzz") + [10] + keys(" ") + [127] * 5
                        + keys("abcde") + [10] + keys(" "), polls=[27])  # room, help key, Esc while waiting
        ui.online_menu(win, fake_online(join=join))
        self.assertEqual(calls, ["ZZZZZ", "ABCDE"])
        self.assertTrue(room.left)

    def test_short_code_is_not_submitted(self):
        calls = []
        win = OnlineWin(keys("j") + keys("ab") + [10, 27])
        ui.online_menu(win, fake_online(join=lambda c, n: calls.append(c)))
        self.assertEqual(calls, [])

    # ------------------------------------------------------------------ play

    def test_slot0_picks_sends_then_waits_for_slot1(self):
        room = FakeRoom(slot=0, partner_picks=["."])
        # intro help key, then "l" (right) would need a free tile: use wait, which is always ok
        win = OnlineWin(keys(" ") + keys(".") + [27])
        ui.play_online(win, room, fake_online())
        self.assertEqual(room.sent, [(0, ".")])
        self.assertEqual(room.waits, [0])
        self.assertTrue(room.left)

    def test_slot1_waits_for_slot0_first_then_picks(self):
        room = FakeRoom(slot=1, partner_picks=["."])
        win = OnlineWin(keys(" ") + keys("."), polls=[27])
        ui.play_online(win, room, fake_online())
        self.assertEqual(room.waits, [0])
        self.assertEqual(room.sent, [(0, ".")])

    def test_both_clients_reach_the_same_state(self):
        a = FakeRoom(slot=0, partner_picks=["."])
        b = FakeRoom(slot=1, partner_picks=["."])
        games = []
        real = ui.CoopGame

        def spy(*args, **kw):
            games.append(real(*args, **kw))
            return games[-1]
        with mock.patch.object(ui, "CoopGame", spy):
            ui.play_online(OnlineWin(keys(" ") + keys(".") + [27]), a, fake_online())
            ui.play_online(OnlineWin(keys(" ") + keys("."), polls=[27]), b, fake_online())
        # Esc comes while picking round 2, so exactly one round was played on each side.
        self.assertEqual([g.actions for g in games], ["..", ".."])
        self.assertEqual([g.seed for g in games], [1, 1])

    def test_names_come_from_the_room(self):
        room = FakeRoom(slot=0, names=("Star", "Bob"))
        built = []
        real = ui.CoopGame
        with mock.patch.object(ui, "CoopGame",
                               lambda *a, **k: built.append(k) or real(*a, **k)):
            ui.play_online(OnlineWin(keys(" ") + [27]), room, fake_online())
        self.assertEqual(built[0]["names"], ("Star", "Bob"))

    def test_chained_room_builds_a_chained_game(self):
        room = FakeRoom(slot=0, mode="chained")
        built = []
        real = ui.ChainedGame
        with mock.patch.object(ui, "ChainedGame",
                               lambda *a, **k: built.append(1) or real(*a, **k)):
            ui.play_online(OnlineWin(keys(" ") + [27]), room, fake_online())
        self.assertEqual(built, [1])

    def test_pings_while_the_player_is_thinking(self):
        room = FakeRoom(slot=0)
        win = OnlineWin(keys(" ") + [27])
        real = win.getch
        calls = []

        def getch():
            calls.append(1)
            return -1 if len(calls) == 2 else real()
        win.getch = getch
        ui.play_online(win, room, fake_online())
        self.assertEqual(room.pings, 2)  # every pass round the loop, not just the timeouts
        self.assertEqual(room.checks, 2)  # one per round (the quick ones) and one per timeout

    def test_every_pass_pings_even_when_keys_are_refused(self):
        room = FakeRoom(slot=0)
        win = OnlineWin(keys(" ") + keys("ppp") + [27])  # three refused potions, then Esc
        ui.play_online(win, room, fake_online())
        self.assertGreaterEqual(room.pings, 4)

    def test_surviving_player_notices_a_leave_while_the_partner_is_dead(self):
        from . import test_online as t
        clock = t.Clock()
        pb = t.FakePocketBase(clock)
        kw = dict(url=t.URL, opener=pb, clock=clock, sleep=clock.sleep)
        host = t.create_room("Star", "coop", **kw)
        guest = t.join_room(host.code, "Bob", **kw)
        host.wait_for_guest()
        guest.leave()
        g = CoopGame(1, names=("Star", "Bob"))
        g.players[1].dead = True
        online = types.SimpleNamespace(RoomError=t.RoomError, PartnerLeft=t.PartnerLeft)
        with mock.patch.object(ui, "CoopGame", lambda *a, **k: g):
            win = OnlineWin(keys(" ") + keys(".") * 3)
            ui.play_online(win, host, online)
        self.assertIn("Your partner left. Run ended.", win.screen())
        self.assertEqual(self.submitted, [])
        self.assertEqual(g.actions, "")

    def test_a_pick_wait_with_a_timeout_checks_the_partner(self):
        room = FakeRoom(slot=0)
        win = OnlineWin(keys(" ") + [27])
        real = win.getch
        calls = []

        def getch():
            calls.append(1)
            return -1 if len(calls) in (2, 3) else real()
        win.getch = getch
        ui.play_online(win, room, fake_online())
        self.assertEqual(room.checks, 3)  # round start + two idle timeouts

    def test_help_screens_keep_pinging_so_the_partner_does_not_time_out(self):
        from . import test_online as t
        clock = t.Clock()
        pb = t.FakePocketBase(clock)
        kw = dict(url=t.URL, opener=pb, clock=clock, sleep=clock.sleep)
        host = t.create_room("Star", "coop", **kw)
        guest = t.join_room(host.code, "Bob", **kw)
        host.wait_for_guest()
        win = OnlineWin([])
        n = []

        def getch():
            n.append(1)
            if len(n) > 90:
                return ord(" ")
            clock.now += 1.0  # a second passes with no key
            return -1
        win.getch = getch
        ui.show_text(win, ["HELP"], room=host)
        self.assertGreater(clock.now - 1000, 89)
        guest.check()  # would raise PartnerLeft if the host had gone silent for 90 s

    def test_the_question_mark_help_in_a_pick_also_keeps_pinging(self):
        room = FakeRoom(slot=0)
        win = OnlineWin(keys(" ") + keys("?") + [-1, -1, -1] + keys(" ") + [27])
        ui.play_online(win, room, fake_online())
        self.assertGreaterEqual(room.pings, 4)  # 3 idle help seconds plus the loop passes

    def test_a_pick_that_does_nothing_is_not_sent(self):
        room = FakeRoom(slot=0)
        win = OnlineWin(keys(" ") + keys("p") + [27])  # no potions
        ui.play_online(win, room, fake_online())
        self.assertEqual(room.sent, [])

    def test_a_conflicting_pick_for_slot1_is_reasked_not_sent(self):
        g = CoopGame(1, names=("Star", "Bob"))
        y, x0 = g.level.start[1], g.level.start[0]
        for x in range(x0 - 2, x0 + 8):
            g.level.tiles[y][x] = "."
        a, b = g.players
        a.x, a.y, b.x, b.y = x0, y, x0 + 2, y
        g.monsters, g.items = [], {}
        room = FakeRoom(slot=1, partner_picks=["l"])  # slot 0 steps right, onto x0+1
        # slot 1 tries to step left onto the same tile (refused), then waits instead
        win = OnlineWin(keys(" ") + keys("h") + keys("."), polls=[27])
        with mock.patch.object(ui, "CoopGame", lambda *a, **k: g):
            ui.play_online(win, room, fake_online())
        self.assertEqual(room.sent, [(0, ".")])
        self.assertIn("Star is moving there.", g.messages)

    def test_dead_partner_is_not_waited_for(self):
        room = FakeRoom(slot=0)
        g = CoopGame(1, names=("Star", "Bob"))
        g.players[1].dead = True
        with mock.patch.object(ui, "CoopGame", lambda *a, **k: g):
            ui.play_online(OnlineWin(keys(" ") + keys(".") + [27]), room, fake_online())
        self.assertEqual(room.sent, [(0, ".")])
        self.assertEqual(room.waits, [])

    def test_dead_self_sends_nothing(self):
        room = FakeRoom(slot=1, partner_picks=["."])
        g = CoopGame(1, names=("Star", "Bob"))
        g.players[1].dead = True
        with mock.patch.object(ui, "CoopGame", lambda *a, **k: g):
            ui.play_online(OnlineWin(keys(" "), polls=[27]), room, fake_online())
        self.assertEqual(room.sent, [])
        self.assertEqual(room.waits, [0])

    def test_esc_while_waiting_leaves_quietly(self):
        room = FakeRoom(slot=0, partner_picks=["."])

        def wait(rnd, tick=None):
            if tick and tick() is False:
                raise PartnerLeft("cancelled")
            return "."
        room.wait_pick = wait
        win = OnlineWin(keys(" ") + keys("."), polls=[27])
        ui.play_online(win, room, fake_online())
        self.assertTrue(room.left)
        self.assertEqual(self.submitted, [])
        self.assertNotIn("RUN ENDED", win.screen())

    def test_waiting_screen_names_the_partner(self):
        room = FakeRoom(slot=0, partner_picks=["."])
        screens = []
        real_wait = room.wait_pick

        def wait(rnd, tick=None):
            tick()
            screens.append(win.screen())
            return real_wait(rnd)
        room.wait_pick = wait
        win = OnlineWin(keys(" ") + keys(".") + [27])
        ui.play_online(win, room, fake_online())
        self.assertIn("waiting for Bob", screens[0])

    def test_partner_left_shows_the_message_and_submits_nothing(self):
        room = FakeRoom(slot=0, leave_after=0)
        win = OnlineWin(keys(" ") + keys(".") + keys(" "))
        ui.play_online(win, room, fake_online())
        self.assertIn("Your partner left. Run ended.", win.screen())
        self.assertTrue(room.left)
        self.assertEqual(self.submitted, [])
        self.assertEqual(win.keys, [])

    def test_death_goes_to_the_death_screen_without_play_again(self):
        room = FakeRoom(slot=0, partner_picks=["."])
        g = CoopGame(1, names=("Star", "Bob"))
        real = g.play_round

        def kill_both(get):
            real(get)
            for p in g.players:
                p.dead = True
        g.play_round = kill_both
        with mock.patch.object(ui, "CoopGame", lambda *a, **k: g):
            ui.play_online(OnlineWin(keys(" ") + keys(".")), room, fake_online())
        self.assertEqual(len(self.submitted), 1)
        self.assertIs(self.submitted[0][0], g)
        self.assertFalse(self.submitted[0][1]["again"])
        self.assertTrue(room.left)

    def test_death_screen_is_told_the_partner_from_the_room(self):
        room = FakeRoom(slot=1, partner_picks=["."], names=("Star", "Bob"))
        g = CoopGame(1, names=("Star", "Bob"))
        real = g.play_round

        def kill_both(get):
            real(get)
            for p in g.players:
                p.dead = True
        g.play_round = kill_both
        with mock.patch.object(ui, "CoopGame", lambda *a, **k: g):
            ui.play_online(OnlineWin(keys(" ") + keys(".")), room, fake_online())
        self.assertEqual(self.submitted[0][1]["partner"], "Star")


class DeathScreenOnlineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.object(leaderboard, "CONFIG_PATH", Path(self.tmp.name) / "cfg.json"),
                  mock.patch.object(curses, "color_pair", lambda n: n << 8, create=True)):
            p.start()
            self.addCleanup(p.stop)

    def test_again_false_hides_and_ignores_r(self):
        g = CoopGame(1, names=("Star", "Bob"))
        g.over, g.killed_by = True, "rat"
        win = FakeWin(keys("rq"))
        self.assertFalse(ui.death_screen(win, g, again=False))
        self.assertEqual(win.keys, [])
        self.assertNotIn("descend again", win.screen())

    def test_coop_submit_names_the_partner(self):
        leaderboard.save_config({"name": "Bob", "key": "k" * 64})
        g = CoopGame(1, names=("Star", "Bob"))
        g.over, g.killed_by = True, "rat"
        calls = []
        ui.death_screen(FakeWin(keys("sq")), g, again=False,
                        submit=lambda g, n, d, key: calls.append(
                            leaderboard.build_payload(g, n, d, key)["partner"]) or (True, "ok"))
        self.assertEqual(calls, ["Star"])

    def test_an_explicit_partner_beats_guessing_from_the_account_name(self):
        leaderboard.save_config({"name": "Bob2", "key": "k" * 64})
        g = CoopGame(1, names=("Star", "Bob"))
        g.over, g.killed_by = True, "rat"
        sent = []
        with mock.patch.object(leaderboard, "_post",
                               lambda url, coll, body, opener: sent.append(body) or {}):
            with mock.patch.object(leaderboard, "server_url", lambda: "http://x"):
                ui.death_screen(FakeWin(keys("sq")), g, again=False, partner="Star")
        self.assertEqual(sent[0]["partner"], "Star")
        self.assertEqual(sent[0]["name"], "Bob2")


if __name__ == "__main__":
    unittest.main()
