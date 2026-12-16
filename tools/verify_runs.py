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
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deepdelve import __version__, achievements  # noqa: E402
from deepdelve.leaderboard import (MAX_ACTIONS, key_hash, recovery_hash,  # noqa: E402
                                   valid_name)
from deepdelve.runlog import daily_seed, replay, today_utc  # noqa: E402

TOP = 50
MIN_VERSION = (26, 1)  # the first release that records keypresses
REPLAY_TIMEOUT = 120  # seconds per run
ACTION_CHARS = set("hjklyubn.p")
VERSION_RE = re.compile(r"\d+(\.\d+)*")

# (version, seed, actions, daily_date, mode) -> (depth, turns, dead)
Replayer = Callable[..., "tuple[int, int, bool]"]

# Runs inside an extracted older release. Reads the actions on stdin.
SNIPPET = """
import json, sys
sys.path.insert(0, sys.argv[1])
try:
    if sys.argv[4] in ("coop", "chained", "hardcore"):
        try:
            if sys.argv[4] == "coop":
                from deepdelve.runlog import replay_coop as play
            elif sys.argv[4] == "hardcore":
                from deepdelve.runlog import replay_hardcore as play
            else:
                from deepdelve.runlog import replay_chained as play
        except ImportError:  # that release doesn't have this mode
            print(json.dumps({"missing": sys.argv[4]}))
            sys.exit(0)
    else:
        from deepdelve.runlog import replay as play
    g = play(int(sys.argv[2]), sys.stdin.read(), sys.argv[3] or None)
except ValueError:
    print(json.dumps({"error": "bad actions"}))
else:
    stat = lambda n: getattr(g, n, None)
    print(json.dumps({"depth": g.depth, "turns": g.turns, "dead": g.dead, "stats": {
        "mode": getattr(g, "mode", "solo"), "depth": g.depth, "kills": getattr(g, "kills", 0),
        "turns": g.turns, "daily": bool(g.daily_date), "potions": stat("potions_drunk"),
        "levels": g.depth - getattr(g, "start_depth", 0), "clean_levels": stat("best_clean"),
        "damage": stat("damage_taken"), "lowest_hp": stat("lowest_hp")}}))
"""


def version_key(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split("."))


def local_replayer(repo: Path, cache: Path) -> Replayer:
    """Re-play with a release's tagged code (v26.1, ...).

    Only a version with no tag yet (the one being developed) uses the code in this
    checkout, so editing main never changes how released versions' runs re-play.
    """

    def tagged(version: str) -> bool:
        return subprocess.run(["git", "-C", str(repo), "rev-parse", "-q", "--verify",
                               f"refs/tags/v{version}"], capture_output=True).returncode == 0

    def extract(version: str) -> Path:
        dest = cache / f"v{version}"
        if (dest / "deepdelve").is_dir():
            return dest
        tag = f"refs/tags/v{version}"
        tar = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", tag, "deepdelve"],
                             capture_output=True, check=True).stdout
        dest.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(tar)) as t:
            try:
                t.extractall(dest, filter="data")
            except TypeError:  # no `filter=` before Python 3.10.12 / 3.11.4
                t.extractall(dest)  # our own `git archive` output, so safe without it
        return dest

    def run(version: str, seed: int, actions: str, daily_date: str | None,
            mode: str = "solo") -> tuple[int, int, bool]:
        if not VERSION_RE.fullmatch(version) or version_key(version) < MIN_VERSION:
            raise LookupError(version)
        if tagged(version):
            code = str(extract(version))
        elif version == __version__:
            code = str(ROOT)
        else:
            raise LookupError(version)
        # Always in a child process, so a slow run can be cut off.
        out = subprocess.run([sys.executable, "-I", "-c", SNIPPET, code, str(seed),
                              daily_date or "", mode],
                             input=actions, capture_output=True, text=True,
                             timeout=REPLAY_TIMEOUT)
        if out.returncode != 0:
            raise RuntimeError(f"re-play of {version} failed: {out.stderr[-500:]}")
        result = json.loads(out.stdout)
        if "missing" in result:
            raise LookupError(version)
        if "error" in result:
            raise ValueError(result["error"])
        return result["depth"], result["turns"], result["dead"], result.get("stats", {})

    return run


def check_run(rec: dict, replayer: Replayer, players: dict | None = None,
              stats_out: dict | None = None) -> tuple[str, int, str]:
    """Returns (status, verified_depth, reason).

    `players` maps lower-case names to player records; when given, the run's key
    must belong to the name's owner. `stats_out`, when given, is filled with the
    re-played run's stats (for achievements) if the replayer reports them.
    """

    def reject(reason: str) -> tuple[str, int, str]:
        return "rejected", 0, reason

    if not valid_name(rec.get("name", "")):
        return reject("bad name")
    if players is not None:
        owner = players.get(rec["name"].lower())
        if owner is None:
            return reject("unknown player")
        if key_hash(rec.get("key") or "") != owner["key_hash"]:
            return reject("wrong key")
    actions = rec.get("actions", "")
    if not actions or len(actions) > MAX_ACTIONS or not set(actions) <= ACTION_CHARS:
        return reject("bad actions")
    mode = rec.get("mode") or "solo"
    if mode not in ("solo", "coop", "chained", "hardcore"):
        return reject("bad mode")
    if mode in ("coop", "chained"):
        partner = rec.get("partner") or ""
        if not valid_name(partner) or partner.lower() == rec["name"].lower():
            return reject("bad name")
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
        result = replayer(str(rec.get("version", "")), seed, actions, daily_date, mode)
        depth, turns, dead = result[:3]
    except LookupError:
        return reject("unknown version")
    except ValueError:
        return reject("bad actions")
    except subprocess.TimeoutExpired:
        return reject("too long")
    except Exception as e:  # never let one run stop the others
        print(f"  re-play failed: {e!r}"[:300], file=sys.stderr)
        return reject("verify error")
    if not dead:
        return reject("not finished")
    if (depth, turns) != (rec.get("claimed_depth"), rec.get("claimed_turns")):
        return reject("claim mismatch")
    if stats_out is not None and len(result) > 3:
        stats_out.update(result[3])
    return "verified", depth, ""


def _ranked(runs: list[dict], coop: bool = False) -> list[dict]:
    """Best run per name (per pair of names, for co-op), best first, top 50."""
    order = sorted(runs, key=lambda r: (-r["verified_depth"], r["claimed_turns"], r["created"]))
    seen, rows = set(), []
    for r in order:
        label = f"{r['name']} + {r.get('partner', '')}" if coop else r["name"]
        # One row per player; for co-op also one per pair, whichever way round they list it.
        marks = {r["name"].lower()}
        if coop:
            marks.add("|".join(sorted((r["name"].lower(), (r.get("partner") or "").lower()))))
        if marks & seen:
            continue
        seen |= marks
        rows.append({"name": label, "depth": r["verified_depth"], "turns": r["claimed_turns"],
                     "seed": r["seed"], "date": r["created"][:10]})
        if len(rows) == TOP:
            break
    return rows


def earned_by_player(verified: list[dict]) -> dict:
    """lower-case name -> (display name, sorted achievement ids), over all verified runs."""
    out: dict[str, tuple[str, set]] = {}
    for r in verified:
        name, ids = out.setdefault(r["name"].lower(), (r["name"], set()))
        if r.get("stats"):
            ids.update(a.id for a in achievements.earned(r["stats"]))
    return {k: (n, sorted(ids)) for k, (n, ids) in out.items()}


def build_boards(verified: list[dict], today: str, current: str = __version__,
                 flairs: dict | None = None) -> dict:
    by_version: dict[str, list[dict]] = {current: []}
    for r in verified:
        by_version.setdefault(r["version"], []).append(r)
    seed = daily_seed(date.fromisoformat(today))

    def board(runs: list[dict], coop: bool) -> dict:
        return {"all_time": _ranked(runs, coop),
                "daily": {"date": today, "seed": seed,
                          "runs": _ranked([r for r in runs if r.get("daily_date") == today],
                                          coop)}}

    versions = {}
    for v in sorted(by_version, key=version_key, reverse=True):
        runs = by_version[v]
        solo = [r for r in runs if (r.get("mode") or "solo") == "solo"]
        coop = [r for r in runs if r.get("mode") == "coop"]
        chained = [r for r in runs if r.get("mode") == "chained"]
        hardcore = [r for r in runs if r.get("mode") == "hardcore"]
        # solo stays at the top level; co-op has its own board beside it
        versions[v] = {**board(solo, False), "coop": board(coop, True),
                       "chained": board(chained, True), "hardcore": board(hardcore, False)}
    flairs = flairs or {}
    players = {k: {"name": n, "achievements": ids,
                   "flair": flairs.get(k, "") if flairs.get(k, "") in ids else ""}
               for k, (n, ids) in earned_by_player(verified).items()}
    catalogue = [{"id": a.id, "name": a.name, "flair": a.flair, "description": a.description}
                 for a in achievements.CATALOGUE]
    return {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "current": current, "versions": versions, "players": players, "catalogue": catalogue}


BOARD_FIELDS = "name,seed,daily_date,version,verified_depth,claimed_turns,created,mode,partner,stats"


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
        # PocketBase allows only a couple of logins every few seconds: wait and retry.
        for attempt in range(4):
            try:
                self.token = self.call("POST", "/api/collections/_superusers/auth-with-password",
                                       {"identity": email, "password": password})["token"]
                return
            except urllib.error.HTTPError as e:
                if e.code != 429 or attempt == 3:
                    raise
                time.sleep(3)

    def records(self, filter_: str, fields: str = "", collection: str = "runs") -> list[dict]:
        items, page = [], 1
        while True:
            params = {"perPage": 500, "page": page, "sort": "created", "skipTotal": 1}
            if filter_:
                params["filter"] = filter_
            if fields:
                params["fields"] = fields
            q = urllib.parse.urlencode(params)
            batch = self.call("GET", f"/api/collections/{collection}/records?{q}")["items"]
            items += batch
            if len(batch) < 500:
                return items
            page += 1


def load_players(pb) -> dict:
    return {p["name"].lower(): p
            for p in pb.records("", fields="id,name,key_hash,recovery_hash,flair", collection="players")}


def apply_recoveries(pb, players: dict, pending: list[dict] | None = None) -> None:
    """Move names to new computers when the recovery code is right. Codes are then wiped."""
    if pending is None:
        pending = pb.records('status="pending"', collection="recoveries")
    for rec in pending:
        owner = players.get(rec.get("name", "").lower())
        ok = bool(owner) and recovery_hash(rec.get("code", ""), owner["name"]) == owner["recovery_hash"]
        try:
            if ok:
                pb.call("PATCH", f"/api/collections/players/records/{owner['id']}",
                        {"key_hash": rec["new_key_hash"]})
                owner["key_hash"] = rec["new_key_hash"]
            pb.call("PATCH", f"/api/collections/recoveries/records/{rec['id']}",
                    {"status": "applied" if ok else "rejected", "code": ""})
        except OSError as e:
            print(f"recovery {rec['id']}: couldn't save ({e})", file=sys.stderr)
            continue
        print(f"recovery {rec['id']} for {rec.get('name')!r}: {'applied' if ok else 'rejected'}")


def apply_equips(pb, verified: list[dict], pending: list[dict] | None = None) -> None:
    """Set the flair a player asked for, when the key is theirs and they've earned it."""
    if pending is None:
        pending = pb.records('status="pending"', collection="equips")
    if not pending:
        return
    players = load_players(pb)
    earned = {k: set(ids) for k, (_, ids) in earned_by_player(verified).items()}
    for rec in pending:
        name = str(rec.get("name", "")).lower()
        owner = players.get(name)
        flair = rec.get("flair", "")
        ok = (bool(owner) and key_hash(rec.get("key") or "") == owner["key_hash"]
              and (flair == "" or flair in earned.get(name, set())))
        try:
            if ok:
                pb.call("PATCH", f"/api/collections/players/records/{owner['id']}", {"flair": flair})
            pb.call("PATCH", f"/api/collections/equips/records/{rec['id']}",
                    {"status": "applied" if ok else "rejected", "key": ""})
        except OSError as e:
            print(f"equip {rec['id']}: couldn't save ({e})", file=sys.stderr)
            continue
        print(f"equip {rec['id']} for {rec.get('name')!r}: {'applied' if ok else 'rejected'}")


ROOM_MAX_AGE = timedelta(hours=6)


def purge_old_rooms(pb, now: datetime | None = None) -> None:
    """Delete room events older than 6 hours, then rooms older than 6 hours with no events left.

    A room that still has recent events is in use and survives, however old it is.
    Never raises: this is housekeeping and must not stop verification or publishing.
    A server without the collections yet (404) is simply skipped.
    """
    cutoff = ((now or datetime.now(timezone.utc)) - ROOM_MAX_AGE).strftime("%Y-%m-%d %H:%M:%S.000Z")
    stage = "room_events"
    try:
        old = pb.records(f'created < "{cutoff}"', fields="id", collection="room_events")
        for rec in old:
            pb.call("DELETE", f"/api/collections/room_events/records/{rec['id']}")
        if old:
            print(f"purged {len(old)} old room_events")
        stage = "rooms"
        busy = {e.get("room") for e in pb.records("", fields="room", collection="room_events")}
        stale = [r for r in pb.records(f'created < "{cutoff}"', fields="id,code", collection="rooms")
                 if r.get("code") not in busy]
        for rec in stale:
            pb.call("DELETE", f"/api/collections/rooms/records/{rec['id']}")
        if stale:
            print(f"purged {len(stale)} old rooms")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            print(f"purge of {stage} failed: {e}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"purge of {stage} failed: {e!r}"[:300], file=sys.stderr)


def main(argv: list[str] | None = None, env: dict | None = None) -> int:
    env = os.environ if env is None else env
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=ROOT / "docs" / "leaderboard.json")
    p.add_argument("--repo", type=Path, default=ROOT)
    p.add_argument("--cache", type=Path, default=ROOT / ".verify-cache")
    p.add_argument("--budget", type=float, default=1200,
                   help="stop starting new re-plays after this many seconds (rest stay pending)")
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
    checked = process(pb, local_replayer(args.repo, args.cache), args.budget)
    verified = pb.records('status="verified"', fields=BOARD_FIELDS)
    apply_equips(pb, verified)
    flairs = {k: p.get("flair", "") for k, p in load_players(pb).items()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(build_boards(verified, today, flairs=flairs), indent=1))
    print(f"checked {checked} new runs; {len(verified)} verified in total -> {args.out}")
    try:
        purge_old_rooms(pb)
    except Exception as e:  # noqa: BLE001 - never fail the run over housekeeping
        print(f"room purge failed: {e!r}"[:300], file=sys.stderr)
    return 0


def process(pb, replayer: Replayer, budget: float) -> int:
    """Apply recoveries, then check pending runs. Returns how many runs were checked."""
    started, checked = time.monotonic(), 0
    # Read runs and recoveries before players: a player is always created before their
    # runs, so every run read here has its player in the list loaded next.
    pending = pb.records('status="pending"')
    recoveries = pb.records('status="pending"', collection="recoveries")
    players = load_players(pb)
    apply_recoveries(pb, players, recoveries)  # first, so a recovered name's new key counts
    for rec in pending:
        if time.monotonic() - started >= budget:
            print(f"time budget used; {len(pending) - checked} runs left for next time")
            break
        checked += 1
        stats: dict = {}
        status, depth, reason = check_run(rec, replayer, players, stats)
        update = {"status": status, "verified_depth": depth, "reason": reason, "key": ""}
        update["stats"] = stats if status == "verified" else {}  # never the client's own
        owner = players.get(str(rec.get("name", "")).lower())
        if status == "verified" and owner:
            update["name"] = owner["name"]  # the board shows the name as it was claimed
        try:
            pb.call("PATCH", f"/api/collections/runs/records/{rec['id']}", update)
        except OSError as e:
            print(f"{rec['id']}: couldn't save result ({e})", file=sys.stderr)
            continue
        print(f"{rec['id']} {rec.get('name')!r} v{rec.get('version')}: {status} {reason}".rstrip())
    return checked


if __name__ == "__main__":
    sys.exit(main())
