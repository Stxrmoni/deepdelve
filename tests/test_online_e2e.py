"""End to end: the real online client against a real PocketBase with all migrations."""

import random
import threading
import time
import unittest

from deepdelve import online
from deepdelve.chained import ChainedGame
from deepdelve.coop import CoopGame

from .pbtest import URL, PocketBaseTestCase, request

GAMES = {"coop": CoopGame, "chained": ChainedGame}
MOVES = "hjklyubn"


def fast_sleep(_):
    time.sleep(0.02)


def state(g):
    return (g.actions, g.depth, g.turns, g.hp if hasattr(g, "hp") else None,
            [(p.x, p.y, p.hp, p.dead) for p in g.players])


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class OnlineE2ETests(PocketBaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Lift every rate limit: two clients polling fast would otherwise be throttled.
        rules = [dict(r, maxRequests=100000) for r in cls.rate_limits["rules"]]
        status, data = request("PATCH", "/api/settings",
                               {"rateLimits": {"enabled": True, "rules": rules}}, token=cls.token)
        assert status == 200, data

    def make(self, mode="coop", daily=None):
        host = online.create_room("Hosty", mode, daily, url=URL, sleep=fast_sleep)
        out = {}
        t = threading.Thread(target=lambda: out.update(name=host.wait_for_guest()))
        t.start()
        guest = online.join_room(host.code.lower(), "Guesty", url=URL, sleep=fast_sleep)
        t.join(10)
        self.assertEqual(out.get("name"), "Guesty")
        return host, guest

    def play(self, room, errors, results, rounds=30):
        try:
            g = GAMES[room.mode](room.seed, daily_date=room.daily_date,
                                 names=tuple(room.names))
            for r in range(rounds):
                if g.dead:
                    break
                alive = [not p.dead for p in g.players]
                chosen = {}
                for i in (0, 1):
                    if not alive[i]:
                        continue
                    if i == room.slot:
                        order = list(MOVES + ".")
                        random.Random(f"{room.seed}-{r}-{i}").shuffle(order)
                        pick = next((c for c in order
                                     if g.refusal_after(i, c, chosen) is None), ".")
                        chosen[i] = pick
                        room.send_pick(r, pick)
                    else:
                        chosen[i] = room.wait_pick(r)
                g.play_round(lambda i: chosen[i])
            results[room.slot] = state(g)
        except BaseException as e:  # reported by the main thread
            errors.append(e)

    def run_pair(self, mode):
        host, guest = self.make(mode)
        self.assertEqual((host.slot, guest.slot, guest.mode, guest.seed, guest.names),
                         (0, 1, mode, host.seed, ["Hosty", "Guesty"]))
        errors, results = [], {}
        ts = [threading.Thread(target=self.play, args=(r, errors, results)) for r in (host, guest)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(18)
        self.assertFalse(any(t.is_alive() for t in ts), "players hung")
        self.assertEqual(errors, [])
        self.assertEqual(results[0], results[1])
        self.assertGreater(len(results[0][0]), 30)  # real play happened

    def test_coop_30_rounds_identical(self):
        self.run_pair("coop")

    def test_chained_30_rounds_identical(self):
        self.run_pair("chained")

    def test_daily_room_uses_daily_seed(self):
        host, guest = self.make("coop", "2026-12-16")
        from datetime import date
        from deepdelve.runlog import daily_seed
        self.assertEqual(host.seed, daily_seed(date(2026, 12, 16)))
        self.assertEqual((guest.seed, guest.daily_date), (host.seed, "2026-12-16"))

    def test_host_leaves(self):
        host, guest = self.make()
        host.leave()
        with self.assertRaises(online.PartnerLeft) as cm:
            guest.wait_pick(0)
        self.assertEqual(str(cm.exception), "Your partner left. Run ended.")

    def test_guest_leaves(self):
        host, guest = self.make()
        guest.send_pick(0, "h")
        self.assertEqual(host.wait_pick(0), "h")
        guest.leave()
        with self.assertRaises(online.PartnerLeft) as cm:
            host.wait_pick(1)
        self.assertEqual(str(cm.exception), "Your partner left. Run ended.")

    def test_full_room_and_bad_code(self):
        host, guest = self.make()
        with self.assertRaises(online.RoomError) as cm:
            online.join_room(host.code, "Third", url=URL, sleep=fast_sleep)
        self.assertEqual(str(cm.exception), "That room is full.")
        with self.assertRaises(online.RoomError) as cm:
            online.join_room("ZZZZ9", "Third", url=URL, sleep=fast_sleep)
        self.assertEqual(str(cm.exception), "No room with that code.")
        with self.assertRaises(online.RoomError) as cm:
            online.join_room("abc", "Third", url=URL)
        self.assertEqual(str(cm.exception), "No room with that code.")
        # the pair is undisturbed by the knock
        guest.send_pick(0, "j")
        self.assertEqual(host.wait_pick(0), "j")

    def test_partner_silence_times_out(self):
        clock = FakeClock()
        host = online.create_room("Hosty", "coop", url=URL, clock=clock, sleep=clock.sleep)
        guest = online.join_room(host.code, "Guesty", url=URL)
        self.assertEqual(host.wait_for_guest(), "Guesty")
        start = clock()
        with self.assertRaises(online.PartnerLeft) as cm:
            host.wait_pick(0)
        self.assertEqual(str(cm.exception), "Your partner left. Run ended.")
        self.assertGreaterEqual(clock() - start, online.PARTNER_TIMEOUT)
        self.assertLess(clock() - start, online.PARTNER_TIMEOUT + 15)

    def test_partner_pings_keep_waiting_alive(self):
        clock = FakeClock()
        host = online.create_room("Hosty", "coop", url=URL, clock=clock, sleep=clock.sleep)
        guest = online.join_room(host.code, "Guesty", url=URL, clock=clock, sleep=clock.sleep)
        host.wait_for_guest()
        calls = []

        def tick():
            calls.append(1)
            if len(calls) == 90:  # 90 fake seconds in, the guest finally picks
                guest.send_pick(0, "l")
            guest.ping()
            return True

        self.assertEqual(host.wait_pick(0, tick=tick), "l")
        self.assertGreaterEqual(len(calls), 90)

    def test_codes_cannot_be_enumerated(self):
        host, _ = self.make()
        for path in ("/api/collections/rooms/records",
                     "/api/collections/rooms/records?perPage=500",
                     "/api/collections/rooms/records?filter=" + "(code~'')",
                     "/api/collections/room_events/records"):
            status, data = request("GET", path)
            self.assertTrue(status in (400, 403) or data.get("items") == [], (path, status, data))


if __name__ == "__main__":
    unittest.main()
