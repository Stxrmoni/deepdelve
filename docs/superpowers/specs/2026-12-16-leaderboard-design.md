# Deep Delve online leaderboard: design

## Why
Give players a reason to come back and compare runs. Depth is already the score; this makes it
public. First of five planned additions (leaderboard, co-op, chained co-op, heist, colony sim).

## Goals
- After death, a player can submit the run with a name.
- A public all-time board and a daily-seed board (everyone plays the same dungeon that day).
- Fake scores never appear: every run is re-played from its seed and keypresses before it counts.
- The game still works fully offline; submitting is optional.
- Built and tested locally now, then moved to the owner's server PC later by changing settings.

## Non-goals (v1)
- Accounts or passwords. A name is just a label.
- Showing your live rank inside the game. Verification is delayed, so the game says "submitted".
- Leaderboards for co-op modes (they come later).

## Anti-goals
- Anything that sends personal data. Only name, seed, keypresses, depth, turns and game version.
- A server that the website depends on directly: the site must stay up even if the server PC is off.

## Approaches considered
1. **PocketBase inbox + GitHub Action verifier** (chosen). PocketBase, which the owner already
   uses, only stores submissions. A scheduled Action re-plays them with the real Python code
   and publishes the boards. No Python server to run.
2. Python web server on the server PC that verifies instantly. Simpler data flow, but it means
   writing and securing a custom server, and the website would depend on it being online.
3. GitHub Issues as the inbox. No server at all, but every player would need a GitHub account.

## Design
**Recording.** `Game` keeps `actions`, a string with one character per command: `hjklyubn`
(moves), `.` (wait), `p` (potion). Every command is recorded, including ones that did nothing,
so re-playing is exact. The game is already deterministic: all randomness comes from
`Game.rng`, seeded once.

**Re-play.** `deepdelve/runlog.py` has `replay(seed, actions) -> Game`, which re-runs the commands
on a fresh `Game(seed)`. The verifier and the tests both use it.

**Daily seed.** `deepdelve --daily` uses a seed derived from the UTC date
(`sha256("deepdelve-daily-YYYY-MM-DD")`). Daily runs carry `daily_date`.

**Submitting.** On the death screen, `s` submits. It asks for a name once (1–16 letters, digits,
`_` or `-`), remembers it in `~/.deepdelve.json`, and POSTs JSON with `urllib` (no new
dependencies, 5-second timeout). With no server configured or no internet, it says so and the
game carries on. The server address comes from the `DEEPDELVE_SERVER` environment variable,
falling back to a constant in `deepdelve/leaderboard.py` that is set when the server goes live.

**Server (PocketBase).** One collection, `runs`: `name`, `seed`, `daily_date`, `actions`
(capped at 200,000 characters), `claimed_depth`, `claimed_turns`, `version`, `status`
(pending, verified or rejected), `verified_depth`, `reason`. Anyone can create a record, but
only as `pending` with no verified depth. Nobody but the superuser can list, read, edit or
delete. Defined as a PocketBase migration in `server/pb_migrations/` so the server PC gets
exactly the same setup.

**Verifier.** `tools/verify_runs.py` logs in as the PocketBase superuser, fetches pending runs and
re-plays each one. It marks a run **verified** only if the version matches the current game and
the re-played depth and turns match the claim, re-playing with that version's code. Otherwise it
marks it **rejected** with a reason (also for bad names, using a small blocked-word list). It then
writes `leaderboard.json` with boards **per version**: the best run per name for all time (top
50), and today's daily board (top 50).

**Publishing** *(my call, changed from the first sketch).* The board is published as a static
`leaderboard.json` on GitHub Pages, not read live from the server. The website keeps working
when the server PC is off, and the server never has to be reachable from browsers. GitHub
Pages switches from "deploy from /docs" to "deploy from Actions", so the workflow can add
the generated JSON without making a commit every 15 minutes.

**Workflow.** `.github/workflows/leaderboard.yml` runs every 15 minutes and by hand. It runs the
verifier, then deploys `docs/` plus `leaderboard.json` to Pages. Until the server is live, it
skips cleanly when the `PB_URL` secret is missing, so nothing breaks in the meantime.

**Leaderboard page.** `docs/leaderboard/index.html` in the same dark, torch-orange style as the
replay page. A version picker (newest first, defaulting to the newest) and two tables (all time,
today's daily), each row showing a seed you can copy to replay it. Linked from the README, the replay page and the links page.

## Constraints
- No new runtime dependencies for players (standard library only).
- **Every version keeps its own boards forever** (owner's decision). A run is re-played with the
  exact code of the version it was played on, taken from that version's git tag (`v26.1`, ...).
  Players can play an older release to get on that version's board. A run naming a version with
  no tag (and not the version being developed) is rejected as `unknown version`.
- **Version numbers are `year.update`** like Minecraft (owner's decision): `26.1`, `26.2`, then
  `27.1` in the next year. The year is the two-digit year of the release. Runs from 0.1.0/0.2.0
  can't be submitted (they didn't record keypresses).
- PocketBase's built-in rate limit is turned on for creating runs, so one connection can't flood it.
- The server must be reachable from GitHub Actions (for example via a Cloudflare Tunnel) when it
  goes live. Browsers never talk to it.

## Moving to the server PC later (owner)
1. Copy `server/` to the server PC and run PocketBase with `--migrationsDir server/pb_migrations`.
2. Make it reachable over HTTPS (Cloudflare Tunnel is free and needs no port forwarding).
3. Put that URL in `deepdelve/leaderboard.py`, and add repo secrets `PB_URL`, `PB_ADMIN_EMAIL`
   and `PB_ADMIN_PASSWORD`.
4. Release a new version so the `.exe` knows the server address.

## Left to the builder
The exact page layout, the wording on screen, and the blocked-word list.

## Server resource estimate (owner asked)
PocketBase idles at roughly 30–60 MB RAM and near-zero CPU; a Cloudflare Tunnel adds roughly
30–50 MB. Re-playing happens on GitHub, not the server. A typical run is about 1 KB, so 10,000
runs is about 10–20 MB of disk. These are estimates, not measurements on the owner's PC.
