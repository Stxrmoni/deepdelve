import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from deepdelve import __version__, leaderboard
from deepdelve.game import Game
from deepdelve.leaderboard import (build_payload, load_config, save_config, server_url, submit,
                                   valid_name)


def played_game():
    g = Game(seed=9)
    for _ in range(5):
        g.wait()
    return g


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class NameTests(unittest.TestCase):
    def test_valid_name(self):
        for ok in ["Starmoney", "a", "x_y-1", "A" * 16]:
            self.assertTrue(valid_name(ok), ok)
        for bad in ["", "A" * 17, "two words", "émile", "😀", "admin", "ADMIN", "xAdminx"]:
            self.assertFalse(valid_name(bad), bad)


class PayloadTests(unittest.TestCase):
    def test_payload_fields(self):
        g = played_game()
        p = build_payload(g, "Tester", None)
        self.assertEqual(set(p), {"name", "seed", "daily_date", "actions", "claimed_depth",
                                  "claimed_turns", "version", "status", "key", "mode",
                                  "partner"})
        self.assertEqual(p["status"], "pending")
        self.assertEqual(p["daily_date"], "")
        self.assertEqual((p["seed"], p["actions"], p["claimed_depth"], p["claimed_turns"]),
                         (9, ".....", 0, 5))
        self.assertEqual(p["version"], __version__)

    def test_payload_solo_mode(self):
        p = build_payload(played_game(), "T", None)
        self.assertEqual((p["mode"], p["partner"]), ("solo", ""))

    def test_payload_coop_mode_names_the_partner(self):
        from deepdelve.coop import CoopGame
        g = CoopGame(9, names=("Star", "Bob"))
        p = build_payload(g, "Star", None)
        self.assertEqual((p["mode"], p["partner"], p["claimed_turns"]), ("coop", "Bob", 0))

    def test_partner_is_whoever_is_not_the_account(self):
        from deepdelve.coop import CoopGame
        for names, account, partner in [(("Star", "Bob"), "Star", "Bob"),
                                        (("Bob", "Star"), "Star", "Bob"),
                                        (("Bob", "Cy"), "Star", "Cy"),
                                        (("star", "Bob"), "Star", "Bob")]:
            p = build_payload(CoopGame(9, names=names), account, None)
            self.assertEqual(p["partner"], partner, names)

    def test_payload_chained_mode_names_the_partner(self):
        from deepdelve.chained import ChainedGame
        p = build_payload(ChainedGame(9, names=("Bob", "Star")), "Star", None)
        self.assertEqual((p["mode"], p["partner"]), ("chained", "Bob"))

    def test_payload_daily_date(self):
        self.assertEqual(build_payload(played_game(), "T", "2026-12-16")["daily_date"], "2026-12-16")


class SubmitTests(unittest.TestCase):
    def test_submit_disabled_without_server(self):
        opener = mock.Mock()
        self.assertEqual(submit(played_game(), "T", None, url="", opener=opener),
                         (False, "Leaderboard isn't set up yet."))
        opener.assert_not_called()

    def test_submit_offline(self):
        def opener(req, timeout):
            raise urllib.error.URLError("no route")
        self.assertEqual(submit(played_game(), "T", None, url="http://x", opener=opener),
                         (False, "Couldn't reach the leaderboard. Check your internet."))

    def test_submit_timeout(self):
        def opener(req, timeout):
            raise TimeoutError()
        self.assertEqual(submit(played_game(), "T", None, url="http://x", opener=opener)[0], False)

    def test_submit_bad_server_address_does_not_crash(self):
        for url in ["foo", "http://bad host", "ftp:/x"]:
            self.assertEqual(submit(played_game(), "T", None, url=url)[0], False, url)

    def test_submit_http_error(self):
        def opener(req, timeout):
            raise urllib.error.HTTPError("http://x", 400, "Bad Request", {}, None)
        self.assertEqual(submit(played_game(), "T", None, url="http://x", opener=opener),
                         (False, "The leaderboard refused this run."))

    def test_submit_ok_posts_json(self):
        seen = {}

        def opener(req, timeout):
            seen.update(url=req.full_url, method=req.get_method(), timeout=timeout,
                        body=json.loads(req.data), ctype=req.get_header("Content-type"))
            return FakeResponse(b"{}")

        result = submit(played_game(), "Tester", None, url="http://host:8091/", opener=opener)
        self.assertEqual(result, (True, "Submitted! It'll show up once it's verified."))
        self.assertEqual(seen["url"], "http://host:8091/api/collections/runs/records")
        self.assertEqual((seen["method"], seen["timeout"], seen["ctype"]), ("POST", 5, "application/json"))
        self.assertEqual(seen["body"]["name"], "Tester")

    def test_too_long_run_not_sent(self):
        g = played_game()
        g.actions = "." * 200_001
        opener = mock.Mock()
        self.assertEqual(submit(g, "T", None, url="http://x", opener=opener),
                         (False, "This run is too long to submit."))
        opener.assert_not_called()

    def test_server_url_from_env(self):
        with mock.patch.dict(os.environ, {"DEEPDELVE_SERVER": "http://env:1"}):
            self.assertEqual(server_url(), "http://env:1")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(server_url(), leaderboard.DEFAULT_SERVER)


class ConfigTests(unittest.TestCase):
    @unittest.skipIf(os.name != "posix", "file modes are POSIX-only")
    def test_existing_config_becomes_private(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "cfg.json"
            path.write_text("{}")
            path.chmod(0o644)
            save_config({"name": "Star", "key": "k" * 64}, path)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_config_roundtrip_and_corrupt_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "cfg.json"
            self.assertEqual(load_config(path), {})
            save_config({"name": "Starmoney"}, path)
            self.assertEqual(load_config(path), {"name": "Starmoney"})
            path.write_text("{not json")
            self.assertEqual(load_config(path), {})




class AccountTests(unittest.TestCase):
    def capture(self, status=200):
        seen = []

        def opener(req, timeout):
            seen.append((req.full_url, json.loads(req.data)))
            if status != 200:
                raise urllib.error.HTTPError(req.full_url, status, "x", {}, None)
            return FakeResponse(b"{}")
        return seen, opener

    def test_new_key_and_code_shapes(self):
        self.assertRegex(leaderboard.new_key(), r"^[0-9a-f]{64}$")
        code = leaderboard.new_recovery_code()
        self.assertRegex(code, r"^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{4}(-[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{4}){2}$")
        self.assertNotEqual(leaderboard.new_key(), leaderboard.new_key())

    def test_normalise_code(self):
        self.assertEqual(leaderboard.normalise_code(" abcd-2345 efgh "), "ABCD2345EFGH")

    def test_recovery_hash_depends_on_name_case_insensitively(self):
        h = leaderboard.recovery_hash("ABCD-2345-EFGH", "Star")
        self.assertEqual(h, leaderboard.recovery_hash("abcd2345efgh", "STAR"))
        self.assertNotEqual(h, leaderboard.recovery_hash("ABCD-2345-EFGH", "Other"))
        self.assertRegex(h, r"^[0-9a-f]{64}$")

    def test_claim_sends_only_hashes(self):
        seen, opener = self.capture()
        status, key, code = leaderboard.claim_name("Star", url="http://x", opener=opener)
        self.assertEqual(status, "ok")
        url, body = seen[0]
        self.assertEqual(url, "http://x/api/collections/players/records")
        self.assertEqual(body, {"name": "Star", "key_hash": leaderboard.key_hash(key),
                                "recovery_hash": leaderboard.recovery_hash(code, "Star")})
        self.assertNotIn(key, json.dumps(body))
        self.assertNotIn(leaderboard.normalise_code(code), json.dumps(body))

    def test_claim_taken(self):
        _, opener = self.capture(400)
        self.assertEqual(leaderboard.claim_name("Star", url="http://x", opener=opener)[0], "taken")

    def test_claim_busy_on_rate_limit(self):
        _, opener = self.capture(429)
        self.assertEqual(leaderboard.claim_name("Star", url="http://x", opener=opener)[0], "busy")

    def test_claim_can_reuse_an_earlier_attempt(self):
        seen, opener = self.capture()
        status, key, code = leaderboard.claim_name("Star", url="http://x", opener=opener,
                                                   attempt=("9" * 64, "ABCD-2345-EFGH"))
        self.assertEqual((status, key, code), ("ok", "9" * 64, "ABCD-2345-EFGH"))
        self.assertEqual(seen[0][1]["key_hash"], leaderboard.key_hash("9" * 64))

    def test_offline_claim_still_returns_the_attempt(self):
        def opener(req, timeout):
            raise TimeoutError()
        status, key, code = leaderboard.claim_name("Star", url="http://x", opener=opener)
        self.assertEqual(status, "offline")
        self.assertRegex(key, "^[0-9a-f]{64}$")
        self.assertTrue(code)

    def test_claim_offline(self):
        def opener(req, timeout):
            raise urllib.error.URLError("down")
        self.assertEqual(leaderboard.claim_name("Star", url="http://x", opener=opener)[0],
                         "offline")
        self.assertEqual(leaderboard.claim_name("Star", url="")[0], "offline")

    def test_recover_sends_code_and_new_key_hash(self):
        seen, opener = self.capture()
        ok, msg, key = leaderboard.recover_name("Star", "abcd-2345-efgh", url="http://x",
                                                opener=opener)
        self.assertTrue(ok)
        url, body = seen[0]
        self.assertEqual(url, "http://x/api/collections/recoveries/records")
        self.assertEqual(body, {"name": "Star", "code": "ABCD2345EFGH",
                                "new_key_hash": leaderboard.key_hash(key), "status": "pending"})

    def test_recover_rejects_badly_formed_code_without_sending(self):
        opener = mock.Mock()
        ok, msg, key = leaderboard.recover_name("Star", "short", url="http://x", opener=opener)
        self.assertEqual((ok, key), (False, None))
        opener.assert_not_called()

    def test_submit_sends_key(self):
        seen, opener = self.capture()
        submit(played_game(), "Star", None, url="http://x", opener=opener, key="k" * 64)
        self.assertEqual(seen[0][1]["key"], "k" * 64)


if __name__ == "__main__":
    unittest.main()
