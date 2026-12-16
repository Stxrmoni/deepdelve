from urllib.parse import quote

from deepdelve.game import Game
from deepdelve.leaderboard import build_payload, submit

from .pbtest import URL, PocketBaseTestCase, request

RUNS = "/api/collections/runs/records"


def payload(**changes):
    g = Game(seed=4)
    g.wait()
    p = build_payload(g, "Tester", None)
    p.update(changes)
    return p


class ServerTests(PocketBaseTestCase):
    def test_public_can_create_pending_run(self):
        status, data = request("POST", RUNS, payload())
        self.assertEqual(status, 200, data)

    def test_public_cannot_create_verified_run(self):
        self.assertEqual(request("POST", RUNS, payload(status="verified"))[0], 400)

    def test_public_cannot_set_stats(self):
        self.assertEqual(request("POST", RUNS, payload(stats={"depth": 99}))[0], 400)

    def test_public_cannot_set_verified_depth_or_reason(self):
        self.assertEqual(request("POST", RUNS, payload(verified_depth=9))[0], 400)
        self.assertEqual(request("POST", RUNS, payload(reason="trust me"))[0], 400)

    def test_bad_name_refused_by_server(self):
        self.assertEqual(request("POST", RUNS, payload(name="two words"))[0], 400)

    def test_public_cannot_list_runs(self):
        self.assertEqual(request("GET", RUNS)[0], 403)

    def test_end_to_end_submit(self):
        g = Game(seed=11)
        g.wait()
        self.assertEqual(submit(g, "Tester", "2026-12-16", url=URL)[0], True)
        status, data = request("GET", RUNS + "?filter=(seed=11)", token=self.token)
        self.assertEqual(status, 200)
        rec = data["items"][0]
        self.assertEqual((rec["status"], rec["actions"], rec["daily_date"]),
                         ("pending", ".", "2026-12-16"))

    def test_end_to_end_with_verifier(self):
        import json
        import tempfile
        from pathlib import Path

        from deepdelve import __version__
        from tools import verify_runs

        from .test_verify import died
        # A hostile first submission: an old version whose code can't be re-played.
        self.assertEqual(request("POST", RUNS, payload(version="0.2.0", name="Old"))[0], 200)
        from deepdelve.leaderboard import claim_name, recover_name
        honest = died()
        status, key, code = claim_name("Honest", url=URL)
        self.assertEqual(status, "ok")
        self.assertTrue(submit(honest, "Honest", None, url=URL, key=key)[0])
        # A finished run whose depth is inflated from 400m to 900m.
        _, cheat_key, _ = claim_name("Cheater", url=URL)
        cheat = build_payload(honest, "Cheater", None, cheat_key)
        cheat["claimed_depth"] += 5
        self.assertEqual(request("POST", RUNS, cheat)[0], 200)
        # Someone else posting under Honest's name.
        _, other_key, _ = claim_name("Impostor", url=URL)
        self.assertTrue(submit(honest, "honest", None, url=URL, key=other_key)[0])
        # Mover claims a name, then recovers it on a "new computer".
        _, old_key, mover_code = claim_name("Mover", url=URL)
        ok, _, new_key = recover_name("mover", mover_code, url=URL)
        self.assertTrue(ok)
        self.assertTrue(submit(honest, "mover", None, url=URL, key=new_key)[0])
        self.assertTrue(submit(honest, "Mover", None, url=URL, key=old_key)[0])

        from .pbtest import ADMIN
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "lb.json"
            env = {"PB_URL": URL, "PB_ADMIN_EMAIL": ADMIN[0], "PB_ADMIN_PASSWORD": ADMIN[1]}
            self.assertEqual(verify_runs.main(["--out", str(out), "--cache", d], env=env), 0)
            names = [r["name"] for r in json.loads(out.read_text())
                     ["versions"][__version__]["all_time"]]
        self.assertIn("Honest", names)
        self.assertNotIn("Cheater", names)
        self.assertEqual(names.count("Honest"), 1)
        self.assertIn("Mover", names)  # shown as claimed, though submitted as "mover"
        _, data = request("GET", RUNS + '?filter=(key!="")', token=self.token)
        self.assertEqual(data["items"], [], "keys are wiped after checking")
        _, data = request("GET", RUNS + "?filter=" + quote('(reason="wrong key")'),
                          token=self.token)
        self.assertEqual(len(data["items"]), 2)  # the impostor, and Mover's old computer
        _, data = request("GET", '/api/collections/recoveries/records', token=self.token)
        self.assertEqual([(r["status"], r["code"]) for r in data["items"]], [("applied", "")])
        _, data = request("GET", RUNS + '?filter=(name="Old")', token=self.token)
        # rejected (its name was never claimed) without stopping the other checks
        self.assertEqual(data["items"][0]["status"], "rejected")
        _, data = request("GET", RUNS + '?filter=(name="Cheater")', token=self.token)
        self.assertEqual((data["items"][0]["status"], data["items"][0]["reason"]),
                         ("rejected", "claim mismatch"))
        _, data = request("GET", RUNS + '?filter=(status="pending")', token=self.token)
        self.assertEqual(data["items"], [])

    def test_coop_run_end_to_end(self):
        import json
        import tempfile
        from pathlib import Path

        from deepdelve import __version__
        from deepdelve.leaderboard import claim_name
        from tools import verify_runs

        from .coopbot import play_bot
        from .pbtest import ADMIN
        g = play_bot(1)
        self.assertTrue(g.dead)
        g.players[1].name = "Buddy"
        _, key, _ = claim_name("Duo", url=URL)
        self.assertTrue(submit(g, "Duo", None, url=URL, key=key)[0])
        env = {"PB_URL": URL, "PB_ADMIN_EMAIL": ADMIN[0], "PB_ADMIN_PASSWORD": ADMIN[1]}
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "lb.json"
            verify_runs.main(["--out", str(out), "--cache", d], env=env)
            board = json.loads(out.read_text())["versions"][__version__]
        self.assertEqual([(r["name"], r["depth"]) for r in board["coop"]["all_time"]],
                         [("Duo + Buddy", g.depth)])
        self.assertNotIn("Duo", [r["name"] for r in board["all_time"]])

    def test_budget_leaves_runs_pending(self):
        import tempfile
        from pathlib import Path

        from tools import verify_runs

        from .pbtest import ADMIN
        g = Game(seed=14)
        g.wait()
        self.assertTrue(submit(g, "Later", None, url=URL)[0])
        env = {"PB_URL": URL, "PB_ADMIN_EMAIL": ADMIN[0], "PB_ADMIN_PASSWORD": ADMIN[1]}
        with tempfile.TemporaryDirectory() as d:
            verify_runs.main(["--out", str(Path(d) / "lb.json"), "--cache", d, "--budget", "0"],
                             env=env)
        _, data = request("GET", RUNS + "?filter=(seed=14)", token=self.token)
        self.assertEqual(data["items"][0]["status"], "pending")

    def test_rate_limit_on_creating_runs(self):
        limits = self.rate_limits  # as the migration left them, before the tests lifted them
        self.assertTrue(limits["enabled"])
        rule = next(r for r in limits["rules"] if r["label"] == "runs:create")
        self.assertEqual((rule["maxRequests"], rule["duration"]), (10, 60))


PLAYERS = "/api/collections/players/records"
RECOVERIES = "/api/collections/recoveries/records"
HASH = "a" * 64


class AccountServerTests(PocketBaseTestCase):
    def test_public_can_claim_a_name(self):
        status, data = request("POST", PLAYERS, {"name": "Claimer", "key_hash": HASH,
                                                 "recovery_hash": HASH})
        self.assertEqual(status, 200, data)

    def test_name_unique_ignoring_case(self):
        self.assertEqual(request("POST", PLAYERS, {"name": "Unique", "key_hash": HASH,
                                                   "recovery_hash": HASH})[0], 200)
        self.assertEqual(request("POST", PLAYERS, {"name": "UNIQUE", "key_hash": HASH,
                                                   "recovery_hash": HASH})[0], 400)

    def test_public_cannot_set_flair(self):
        self.assertEqual(request("POST", PLAYERS, {"name": "Flashy", "key_hash": HASH,
                                                   "recovery_hash": HASH, "flair": "bottomless"})[0], 400)

    def test_public_can_ask_to_equip_but_not_read_or_self_apply(self):
        EQ = "/api/collections/equips/records"
        body = {"name": "Someone", "key": "a" * 64, "flair": "slayer", "status": "pending"}
        self.assertEqual(request("POST", EQ, body)[0], 200)
        self.assertEqual(request("POST", EQ, {**body, "status": "applied"})[0], 400)
        self.assertEqual(request("GET", EQ)[0], 403)

    def test_bad_hash_refused(self):
        self.assertEqual(request("POST", PLAYERS, {"name": "Hashy", "key_hash": "nope",
                                                   "recovery_hash": HASH})[0], 400)

    def test_public_cannot_read_or_change_players(self):
        self.assertEqual(request("GET", PLAYERS)[0], 403)
        _, data = request("POST", PLAYERS, {"name": "Victim", "key_hash": HASH,
                                            "recovery_hash": HASH})
        self.assertIn(request("PATCH", f"{PLAYERS}/{data['id']}", {"key_hash": "b" * 64})[0],
                      (403, 404))

    def test_public_can_ask_for_recovery_but_not_read_them(self):
        status, data = request("POST", RECOVERIES, {"name": "Someone", "code": "ABCD2345EFGH",
                                                    "new_key_hash": HASH, "status": "pending"})
        self.assertEqual(status, 200, data)
        self.assertEqual(request("POST", RECOVERIES, {"name": "Someone", "code": "ABCD2345EFGH",
                                                      "new_key_hash": HASH,
                                                      "status": "applied"})[0], 400)
        self.assertEqual(request("GET", RECOVERIES)[0], 403)

    def test_runs_accept_mode_and_partner(self):
        status, data = request("POST", RUNS, payload(mode="coop", partner="Bob"))
        self.assertEqual(status, 200, data)
        _, rec = request("GET", f"{RUNS}/{data['id']}", token=self.token)
        self.assertEqual((rec["mode"], rec["partner"]), ("coop", "Bob"))

    def test_runs_accept_chained_mode(self):
        status, data = request("POST", RUNS, payload(mode="chained", partner="Bob"))
        self.assertEqual(status, 200, data)

    def test_runs_refuse_bad_mode_or_partner(self):
        self.assertEqual(request("POST", RUNS, payload(mode="trio"))[0], 400)
        self.assertEqual(request("POST", RUNS, payload(mode="coop", partner="two words"))[0], 400)

    def test_runs_without_mode_still_accepted(self):
        # Games that don't send a mode (solo) are fine.
        body = payload()
        body.pop("mode"), body.pop("partner")
        self.assertEqual(request("POST", RUNS, body)[0], 200)

    def test_runs_accept_a_key(self):
        status, data = request("POST", RUNS, payload(key="c" * 64))
        self.assertEqual(status, 200, data)
        _, rec = request("GET", f"{RUNS}/{data['id']}", token=self.token)
        self.assertEqual(rec.get("key"), "c" * 64)

    def test_account_rate_limits(self):
        rules = {r["label"]: r for r in self.rate_limits["rules"]}
        for label in ("players:create", "recoveries:create"):
            self.assertEqual((rules[label]["maxRequests"], rules[label]["duration"]), (5, 60))


ROOMS = "/api/collections/rooms/records"
EVENTS = "/api/collections/room_events/records"


def room(code="ABCD2", **changes):
    r = {"code": code, "seed": 1234, "mode": "coop", "daily_date": "", "host": "Hosty"}
    r.update(changes)
    return r


def event(room_code="ABCD2", **changes):
    e = {"room": room_code, "slot": 0, "kind": "ping", "round": 0, "action": "", "name": ""}
    e.update(changes)
    return e


class RoomServerTests(PocketBaseTestCase):
    def make_room(self, code):
        status, data = request("POST", ROOMS, room(code))
        self.assertEqual(status, 200, data)

    def test_anonymous_can_create_room(self):
        self.make_room("RMAAA")
        self.assertEqual(request("POST", ROOMS, room("RMAAB", mode="chained",
                                                     daily_date="2026-12-16"))[0], 200)

    def test_duplicate_code_refused(self):
        self.make_room("RMDUQ")
        self.assertEqual(request("POST", ROOMS, room("RMDUQ"))[0], 400)

    def test_junk_rooms_refused(self):
        for bad in (room("RMJ01", mode="solo"), room("RMJ02", seed=-1), room("RMJ03", seed="x"),
                    room("RMJ04", host="two words"), room("RMJ05", host=""),
                    room("RMJ06", daily_date="tomorrow"), room("abcde"), room("ABCD"),
                    room("ABCDEF"), room("ABCD0"), room("ABCDI")):
            self.assertEqual(request("POST", ROOMS, bad)[0], 400, bad)

    def test_cannot_list_rooms_without_code(self):
        self.make_room("RMLSY")
        status, data = request("GET", ROOMS)
        self.assertTrue(status == 403 or data.get("items") == [], (status, data))
        status, data = request("GET", ROOMS + "?filter=(code~'RM')")
        self.assertTrue(status == 400 or status == 403 or data.get("items") == [], (status, data))
        self.assertEqual(request("GET", ROOMS + "?code=")[1].get("items", []), [])

    def test_list_with_code_returns_only_that_room(self):
        self.make_room("RMJNE")
        self.make_room("RMTWQ")
        status, data = request("GET", ROOMS + "?code=RMJNE&filter=(code='RMJNE')")
        self.assertEqual(status, 200, data)
        self.assertEqual([r["code"] for r in data["items"]], ["RMJNE"])
        self.assertEqual(data["items"][0]["seed"], 1234)
        # asking for a different code in the filter than in the query finds nothing
        status, data = request("GET", ROOMS + "?code=RMJNE&filter=(code='RMTWQ')")
        self.assertEqual(data.get("items", []), [])
        # no wildcard through the code
        status, data = request("GET", ROOMS + "?code=RM%25")
        self.assertEqual(data.get("items", []), [])

    def test_cannot_view_update_or_delete_rooms(self):
        self.make_room("RMVUX")
        _, data = request("GET", ROOMS + "?code=RMVUX")
        rid = data["items"][0]["id"]
        self.assertIn(request("GET", f"{ROOMS}/{rid}")[0], (403, 404))
        self.assertIn(request("PATCH", f"{ROOMS}/{rid}", {"seed": 5})[0], (403, 404))
        self.assertIn(request("DELETE", f"{ROOMS}/{rid}")[0], (403, 404))

    def test_valid_events_accepted(self):
        self.make_room("EVQK2")
        for e in (event("EVQK2", slot=1, kind="join", name="Guest"),
                  event("EVQK2", kind="pick", round=3, action="h"),
                  event("EVQK2", slot=1, kind="pick", round=3, action="."),
                  event("EVQK2", slot=1, kind="pick", round=4, action="p"),
                  event("EVQK2", kind="ping"),
                  event("EVQK2", slot=1, kind="leave")):
            status, data = request("POST", EVENTS, e)
            self.assertEqual(status, 200, (e, data))

    def test_junk_events_refused(self):
        self.make_room("EVBAX")
        for bad in (event("EVBAX", kind="chat"), event("EVBAX", slot=2), event("EVBAX", slot=-1),
                    event("EVBAX", kind="pick", action="x"), event("EVBAX", kind="pick", action="hh"),
                    event("EVBAX", kind="pick", action=""),
                    event("EVBAX", kind="ping", action="h"),
                    event("EVBAX", kind="join", slot=1, name=""),
                    event("EVBAX", kind="join", slot=1, name="two words"),
                    event("EVBAX", kind="join", slot=1, name="x" * 17),
                    event("EVBAX", round=-1), event("EVBAX", round=10**9),
                    event("lower"), event("TOOLONGROOM"), event("NQROM")):
            self.assertEqual(request("POST", EVENTS, bad)[0], 400, bad)

    def test_second_guest_join_refused(self):
        self.make_room("EVFUX")
        self.assertEqual(request("POST", EVENTS, event("EVFUX", slot=1, kind="join", name="A"))[0], 200)
        self.assertEqual(request("POST", EVENTS, event("EVFUX", slot=1, kind="join", name="B"))[0], 400)

    def test_events_listed_only_by_room(self):
        self.make_room("EVLA3")
        self.make_room("EVLB3")
        request("POST", EVENTS, event("EVLA3", kind="pick", action="j"))
        request("POST", EVENTS, event("EVLB3", kind="pick", action="k"))
        status, data = request("GET", EVENTS)
        self.assertTrue(status == 403 or data.get("items") == [], (status, data))
        status, data = request("GET", EVENTS + "?room=EVLA3&filter=(room='EVLA3')&sort=created")
        self.assertEqual(status, 200, data)
        self.assertEqual([e["action"] for e in data["items"]], ["j"])
        status, data = request("GET", EVENTS + "?room=EVLA3&filter=(room='EVLB3')")
        self.assertEqual(data.get("items", []), [])

    def test_events_cannot_be_changed_or_deleted(self):
        self.make_room("EVUPX")
        _, e = request("POST", EVENTS, event("EVUPX", kind="pick", action="j"))
        self.assertIn(request("PATCH", f"{EVENTS}/{e['id']}", {"action": "k"})[0], (403, 404))
        self.assertIn(request("DELETE", f"{EVENTS}/{e['id']}")[0], (403, 404))
        self.assertIn(request("GET", f"{EVENTS}/{e['id']}")[0], (403, 404))

    def test_room_rate_limits(self):
        rules = {r["label"]: r for r in self.rate_limits["rules"]}
        for label in ("rooms:create", "room_events:create", "room_events:list"):
            self.assertIn(label, rules)
        self.assertGreaterEqual(rules["room_events:list"]["maxRequests"] / rules["room_events:list"]["duration"] * 60, 600)
        self.assertEqual(rules["room_events:list"]["duration"], 60)
        # listing rooms is how a room code is tested: keep guessing slow
        self.assertEqual((rules["rooms:list"]["maxRequests"], rules["rooms:list"]["duration"]), (30, 60))
        self.assertEqual((rules["rooms:create"]["maxRequests"], rules["rooms:create"]["duration"]), (10, 60))

    def test_list_events_the_way_the_client_does(self):
        self.make_room("EVCLX")
        for e in (event("EVCLX", slot=1, kind="join", name="Guest"),
                  event("EVCLX", kind="pick", round=0, action="h"),
                  event("EVCLX", slot=1, kind="pick", round=0, action="j")):
            self.assertEqual(request("POST", EVENTS, e)[0], 200)
        flt = quote("room='EVCLX' && slot=1 && kind='pick' && created>='2000-01-01 00:00:00.000Z'")
        status, data = request("GET", f"{EVENTS}?room=EVCLX&filter={flt}&sort=created&perPage=200")
        self.assertEqual(status, 200, data)
        self.assertEqual([e["action"] for e in data["items"]], ["j"])
        status, data = request("GET", f"{EVENTS}?room=EVCLX&sort=created&perPage=200&filter="
                               + quote("room='EVCLX'"))
        self.assertEqual([e["kind"] for e in data["items"]], ["join", "pick", "pick"])
