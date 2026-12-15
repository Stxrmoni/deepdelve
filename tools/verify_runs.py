"""Verify submitted runs and build the leaderboard JSON.

Every pending run on the PocketBase server is re-played with the code of the
game version it was played on: the current version in this process, an older
one from its git tag (v26.1, ...). A run counts only if the re-play reaches
exactly the depth and turn count it claims.

Usage (normally run by .github/workflows/leaderboard.yml):

    PB_URL=... PB_ADMIN_EMAIL=... PB_ADMIN_PASSWORD=... \\
        python3 tools/verify_runs.py --out docs/leaderboard.json
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deepdelve import __version__  # noqa: E402
from deepdelve.leaderboard import MAX_ACTIONS, valid_name  # noqa: E402
from deepdelve.runlog import daily_seed, replay, today_utc  # noqa: E402

TOP = 50
ACTION_CHARS = set("hjklyubn.p")
VERSION_RE = re.compile(r"\d+(\.\d+)*")

# (version, seed, actions, daily_date) -> (depth, turns)
Replayer = Callable[[str, int, str, "str | None"], "tuple[int, int]"]

# Runs inside an extracted older release. Reads the actions on stdin.
SNIPPET = """
import json, sys
sys.path.insert(0, sys.argv[1])
from deepdelve.runlog import replay
try:
    g = replay(int(sys.argv[2]), sys.stdin.read(), sys.argv[3] or None)
except ValueError:
    print(json.dumps({"error": "bad actions"}))
else:
    print(json.dumps({"depth": g.depth, "turns": g.turns}))
"""


def version_key(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split("."))


def local_replayer(repo: Path, cache: Path) -> Replayer:
    """Re-play with the current code, or with an older release taken from its git tag."""

    def extract(version: str) -> Path:
        dest = cache / f"v{version}"
        if (dest / "deepdelve").is_dir():
            return dest
        tag = f"refs/tags/v{version}"
        if subprocess.run(["git", "-C", str(repo), "rev-parse", "-q", "--verify", tag],
                          capture_output=True).returncode != 0:
            raise LookupError(version)
        tar = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", tag, "deepdelve"],
                             capture_output=True, check=True).stdout
        dest.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(tar)) as t:
            t.extractall(dest, filter="data")
        return dest

    def run(version: str, seed: int, actions: str, daily_date: str | None) -> tuple[int, int]:
        if version == __version__:
            g = replay(seed, actions, daily_date)
            return g.depth, g.turns
        if not VERSION_RE.fullmatch(version):
            raise LookupError(version)
        code = extract(version)
        out = subprocess.run([sys.executable, "-I", "-c", SNIPPET, str(code), str(seed),
                              daily_date or ""],
                             input=actions, capture_output=True, text=True, timeout=300)
        if out.returncode != 0:
            raise RuntimeError(f"re-play of {version} failed: {out.stderr[-500:]}")
        result = json.loads(out.stdout)
        if "error" in result:
            raise ValueError(result["error"])
        return result["depth"], result["turns"]

    return run


def check_run(rec: dict, replayer: Replayer) -> tuple[str, int, str]:
    """Returns (status, verified_depth, reason)."""

    def reject(reason: str) -> tuple[str, int, str]:
        return "rejected", 0, reason

    if not valid_name(rec.get("name", "")):
        return reject("bad name")
    actions = rec.get("actions", "")
    if not actions or len(actions) > MAX_ACTIONS or not set(actions) <= ACTION_CHARS:
        return reject("bad actions")
    seed = int(rec.get("seed", 0))
    daily_date = rec.get("daily_date") or None
    if daily_date:
        try:
            day = date.fromisoformat(daily_date)
        except ValueError:
            return reject("wrong daily seed")
        if daily_seed(day) != seed:
            return reject("wrong daily seed")
    try:
        depth, turns = replayer(str(rec.get("version", "")), seed, actions, daily_date)
    except LookupError:
        return reject("unknown version")
    except ValueError:
        return reject("bad actions")
    if (depth, turns) != (rec.get("claimed_depth"), rec.get("claimed_turns")):
        return reject("claim mismatch")
    return "verified", depth, ""


def _ranked(runs: list[dict]) -> list[dict]:
    """Best run per name, best first, top 50."""
    order = sorted(runs, key=lambda r: (-r["verified_depth"], r["claimed_turns"], r["created"]))
    seen, rows = set(), []
    for r in order:
        if r["name"] in seen:
            continue
        seen.add(r["name"])
        rows.append({"name": r["name"], "depth": r["verified_depth"], "turns": r["claimed_turns"],
                     "seed": r["seed"], "date": r["created"][:10]})
        if len(rows) == TOP:
            break
    return rows


def build_boards(verified: list[dict], today: str, current: str = __version__) -> dict:
    by_version: dict[str, list[dict]] = {current: []}
    for r in verified:
        by_version.setdefault(r["version"], []).append(r)
    seed = daily_seed(date.fromisoformat(today))
    versions = {}
    for v in sorted(by_version, key=version_key, reverse=True):
        runs = by_version[v]
        versions[v] = {
            "all_time": _ranked(runs),
            "daily": {"date": today, "seed": seed,
                      "runs": _ranked([r for r in runs if r.get("daily_date") == today])},
        }
    return {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "current": current, "versions": versions}


class PocketBase:
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.token = None

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(
            self.url + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json",
                     **({"Authorization": self.token} if self.token else {})},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")

    def login(self, email: str, password: str) -> None:
        self.token = self.call("POST", "/api/collections/_superusers/auth-with-password",
                               {"identity": email, "password": password})["token"]

    def records(self, filter_: str) -> list[dict]:
        items, page = [], 1
        while True:
            q = urllib.parse.urlencode({"filter": filter_, "perPage": 500, "page": page,
                                        "sort": "created", "skipTotal": 1})
            batch = self.call("GET", f"/api/collections/runs/records?{q}")["items"]
            items += batch
            if len(batch) < 500:
                return items
            page += 1


def main(argv: list[str] | None = None, env: dict | None = None) -> int:
    env = os.environ if env is None else env
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=ROOT / "docs" / "leaderboard.json")
    p.add_argument("--repo", type=Path, default=ROOT)
    p.add_argument("--cache", type=Path, default=ROOT / ".verify-cache")
    args = p.parse_args(argv)
    today = today_utc().isoformat()

    if not env.get("PB_URL"):
        print("PB_URL not set, skipping")
        if not args.out.exists():
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(build_boards([], today), indent=1))
        return 0

    pb = PocketBase(env["PB_URL"])
    pb.login(env["PB_ADMIN_EMAIL"], env["PB_ADMIN_PASSWORD"])
    replayer = local_replayer(args.repo, args.cache)
    pending = pb.records('status="pending"')
    for rec in pending:
        status, depth, reason = check_run(rec, replayer)
        pb.call("PATCH", f"/api/collections/runs/records/{rec['id']}",
                {"status": status, "verified_depth": depth, "reason": reason})
        print(f"{rec['id']} {rec.get('name')!r} v{rec.get('version')}: {status} {reason}".rstrip())
    verified = pb.records('status="verified"')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(build_boards(verified, today), indent=1))
    print(f"checked {len(pending)} new runs; {len(verified)} verified in total -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
