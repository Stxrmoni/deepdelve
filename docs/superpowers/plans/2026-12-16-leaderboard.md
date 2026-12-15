# Deep Delve Leaderboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Players can submit a finished run, and verified runs appear on public all-time and daily boards.

**Architecture:** The game records every command and POSTs seed + commands to a PocketBase
"inbox". A verifier re-plays each pending run with the real game code, marks it
verified/rejected, and writes `leaderboard.json`, which a GitHub Actions workflow publishes to
Pages with the rest of `docs/`.

**Tech Stack:** Python 3.10+ standard library (urllib, json, hashlib), PocketBase 0.40.x
(migrations in JS), GitHub Actions, static HTML/JS.

**Spec:** `docs/superpowers/specs/2026-12-16-leaderboard-design.md`

## Global Constraints

- No new runtime dependencies for players: standard library only.
- Sent data is exactly: name, seed, daily_date, actions, claimed_depth, claimed_turns, version.
- Names: 1–16 characters from `A–Z a–z 0–9 _ -`, and none of the blocked words.
- `actions` capped at 200,000 characters.
- Action characters: `h j k l y u b n` (moves), `.` (wait), `p` (potion).
- Daily seed: `int.from_bytes(sha256(f"deepdelve-daily-{YYYY-MM-DD}".encode()).digest()[:4], "big")`, UTC date.
- Server address: env `DEEPDELVE_SERVER`, else `DEFAULT_SERVER` in `deepdelve/leaderboard.py` (empty string until live = submitting disabled).
- HTTP timeout 5 seconds; offline or server errors never crash the game.
- Boards: top 50; all-time keeps the best run per name; daily board is today's (UTC) `daily_date` only.
- Boards are kept **per version, forever**. A run is re-played with its own version's code: the current version in-process, any other version from git tag `v{version}` (extracted with `git archive` into `.verify-cache/v{version}/`, git-ignored). No such tag and not the current version → rejected `unknown version`.
- Version scheme `YY.N` (`26.1`, `26.2`, `27.1`); compare versions as tuples of ints.
- Local PocketBase for development: binary `/home/matthew/pocketbase/pocketbase`, data dir `server/pb_data` (git-ignored), port `8091`. Never touch `/home/matthew/pocketbase/pb_data`.
- Version becomes `26.1` (renamed to `27.1` if released after New Year). No release is tagged until the server is live.
- PocketBase rate limit on: at most 10 creates per minute per IP for `runs` (set in the migration via app settings).

## Review Focus

1. Player dies, presses `r` to restart: the new run's `actions` start empty, and submitting after the second death sends only the second run. (Task 1 test `test_new_game_starts_with_empty_actions`.)
2. No internet, server down, timeout or 4xx/5xx: submit returns a short message and the death screen stays usable. (Task 2 tests `test_submit_offline`, `test_submit_http_error`.)
3. Names that are empty, too long, contain spaces, emoji or blocked words are refused by the prompt *and* by the verifier. (Task 2 `test_valid_name`, Task 5 `test_rejects_bad_name`.)
4. A daily run whose seed doesn't match its `daily_date`, or whose claim doesn't match the re-play, is rejected. (Task 5 `test_rejects_wrong_daily_seed`, `test_rejects_inflated_depth`.)
5. The same name submitting many runs shows up once on the all-time board, with its best depth (ties broken by fewer turns). (Task 5 `test_best_run_per_name`.)

---

## File structure

| File | Responsibility |
|---|---|
| `deepdelve/game.py` (modify) | record `actions` inside `move_player`, `wait`, `drink_potion` |
| `deepdelve/runlog.py` (create) | `replay`, `daily_seed`, `ACTION_KEYS` |
| `deepdelve/leaderboard.py` (create) | name rules, config file, payload, `submit` |
| `deepdelve/ui.py` (modify) | death-screen submit + name prompt; daily label |
| `deepdelve/__main__.py` (modify) | `--daily` flag |
| `server/pb_migrations/1765843200_runs.js` (create) | the `runs` collection and its rules |
| `server/README.md`, `server/run-local.sh` (create) | run PocketBase locally / on the server PC |
| `tools/verify_runs.py` (create) | verify pending runs with each version's code, build per-version boards, write JSON |
| `docs/leaderboard/index.html` (create) | public boards page |
| `.github/workflows/leaderboard.yml` (create) | schedule: verify + deploy Pages |
| `tests/test_runlog.py`, `tests/test_leaderboard.py`, `tests/test_verify.py`, `tests/test_server.py` (create) | tests |

---

### Task 1: Record commands and re-play runs

**Files:** Modify `deepdelve/game.py` · Create `deepdelve/runlog.py` · Test `tests/test_runlog.py`

**Interfaces:**
- Produces: `Game.actions: str` (appended in `move_player`, `wait`, `drink_potion`, only while not dead).
- Produces: `runlog.ACTION_KEYS: dict[str, tuple[int, int]]` (`h:(-1,0) j:(0,1) k:(0,-1) l:(1,0) y:(-1,-1) u:(1,-1) b:(-1,1) n:(1,1)`), `runlog.apply_action(game: Game, c: str) -> None` (dispatches one action character), `runlog.replay(seed: int, actions: str, daily_date: str | None = None) -> Game`, `runlog.daily_seed(day: datetime.date) -> int`, `runlog.today_utc() -> datetime.date`.
- `apply_action` and `replay` raise `ValueError` on any character outside the action set.
- Recording rule: `move_player(dx, dy)` records the key for `(dx, dy)` whenever it is one of the 8 directions, even if the move spent no turn (a wall bump). Other `(dx, dy)` raise `ValueError`.

- [ ] **Step 1: Write failing tests** (`unittest`, like the rest of the suite)

```python
def test_replay_reproduces_a_played_run(self):
    g = Game(seed=5)
    for c in "llllljjjjhhhkkk.pyubn" * 20: apply_action(g, c)
    r = replay(5, g.actions)
    self.assertEqual((r.depth, r.turns, r.hp, r.dead, (r.px, r.py)),
                     (g.depth, g.turns, g.hp, g.dead, (g.px, g.py)))

def test_wall_bump_is_recorded_without_a_turn(self):
    g = Game(seed=1)
    g.px, g.py = <a floor tile whose north neighbour is a wall>   # find via g.level.tile
    g.move_player(0, -1)
    self.assertEqual((g.actions, g.turns), ("k", 0))

def test_new_game_starts_with_empty_actions(self):
    self.assertEqual(Game(seed=2).actions, "")

def test_replay_rejects_unknown_action(self):
    with self.assertRaises(ValueError): replay(1, "lx")

def test_daily_seed_is_stable_and_differs_by_day(self):
    self.assertEqual(daily_seed(date(2026, 12, 16)), daily_seed(date(2026, 12, 16)))
    self.assertNotEqual(daily_seed(date(2026, 12, 16)), daily_seed(date(2026, 12, 17)))
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_runlog -v` → FAIL (`No module named deepdelve.runlog`).
- [ ] **Step 3: Implement.** `game.py` gets `self.actions = ""` in `__init__` and appends in the three command methods (wait → `.`, potion → `p`), after the `if self.dead` guard. Keep the direction→key map in `game.py` as `_DIR_KEY` and import its inverse into `runlog.py` as `ACTION_KEYS` so there is one source.
- [ ] **Step 4: Run** the new tests and the full suite `python3 -m unittest discover` → all pass.
- [ ] **Step 5: Commit** `git commit -m "Record player commands and re-play runs from a seed"`

---

### Task 2: Leaderboard client (names, config, submit)

**Files:** Create `deepdelve/leaderboard.py` · Test `tests/test_leaderboard.py`

**Interfaces:**
- Consumes: `Game.actions`, `Game.seed`, `Game.depth`, `Game.turns`, `deepdelve.__version__`.
- Produces:
  - `BLOCKED_WORDS: tuple[str, ...]`, `valid_name(name: str) -> bool`
  - `server_url() -> str` (env, else `DEFAULT_SERVER = ""`)
  - `load_config(path: Path = CONFIG_PATH) -> dict`, `save_config(cfg: dict, path: Path = CONFIG_PATH) -> None`; `CONFIG_PATH = Path.home() / ".deepdelve.json"`; unreadable/corrupt file → `{}`.
  - `build_payload(game, name: str, daily_date: str | None) -> dict` with keys exactly `name, seed, daily_date, actions, claimed_depth, claimed_turns, version, status` (`status="pending"`, `daily_date=""` when None).
  - `submit(game, name: str, daily_date: str | None, url: str | None = None, opener=urllib.request.urlopen) -> tuple[bool, str]` POSTing JSON to `{url}/api/collections/runs/records`.

- [ ] **Step 1: Write failing tests**

```python
def test_valid_name():
    for ok in ["Starmoney", "a", "x_y-1", "A"*16]: assert valid_name(ok)
    for bad in ["", "A"*17, "two words", "émile", "😀", "admin"]: assert not valid_name(bad)
    # "admin" is in BLOCKED_WORDS; matching is case-insensitive substring

def test_payload_fields(): ...  # exact key set above; status "pending"; daily_date "" when None
def test_submit_disabled_without_server():  # url "" → (False, "Leaderboard isn't set up yet.")
def test_submit_offline():      # opener raises URLError → (False, "Couldn't reach the leaderboard. Check your internet.")
def test_submit_http_error():   # opener raises HTTPError 400 → (False, "The leaderboard refused this run.")
def test_submit_ok():           # opener returns 200 → (True, "Submitted! It'll show up once it's verified.")
def test_too_long_run_not_sent():  # len(actions) > 200_000 → (False, "This run is too long to submit.") and opener never called
def test_config_roundtrip_and_corrupt_file(tmp_path)
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_leaderboard -v` → FAIL.
- [ ] **Step 3: Implement** with `urllib.request.Request(..., method="POST", headers={"Content-Type": "application/json"})`, `timeout=5`. Catch `HTTPError` before `URLError`; also catch `TimeoutError`/`OSError` as offline. Messages exactly as in the tests.
- [ ] **Step 4: Run** tests → PASS; full suite → PASS.
- [ ] **Step 5: Commit** `git commit -m "Add leaderboard client: names, config and submit"`

---

### Task 3: Daily mode and submitting from the death screen

**Files:** Modify `deepdelve/__main__.py`, `deepdelve/ui.py`, `deepdelve/game.py` (add `daily_date: str | None = None` to `Game.__init__`, stored as `self.daily_date`) · Test `tests/test_ui_submit.py`

**Interfaces:**
- Consumes: `runlog.daily_seed`, `runlog.today_utc`, `leaderboard.valid_name/load_config/save_config/submit`.
- Produces: `ui.run(win, seed, daily=False)`; `ui.ask_name(win, current: str) -> str | None` (Enter accepts, Esc cancels → `None`, Backspace edits, only valid characters accepted, max 16); `ui.death_screen(win, g, submit=leaderboard.submit) -> bool` (unchanged return: True = play again).

Behaviour:
- `--daily` → `Game(daily_seed(today), daily_date=today.isoformat())`; HUD shows `DAILY` after the depth; restarting with `r` in daily mode replays the same daily seed.
- Death screen adds a line `[s] submit to leaderboard`. After a submit attempt the line shows the returned message and `s` is disabled for that run (no double submits).
- If no saved name: prompt with `ask_name`; a valid name is saved via `save_config`.

- [ ] **Step 1: Write failing tests** with a fake window whose `getch` pops from a scripted key list (reuse the shape of `tools/replay.Recorder`):

```python
def test_death_screen_submits_once():
    calls = []
    keys = [ord("s"), ord("s"), ord("q")]
    death_screen(fake(keys), dead_game(), submit=lambda g, n, d: calls.append(n) or (True, "ok"))
    assert len(calls) == 1

def test_ask_name_filters_and_caps():   # typing "a b!c" + 20×"x" + Enter → "abc" + "x"*13
def test_ask_name_escape_cancels():     # Esc → None and nothing saved
def test_daily_game_has_date():         # Game(seed, daily_date="2026-12-16").daily_date == "2026-12-16"
```
Patch `leaderboard.CONFIG_PATH` to a temp file in these tests.

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** full suite → PASS, then `python3 -m deepdelve --selftest` → ok.
- [ ] **Step 5: Commit** `git commit -m "Daily seed mode and submit-from-death-screen"`

---

### Task 4: PocketBase collection and local server

**Files:** Create `server/pb_migrations/1765843200_runs.js`, `server/run-local.sh`, `server/README.md`; modify `.gitignore` (add `server/pb_data/`) · Test `tests/test_server.py`

**Interfaces:**
- Produces: collection `runs` with fields `name` (text, required, max 16), `seed` (number, required), `daily_date` (text, max 10), `actions` (text, required, max 200000), `claimed_depth` (number), `claimed_turns` (number), `version` (text, max 20), `status` (select: `pending`,`verified`,`rejected`, required), `verified_depth` (number), `reason` (text, max 100), plus autodate `created`.
- Rate limit: the migration enables `app.settings().rateLimits` with a rule `{label: "POST /api/collections/runs/records", maxRequests: 10, duration: 60}` and saves settings.
- Rules: `createRule = 'status = "pending" && verified_depth = 0 && reason = ""'`; `listRule`, `viewRule`, `updateRule`, `deleteRule` = `null` (superuser only).
- `run-local.sh`: `exec /home/matthew/pocketbase/pocketbase serve --http=127.0.0.1:8091 --dir=server/pb_data --migrationsDir=server/pb_migrations`; README documents creating the superuser with `pocketbase superuser upsert` and the server-PC steps from the spec.

- [ ] **Step 1: Write failing integration tests** (skipped with a clear reason if the binary is missing). `setUpClass` starts PocketBase on port `8091` with a temp `--dir`, creates a superuser via `superuser upsert test@example.com testpassword123`, waits for `/api/health`.

```python
def test_public_can_create_pending_run()          # POST payload from build_payload → 200
def test_public_cannot_create_verified_run()      # status "verified" → 400
def test_public_cannot_list_runs()                # GET list without auth → 403 (null listRule = superusers only)
def test_end_to_end_submit()                      # leaderboard.submit(game, "Tester", None, url=local) → (True, ...)
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_server -v` → FAIL (collection missing).
- [ ] **Step 3: Implement the migration** with `migrate((app) => { const c = new Collection({...}); app.save(c) }, (app) => { app.delete(app.findCollectionByNameOrId("runs")) })`.
- [ ] **Step 4: Run** → PASS; full suite → PASS.
- [ ] **Step 5: Commit** `git commit -m "PocketBase runs collection and local server script"`

---

### Task 5: Verifier and board builder

**Files:** Create `tools/verify_runs.py` · Test `tests/test_verify.py`

**Interfaces:**
- Consumes: `runlog.replay`, `runlog.daily_seed`, `leaderboard.valid_name`, `deepdelve.__version__`.
- Produces:
  - `Replayer = Callable[[str, int, str, str | None], tuple[int, int]]` — `(version, seed, actions, daily_date) -> (depth, turns)`; raises `LookupError` for an unknown version, `ValueError` for bad actions.
  - `local_replayer(repo: Path, cache: Path) -> Replayer`: current `__version__` → in-process `runlog.replay`; other versions → `git -C repo archive v{version}` extracted to `cache/v{version}` once, then `subprocess.run([sys.executable, "-I", "-c", SNIPPET, ...])` with `PYTHONPATH` set to that dir, printing `depth turns` as JSON.
  - `check_run(rec: dict, replayer: Replayer) -> tuple[str, int, str]` → `(status, verified_depth, reason)`; reasons: `unknown version`, `bad name`, `bad actions`, `wrong daily seed`, `claim mismatch`, `""` when verified.
  - `build_boards(verified: list[dict], today: str) -> dict` → `{"updated": iso, "current": __version__, "versions": {ver: {"all_time": [...50], "daily": {"date": today, "seed": int, "runs": [...50]}}}}`, versions ordered newest first; each row `{"name", "depth", "turns", "seed", "date"}`; sort by depth desc, then turns asc. The current version always appears, even with no runs.
  - `main()` CLI: env `PB_URL`, `PB_ADMIN_EMAIL`, `PB_ADMIN_PASSWORD`, `--out PATH` (default `docs/leaderboard.json`); authenticates at `/api/collections/_superusers/auth-with-password`, pages through `status="pending"`, PATCHes each, then fetches all `verified` runs and writes the JSON. Missing `PB_URL` → prints "PB_URL not set, skipping" and writes an empty board file if none exists; exit 0.

- [ ] **Step 1: Write failing tests** using real runs made with `Game` + `replay`:

```python
def test_verifies_honest_run()
def test_rejects_inflated_depth()       # claimed_depth + 1 → ("rejected", ..., "claim mismatch")
def test_rejects_unknown_version()     # version "1.0" with no tag → "unknown version"
def test_verifies_run_from_older_tag()  # in a temp git repo: tag v26.0 with a changed rule, run made with it verifies via archive, and fails if re-played with current code
def test_rejects_bad_name()
def test_rejects_wrong_daily_seed()     # daily_date "2026-12-16" with a different seed
def test_rejects_garbage_actions()      # "lzz" → "bad actions"
def test_best_run_per_name()            # 3 runs by "A" (2,5 and 5 with fewer turns) → one row, depth 5, fewer turns
def test_boards_are_per_version()       # runs on 26.1 and 26.2 → two version entries, newest first
def test_daily_board_only_today()
def test_end_to_end_with_local_server() # in tests/test_server.py: submit → main() → JSON contains the run
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** full suite → PASS.
- [ ] **Step 5: Commit** `git commit -m "Verifier: re-play pending runs and build leaderboard JSON"`

---

### Task 6: Leaderboard page and links

**Files:** Create `docs/leaderboard/index.html`; modify `tools/replay_template.html` (+ rebuild `docs/index.html` with `python3 tools/replay.py --seed 5`), `README.md` · No unit test; verification step below.

**Interfaces:**
- Consumes: `../leaderboard.json` with the `build_boards` shape. Missing file or empty lists → friendly "No runs yet — be the first: `deepdelve --daily`".

A version picker (select, newest first, default `current`) switches both tables. Same palette and fonts as the replay page (`--bg #0f0d12`, torch `#f2a93b`, JetBrains Mono / Pirata One / Spline Sans). Two sections: "Today's daily" (date + seed) and "All time". Rows: rank, name, depth as `Xm`, turns, seed with a Copy button. All values inserted with `textContent`. Links: back to the replay, to itch.io, to the repo.

- [ ] **Step 1:** Write the page and a sample `docs/leaderboard.json` **only in a temp dir** (the real file is generated; add `docs/leaderboard.json` to `.gitignore`).
- [ ] **Step 2: Verify** by serving `docs/` with the temp JSON copied in (`python3 -m http.server -d <tmp>`), opening it in the browser at 390px and 1280px widths: both tables render, a name like `<b>x` shows literally, Copy copies the seed; with no JSON the empty message shows.
- [ ] **Step 3:** Add "🏆 Leaderboard" links to the replay template and README (Play section: `deepdelve --daily` and how to submit). Rebuild `docs/index.html`.
- [ ] **Step 4: Commit** `git commit -m "Leaderboard page and links"`

---

### Task 7: Workflow, version bump, docs

**Files:** Create `.github/workflows/leaderboard.yml`; modify `deepdelve/__init__.py`, `pyproject.toml` (→ `0.3.0`), `README.md`

**Interfaces:**
- Consumes: `tools/verify_runs.py` CLI.
- Workflow: triggers `push` to `main`, `schedule: "*/15 * * * *"`, `workflow_dispatch`; `permissions: pages: write, id-token: write, contents: read`; steps: checkout with `fetch-depth: 0` (needs tags) → setup-python 3.12 → `python tools/verify_runs.py --out docs/leaderboard.json` with secrets as env → `actions/upload-pages-artifact@v3` (path `docs`) → `actions/deploy-pages@v4`. `concurrency: group: pages, cancel-in-progress: false`.

- [ ] **Step 1:** Write the workflow; validate YAML with `python3 -c "import yaml,sys; yaml.safe_load(open(sys.argv[1]))" .github/workflows/leaderboard.yml`.
- [ ] **Step 2:** Bump version to `26.1`; run full suite and `--selftest` → pass.
- [ ] **Step 3:** README: "Leaderboard" section (daily mode, submitting, boards per version, playing older versions from Releases, updates about every 15 minutes), a "Versions" note on the `year.update` scheme, and a short "Hosting the leaderboard" pointer to `server/README.md`.
- [ ] **Step 4: Commit** `git commit -m "Leaderboard workflow, v26.1, docs"`
- [ ] **Step 5 (needs the owner's OK, since it changes the live site): push, then switch Pages to Actions** with `gh api -X PUT repos/Stxrmoni/deepdelve/pages -f build_type=workflow`, wait for the workflow run, and confirm `https://stxrmoni.github.io/deepdelve/` and `/deepdelve/leaderboard/` both return 200 and the replay still plays.
