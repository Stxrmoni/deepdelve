"""Start a throwaway PocketBase for integration tests.

Uses its own temporary data folder and port, never any existing pb_data.
Set DEEPDELVE_POCKETBASE to the binary, or it looks on PATH and in ~/pocketbase.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "server" / "pb_migrations"
PORT = 18091  # not 8091: that is where a real server runs
URL = f"http://127.0.0.1:{PORT}"
ADMIN = ("test@example.com", "testpassword123")


def find_binary() -> str | None:
    for candidate in (os.environ.get("DEEPDELVE_POCKETBASE"), shutil.which("pocketbase"),
                      str(Path.home() / "pocketbase" / "pocketbase")):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def request(method: str, path: str, body=None, token: str | None = None):
    """Returns (status, parsed json)."""
    req = urllib.request.Request(
        URL + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", **({"Authorization": token} if token else {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class PocketBaseTestCase(unittest.TestCase):
    proc = None

    @classmethod
    def setUpClass(cls):
        binary = find_binary()
        if binary is None:
            raise unittest.SkipTest("PocketBase binary not found (set DEEPDELVE_POCKETBASE)")
        cls.tmp = tempfile.TemporaryDirectory()
        common = [f"--dir={cls.tmp.name}", f"--migrationsDir={MIGRATIONS}"]
        subprocess.run([binary, "superuser", "upsert", *ADMIN, *common],
                       check=True, capture_output=True, timeout=60)
        cls.log = open(Path(cls.tmp.name) / "serve.log", "w")
        cls.proc = subprocess.Popen([binary, "serve", f"--http=127.0.0.1:{PORT}", *common],
                                    stdout=cls.log, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                if request("GET", "/api/health")[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            cls.tearDownClass()
            raise RuntimeError("PocketBase did not start")
        status, data = request("POST", "/api/collections/_superusers/auth-with-password",
                               {"identity": ADMIN[0], "password": ADMIN[1]})
        assert status == 200, data
        cls.token = data["token"]
        # Keep the migration's rate-limit rule for the test that checks it, then lift it so
        # the many submissions these tests make in under a minute aren't refused.
        status, settings = request("GET", "/api/settings", token=cls.token)
        assert status == 200, settings
        cls.rate_limits = settings["rateLimits"]
        lifted = [dict(r, maxRequests=10000) if r["label"].endswith(":create") else r
                  for r in cls.rate_limits["rules"]]
        status, data = request("PATCH", "/api/settings",
                               {"rateLimits": {"enabled": True, "rules": lifted}}, token=cls.token)
        assert status == 200, data

    @classmethod
    def tearDownClass(cls):
        if cls.proc:
            cls.proc.terminate()
            cls.proc.wait(timeout=10)
            cls.proc = None
            cls.log.close()
        cls.tmp.cleanup()
