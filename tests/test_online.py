import io
import json
import re
import unittest
import urllib.error
import urllib.parse
from datetime import date

from deepdelve import online
from deepdelve.chained import ChainedGame
from deepdelve.coop import CoopGame
from deepdelve.online import PartnerLeft, RoomError, create_room, join_room
from deepdelve.runlog import daily_seed

URL = "http://pb.test"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class FakePocketBase:
    """Just enough PocketBase: rooms and room_events, the list rules, `created` order."""

    def __init__(self, clock):
        self.clock = clock
        self.rooms, self.events = [], []
        self.n = 0
        self.down = 0          # next N requests fail with no connection
        self.requests = []

    def _created(self):
        self.n += 1
        return "2026-12-16 10:%02d:%02d.%03dZ" % (self.n // 60000, self.n // 1000 % 60, self.n % 1000)

    def __call__(self, req, timeout=None):
        self.requests.append((req.get_method(), req.full_url))
        if self.down:
            self.down -= 1
            raise urllib.error.URLError("offline")
        u = urllib.parse.urlsplit(req.full_url)
        coll = re.fullmatch(r"/api/collections/(\w+)/records", u.path).group(1)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if req.get_method() == "POST":
            body = json.loads(req.data)
            return self._create(coll, body)
        return self._list(coll, q)

    def _http(self, code):
        return urllib.error.HTTPError(URL, code, "x", {}, io.BytesIO(b"{}"))

    def _create(self, coll, b):
        rec = dict(b, id="r%d" % (len(self.rooms) + len(self.events) + 1), created=self._created())
        if coll == "rooms":
            if not re.fullmatch(r"[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{5}", b["code"]) or \
                    b["mode"] not in ("coop", "chained") or \
                    any(r["code"] == b["code"] for r in self.rooms):
                raise self._http(400)
            self.rooms.append(rec)
        else:
            if b["kind"] not in ("join", "pick", "ping", "leave") or b["slot"] not in (0, 1) \
                    or b["round"] < 0 or not re.fullmatch(r"[hjklyubn.p]?", b["action"]):
                raise self._http(400)
            self.events.append(rec)
        return _Resp(json.dumps(rec).encode())

    def _list(self, coll, q):
        if coll == "rooms":
            rows = [r for r in self.rooms if r["code"] == q.get("code")]
        else:
            rows = [e for e in self.events if e["room"] == q.get("room")]
        for clause in q.get("filter", "").strip("()").split("&&"):
            m = re.fullmatch(r"\s*(\w+)\s*(>=|=)\s*('([^']*)'|\d+)\s*", clause)
            f, op, raw, s = m.groups()
            val = s if s is not None else int(raw)
            rows = [r for r in rows if (r[f] >= val if op == ">=" else r[f] == val)]
        rows.sort(key=lambda r: r["created"])
        return _Resp(json.dumps({"items": rows[:int(q.get("perPage", 30))]}).encode())


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.pb = FakePocketBase(self.clock)

    def kw(self):
        return dict(url=URL, opener=self.pb, clock=self.clock, sleep=self.clock.sleep)

    def host(self, **extra):
        return create_room("Star", "coop", **self.kw(), **extra)

    def pair(self, mode="coop", daily_date=None):
        h = create_room("Star", mode, daily_date, **self.kw())
        g = join_room(h.code, "Bob", **self.kw())
        self.assertEqual(h.wait_for_guest(), "Bob")
        return h, g


class SetupTests(Base):
    def test_create_room(self):
        h = self.host()
        self.assertEqual(len(h.code), 5)
        self.assertTrue(set(h.code) <= set(online.CODE_ALPHABET))
        self.assertEqual((h.slot, h.mode, h.names, h.daily_date), (0, "coop", ["Star", ""], None))
        self.assertEqual(self.pb.rooms[0]["seed"], h.seed)
        self.assertIn(h.seed, range(2**32))

    def test_join_copies_the_room_and_host_learns_the_guest(self):
        h = self.host()
        g = join_room(h.code.lower(), "Bob", **self.kw())
        self.assertEqual((g.slot, g.seed, g.mode, g.names), (1, h.seed, "coop", ["Star", "Bob"]))
        self.assertEqual(h.wait_for_guest(), "Bob")
        self.assertEqual(h.names, ["Star", "Bob"])

    def test_bad_and_unknown_codes(self):
        for code in ("ZZZZZ", "", "AB", "00000", "ABCDEFG"):
            with self.assertRaises(RoomError) as cm:
                join_room(code, "Bob", **self.kw())
            self.assertEqual(str(cm.exception), "No room with that code.")

    def test_third_person_gets_room_is_full(self):
        h, g = self.pair()
        with self.assertRaises(RoomError) as cm:
            join_room(h.code, "Cy", **self.kw())
        self.assertEqual(str(cm.exception), "That room is full.")

    def test_two_joins_at_once_only_the_first_stays(self):
        h = self.host()
        # Cy's join lands between Bob's check and Bob's post.
        real = self.pb._create
        injected = []

        def create(coll, b):
            if coll == "room_events" and b["name"] == "Bob" and not injected:
                injected.append(real("room_events", dict(b, name="Cy")))
            return real(coll, b)
        self.pb._create = create
        with self.assertRaises(RoomError):
            join_room(h.code, "Bob", **self.kw())
        self.assertEqual(h.wait_for_guest(), "Cy")

    def test_host_ignores_a_second_join(self):
        h, g = self.pair()
        self.pb._create("room_events", dict(room=h.code, slot=1, kind="join", round=0,
                                            action="", name="Mallory"))
        g.send_pick(0, "k")
        self.assertEqual(h.wait_pick(0), "k")
        self.assertEqual(h.names[1], "Bob")
        self.assertEqual(h._join_id, self.pb.events[0]["id"])

    def test_names_are_validated(self):
        with self.assertRaises(RoomError):
            create_room("bad name!", "coop", **self.kw())
        h = self.host()
        with self.assertRaises(RoomError):
            join_room(h.code, "x" * 40, **self.kw())

    def test_codes_are_listed_only_with_the_query(self):
        self.host()
        join_room(self.pb.rooms[0]["code"], "Bob", **self.kw())
        lists = [u for m, u in self.pb.requests if m == "GET"]
        self.assertTrue(lists)
        for u in lists:
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)
            self.assertTrue("code" in q or "room" in q, u)

    def test_server_down_is_a_room_error(self):
        self.pb.down = 99
        with self.assertRaises(RoomError):
            create_room("Star", "coop", **self.kw())
        with self.assertRaises(RoomError):
            join_room("ABCDE", "Bob", **self.kw())

    def test_no_server_configured(self):
        with self.assertRaises(RoomError):
            create_room("Star", "coop", url="", opener=self.pb)

    def test_daily_room_uses_the_daily_seed(self):
        h, g = self.pair(daily_date="2026-12-16")
        want = daily_seed(date(2026, 12, 16))
        self.assertEqual((h.seed, g.seed), (want, want))
        self.assertEqual((h.daily_date, g.daily_date), ("2026-12-16", "2026-12-16"))
        self.assertEqual(self.pb.rooms[0]["daily_date"], "2026-12-16")

    def test_plain_room_has_no_daily_date(self):
        h, g = self.pair()
        self.assertIsNone(g.daily_date)


class WaitForGuestTests(Base):
    def test_tick_called_each_second_and_can_cancel(self):
        h = self.host()
        ticks = []

        def tick():
            ticks.append(self.clock.now)
            return len(ticks) < 4
        with self.assertRaises(PartnerLeft):
            h.wait_for_guest(tick)
        self.assertEqual(len(ticks), 4)
        self.assertEqual([b - a for a, b in zip(ticks, ticks[1:])], [1.0] * 3)

    def test_host_pings_while_waiting(self):
        h = self.host()
        n = []
        with self.assertRaises(PartnerLeft):
            h.wait_for_guest(lambda: (n.append(1), len(n) < 25)[1])
        self.assertGreaterEqual(sum(e["kind"] == "ping" for e in self.pb.events), 2)

    def test_waiting_survives_network_blips_but_not_a_long_outage(self):
        h = self.host()
        self.pb.down = 5
        n = []

        def tick():
            n.append(1)
            if len(n) == 8:
                join_room(h.code, "Bob", **self.kw())
            return True
        self.assertEqual(h.wait_for_guest(tick), "Bob")
        h2 = self.host()
        self.pb.down = 10**6
        with self.assertRaises(RoomError):
            h2.wait_for_guest()


class PickTests(Base):
    def test_exchange_in_order_with_round_numbers(self):
        h, g = self.pair()
        h.send_pick(0, "h")
        self.assertEqual(g.wait_pick(0), "h")
        g.send_pick(0, "j")
        self.assertEqual(h.wait_pick(0), "j")
        h.send_pick(1, "p")
        self.assertEqual(g.wait_pick(1), "p")
        picks = [(e["slot"], e["round"], e["action"]) for e in self.pb.events if e["kind"] == "pick"]
        self.assertEqual(picks, [(0, 0, "h"), (1, 0, "j"), (0, 1, "p")])

    def test_own_picks_are_not_returned(self):
        h, g = self.pair()
        h.send_pick(0, "h")
        g.send_pick(0, "k")
        self.assertEqual(h.wait_pick(0), "k")
        self.assertEqual(g.wait_pick(0), "h")

    def test_old_and_duplicate_events_are_ignored(self):
        h, g = self.pair()
        h.send_pick(0, "h")
        h.send_pick(0, "l")  # a retry that disagrees: the first stands
        h.send_pick(1, "y")
        self.assertEqual(g.wait_pick(1), "y")
        self.assertEqual(g.wait_pick(0), "h")
        self.assertEqual(g.wait_pick(0), "h")

    def test_junk_events_from_the_partner_are_ignored(self):
        h, g = self.pair()
        for action in ("", "zz", "x"):
            self.pb.events.append(dict(room=h.code, slot=0, kind="pick", round=3, action=action,
                                       id="junk" + action, created=self.pb._created(), name=""))
        h.send_pick(3, "n")
        self.assertEqual(g.wait_pick(3), "n")

    def test_send_pick_rejects_junk(self):
        h, g = self.pair()
        for bad in ("", "z", "hh", None):
            with self.assertRaises(ValueError):
                h.send_pick(0, bad)

    def test_wait_blocks_with_polling_then_returns(self):
        h, g = self.pair()
        start = self.clock.now
        calls = []

        def tick():
            calls.append(1)
            if len(calls) == 3:
                h.send_pick(0, "u")
            return True
        self.assertEqual(g.wait_pick(0, tick), "u")
        self.assertEqual(self.clock.now - start, 3.0)

    def test_tick_false_cancels(self):
        h, g = self.pair()
        with self.assertRaises(PartnerLeft):
            g.wait_pick(0, lambda: False)

    def test_ping_every_ten_seconds_while_waiting(self):
        h, g = self.pair()
        n = []
        with self.assertRaises(PartnerLeft):
            g.wait_pick(0, lambda: (n.append(1), len(n) < 35)[1])
        pings = [e for e in self.pb.events if e["kind"] == "ping" and e["slot"] == 1]
        self.assertTrue(2 <= len(pings) <= 4, len(pings))

    def test_ping_is_throttled_and_never_raises(self):
        h, g = self.pair()
        before = len(self.pb.events)
        for _ in range(5):
            h.ping()
        self.assertEqual(len(self.pb.events), before)
        self.clock.now += 11
        h.ping()
        self.assertEqual(len(self.pb.events), before + 1)
        self.clock.now += 11
        self.pb.down = 9
        h.ping()


class LeaveTests(Base):
    def test_partner_leave_event(self):
        h, g = self.pair()
        g.leave()
        with self.assertRaises(PartnerLeft) as cm:
            h.wait_pick(0)
        self.assertEqual(str(cm.exception), "Your partner left. Run ended.")
        with self.assertRaises(PartnerLeft):  # and it stays that way
            h.wait_pick(1)

    def test_pings_keep_a_partner_alive_beyond_sixty_seconds(self):
        h, g = self.pair()
        n = []

        def tick():
            n.append(1)
            g.ping()  # the guest is thinking, but pinging
            if len(n) == 150:
                g.send_pick(0, "k")
            return True
        self.assertEqual(h.wait_pick(0, tick), "k")
        self.assertGreater(self.clock.now - 1000, 100)

    def test_silent_partner_times_out_after_sixty_seconds(self):
        h, g = self.pair()
        start = self.clock.now
        with self.assertRaises(PartnerLeft) as cm:
            g.wait_pick(0)
        self.assertEqual(str(cm.exception), "Your partner left. Run ended.")
        self.assertTrue(60 <= self.clock.now - start <= 62, self.clock.now - start)

    def test_any_event_resets_the_timeout(self):
        h, g = self.pair()
        h.send_pick(5, "h")  # not the round g waits for, but it is a sign of life
        n = []

        def tick():
            n.append(1)
            if len(n) == 50:
                h.send_pick(6, "j")
            return True
        with self.assertRaises(PartnerLeft):
            g.wait_pick(0, tick)
        self.assertGreater(self.clock.now - 1000, 105)

    def test_network_errors_are_retried_inside_the_window(self):
        h, g = self.pair()
        h.send_pick(0, "h")
        self.pb.down = 20
        self.assertEqual(g.wait_pick(0), "h")
        self.assertEqual(self.pb.down, 0)

    def test_network_down_for_good_is_partner_left_connection_lost(self):
        h, g = self.pair()
        self.pb.down = 10**6
        start = self.clock.now
        with self.assertRaises(PartnerLeft) as cm:
            g.wait_pick(0)
        self.assertEqual(str(cm.exception), "Connection lost. Run ended.")
        self.assertTrue(60 <= self.clock.now - start <= 62)

    def test_send_pick_retries_then_gives_up(self):
        h, g = self.pair()
        self.pb.down = 3
        h.send_pick(0, "h")
        self.assertEqual(g.wait_pick(0), "h")
        self.pb.down = 10**6
        with self.assertRaises(PartnerLeft):
            h.send_pick(1, "h")

    def test_leave_never_raises(self):
        h, g = self.pair()
        self.pb.down = 10**6
        g.leave()
        h.leave()

    def test_server_errors_are_treated_like_network_errors(self):
        h, g = self.pair()
        h.send_pick(0, "h")
        calls = []
        real = self.pb._list

        def flaky(coll, q):
            calls.append(1)
            if len(calls) < 4:
                raise self.pb._http(503)
            return real(coll, q)
        self.pb._list = flaky
        self.assertEqual(g.wait_pick(0), "h")


class CheckTests(Base):
    def test_check_raises_when_the_partner_left_even_with_nothing_awaited(self):
        h, g = self.pair()
        g.leave()
        with self.assertRaises(PartnerLeft) as cm:
            h.check()
        self.assertEqual(str(cm.exception), "Your partner left. Run ended.")

    def test_check_is_quiet_while_the_partner_pings_and_raises_when_silent(self):
        h, g = self.pair()
        for _ in range(10):
            self.clock.sleep(10)
            g.ping()
            h.check()
        self.clock.sleep(61)
        with self.assertRaises(PartnerLeft):
            h.check()

    def test_a_failed_poll_right_after_a_long_think_does_not_end_the_run(self):
        h, g = self.pair()
        for _ in range(7):  # 70 s of thinking; the guest keeps pinging, the host isn't polling
            self.clock.sleep(10)
            g.ping()
        g.send_pick(0, "k")
        h._sent = self.clock.now  # no ping of our own: the one failure hits the first poll
        self.pb.down = 1
        self.assertEqual(h.wait_pick(0), "k")


class JoinRobustnessTests(Base):
    def test_a_slot0_join_record_does_not_make_the_room_full(self):
        h = self.host()
        self.pb._create("room_events", dict(room=h.code, slot=0, kind="join", round=0,
                                            action="", name="Odd"))
        g = join_room(h.code, "Bob", **self.kw())
        self.assertEqual(g.slot, 1)

    def test_retry_after_a_lost_reply_continues_as_the_same_guest(self):
        h = self.host()
        join_room(h.code, "Bob", **self.kw())
        g = join_room(h.code, "Bob", **self.kw())
        self.assertEqual((g.slot, g.names), (1, ["Star", "Bob"]))
        self.assertEqual(len([e for e in self.pb.events if e["kind"] == "join"]), 1)
        self.assertEqual(h.wait_for_guest(), "Bob")

    def test_a_400_from_the_join_post_means_the_room_is_full(self):
        h = self.host()
        real = self.pb._create

        def create(coll, b):
            if coll == "room_events" and b["kind"] == "join":
                raise self.pb._http(400)
            return real(coll, b)
        self.pb._create = create
        with self.assertRaises(RoomError) as cm:
            join_room(h.code, "Bob", **self.kw())
        self.assertEqual(str(cm.exception), "That room is full.")

    def test_a_room_the_host_already_left_is_closed(self):
        h = self.host()
        h.leave()
        with self.assertRaises(RoomError) as cm:
            join_room(h.code, "Bob", **self.kw())
        self.assertEqual(str(cm.exception), "That room is closed.")

    def test_guest_name_must_differ_from_the_hosts_ignoring_case(self):
        h = self.host()
        for name in ("Star", "STAR", "star"):
            with self.assertRaises(RoomError) as cm:
                join_room(h.code, name, **self.kw())
            self.assertEqual(str(cm.exception), "Pick a different name from the host.")

    def test_daily_room_with_the_wrong_seed_is_not_valid(self):
        h = self.host(daily_date="2026-12-16")
        self.pb.rooms[0]["seed"] = h.seed + 1
        with self.assertRaises(RoomError) as cm:
            join_room(h.code, "Bob", **self.kw())
        self.assertEqual(str(cm.exception), "That room is not valid.")

    def test_daily_room_with_a_bad_date_is_not_valid(self):
        h = self.host(daily_date="2026-12-16")
        self.pb.rooms[0]["daily_date"] = "nonsense"
        with self.assertRaises(RoomError) as cm:
            join_room(h.code, "Bob", **self.kw())
        self.assertEqual(str(cm.exception), "That room is not valid.")


# ------------------------------------------------------------- lockstep play

def snapshot(game):
    state = [game.actions, game.depth, game.turns, game.keys, game.kills, game.dead,
             game.seed, game.mode]
    state += [(p.x, p.y, p.hp, p.max_hp, p.dead, p.potions) for p in game.players]
    if hasattr(game, "hp"):
        state += [game.hp, game.potions]
    return state


def choose(game, i, r, chosen):
    """A deterministic policy that wanders and sometimes drinks or waits."""
    keys = "hjklyubn"
    order = keys[(r * 3 + i * 5) % 8:] + keys[:(r * 3 + i * 5) % 8]
    for c in ("p",) * (r % 7 == 6) + tuple(order):
        if game.refusal_after(i, c, chosen) is None:
            return c
    return "."


def lockstep(testcase, mode, rounds=40):
    cls = {"coop": CoopGame, "chained": ChainedGame}[mode]
    h, g = testcase.pair(mode)
    gh = cls(h.seed, names=tuple(h.names))
    gg = cls(g.seed, names=tuple(g.names))
    played = 0
    for r in range(rounds):
        if gh.dead:
            break
        chosen_h, chosen_g = {}, {}
        if not gh.players[0].dead:
            pick = choose(gh, 0, r, {})
            h.send_pick(r, pick)
            chosen_h[0] = pick
            chosen_g[0] = g.wait_pick(r)
        if not gg.players[1].dead:
            pick = choose(gg, 1, r, chosen_g)
            g.send_pick(r, pick)
            chosen_g[1] = pick
            chosen_h[1] = h.wait_pick(r)
        gh.play_round(lambda i: chosen_h[i])
        gg.play_round(lambda i: chosen_g[i])
        testcase.assertEqual(snapshot(gh), snapshot(gg))
        played += 1
    return gh, gg, played


class LockstepTests(Base):
    def test_coop_games_stay_identical(self):
        gh, gg, played = lockstep(self, "coop")
        self.assertEqual(played, 40)
        self.assertEqual(len(gh.actions), len(gg.actions))
        self.assertTrue(gh.actions)

    def test_chained_games_stay_identical(self):
        gh, gg, played = lockstep(self, "chained")
        self.assertEqual(played, 40)
        self.assertEqual(gh.actions, gg.actions)

    def test_refusal_after_conflict_is_decided_by_the_guest_with_the_hosts_pick(self):
        h, g = self.pair()
        gh = CoopGame(h.seed, names=tuple(h.names))
        gg = CoopGame(g.seed, names=tuple(g.names))
        a, b = gg.players
        # put the guest next to a free tile the host is about to walk onto
        for game in (gh, gg):
            y = game.level.start[1]
            x0 = game.level.start[0]
            for x in range(x0 - 2, x0 + 8):
                game.level.tiles[y][x] = "."
            game.monsters, game.items = [], {}
            game.players[0].x, game.players[0].y = x0, y
            game.players[1].x, game.players[1].y = x0 + 2, y
        h.send_pick(0, "l")
        pick0 = g.wait_pick(0)
        self.assertEqual(pick0, "l")
        self.assertIsNotNone(gg.refusal_after(1, "h", {0: pick0}))  # re-ask, don't consume
        self.assertEqual(gg.actions, "")


if __name__ == "__main__":
    unittest.main()
