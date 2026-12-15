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
        honest = died()
        self.assertTrue(submit(honest, "Honest", None, url=URL)[0])
        # A finished run whose depth is inflated from 400m to 900m.
        cheat = build_payload(honest, "Cheater", None)
        cheat["claimed_depth"] += 5
        self.assertEqual(request("POST", RUNS, cheat)[0], 200)

        from .pbtest import ADMIN
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "lb.json"
            env = {"PB_URL": URL, "PB_ADMIN_EMAIL": ADMIN[0], "PB_ADMIN_PASSWORD": ADMIN[1]}
            self.assertEqual(verify_runs.main(["--out", str(out), "--cache", d], env=env), 0)
            names = [r["name"] for r in json.loads(out.read_text())
                     ["versions"][__version__]["all_time"]]
        self.assertIn("Honest", names)
        self.assertNotIn("Cheater", names)
        _, data = request("GET", RUNS + '?filter=(name="Old")', token=self.token)
        self.assertEqual(data["items"][0]["reason"], "unknown version")
        _, data = request("GET", RUNS + '?filter=(name="Cheater")', token=self.token)
        self.assertEqual((data["items"][0]["status"], data["items"][0]["reason"]),
                         ("rejected", "claim mismatch"))
        _, data = request("GET", RUNS + '?filter=(status="pending")', token=self.token)
        self.assertEqual(data["items"], [])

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
