# Leaderboard server

The leaderboard server is a [PocketBase](https://pocketbase.io) app with one collection, `runs`.
Players' games post finished runs to it. A GitHub Action (`.github/workflows/leaderboard.yml`)
logs in as a superuser every 15 minutes. It re-plays each new run, marks it verified or
rejected, and publishes the boards to GitHub Pages.

The server only stores runs. It doesn't re-play them, so it needs very little:

- about 30–60 MB of RAM
- almost no CPU
- about 1 KB of disk per run

## What's here

| File | What it is |
|---|---|
| `pb_migrations/1765843200_runs.js` | Creates the `runs` collection and its rules, and turns on a rate limit of 10 new runs per minute per address. |
| `pb_migrations/1765929600_accounts.js` | Accounts. `players` holds claimed names (unique regardless of case) with hashes of each owner's key and recovery code. `recoveries` is an inbox for moving a name to a new computer. Also adds `key` to `runs`. Rate limit of 5 per minute per address on each. |
| `pb_migrations/1766016000_coop.js` | Co-op. Adds `mode` (solo or co-op) and `partner` to `runs`. Older games send neither, which counts as solo. |
| `pb_migrations/1766102400_chained.js` | Chained co-op. Lets `mode` be `chained` too. |
| `pb_migrations/1766188800_hardcore.js` | Hardcore mode. Lets `mode` be `hardcore` too. |
| `pb_migrations/1766275200_achievements.js` | Achievements. Run stats, a `flair` per player, and an `equips` inbox. |
| `pb_migrations/1766361600_online_coop.js` | Online co-op. `rooms` (seed and mode of a room, listable only with its exact code) and `room_events` (append-only joins, picks, pings and leaves, listable only by room). Rate limits on creating both and on listing events. The verifier deletes rooms older than 6 hours. |
| `run-local.sh` | Starts a development server on `127.0.0.1:8091`, with its data in `server/pb_data/`. That folder isn't committed. |

Only hashes of keys and recovery codes are kept. The verifier wipes the raw key from each run
and the raw code from each recovery once it has checked them. Before checking runs, it applies
recoveries: if the code matches, the name's key changes to the new computer's.

The `players` and `recoveries` rules: anyone can add one (a recovery only as `pending`), and only
a superuser can read or change them.

The `runs` rules:

- Anyone can add a run, but only with `status = "pending"` and an empty `verified_depth` and
  `reason`.
- Nobody but a superuser can list, view, change or delete runs.

## Run it locally

```bash
./server/run-local.sh superuser upsert you@example.com 'a-long-password'   # once
./server/run-local.sh                                                       # start it
```

Then point the game and the verifier at it:

```bash
DEEPDELVE_SERVER=http://127.0.0.1:8091 python3 -m deepdelve --daily
PB_URL=http://127.0.0.1:8091 PB_ADMIN_EMAIL=you@example.com PB_ADMIN_PASSWORD='a-long-password' \
  python3 tools/verify_runs.py --out /tmp/leaderboard.json
```

## Move it to the server PC

1. **Install PocketBase.** Download it from https://pocketbase.io/docs/ for the server PC's
   system (version 0.40 or newer). Copy this repo's `server/pb_migrations` folder next to it.
2. **Make the superuser.** Run this on the server PC. Pick your own email and a long,
   unique password.

   ```bash
   ./pocketbase superuser upsert you@example.com 'a-long-unique-password' --migrationsDir=pb_migrations
   ```

3. **Start it.**

   ```bash
   ./pocketbase serve --http=127.0.0.1:8091 --migrationsDir=pb_migrations
   ```

   To keep it running after a restart, use a systemd service on Linux, or Task Scheduler or
   NSSM on Windows.
4. **Give it a public address** so players and GitHub can reach it, without opening ports on
   your router. Either option works:
   - **Cloudflare Tunnel** (needs a domain on Cloudflare): a named tunnel pointing at
     `http://localhost:8091`.
   - **Tailscale Funnel** (no domain needed): `tailscale funnel 8091`. It gives you an address
     like `https://yourpc.tailXXXX.ts.net`.

   Use a fixed address, not a temporary one. The game has the address built in.
   Anyone can open the admin dashboard at `/_/`, so the superuser password must be strong.

   **Then tell PocketBase who the real players are.** Behind a tunnel, every request seems to
   come from the tunnel itself. Without this step, the 10-runs-a-minute limit is shared by all
   players at once. In the dashboard, open Settings → Application → **User IP proxy headers**
   and add the header your tunnel sends:
   - `CF-Connecting-IP` for Cloudflare Tunnel
   - `X-Forwarded-For` for Tailscale Funnel

   Only do this while PocketBase listens on `127.0.0.1`, as above. If it's reachable directly,
   players could fake that header.
5. **Add the GitHub secrets.** In the repo, open Settings → Secrets and variables → Actions,
   and add:
   - `PB_URL`: the public address
   - `PB_ADMIN_EMAIL`: the superuser email
   - `PB_ADMIN_PASSWORD`: the superuser password
6. **Release the game.** Set `DEFAULT_SERVER` in `deepdelve/leaderboard.py` to the public
   address, then tag a release (for example `v26.1`). Players need that release to submit.

## Older versions

Every version has its own board. To re-play a run from an older version, the verifier checks
out that version's git tag (`v26.1`, `v26.2`, ...). So **always tag releases**. Without a tag,
runs from that version are rejected as `unknown version`.
