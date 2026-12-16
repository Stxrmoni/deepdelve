# Online co-op (design)

Two players on two computers play co-op or chained co-op over the Deep Delve server
(PocketBase, `DEFAULT_SERVER`). Approved approach: **PocketBase as the relay, lockstep play**.
Rule from the owner: **if either player leaves, the run quits** (both screens say so; nothing is submitted).

## Goals / non-goals
- Goals: same rules and same boards as one-device co-op/chained; no new server program or port;
  cheating still caught by the existing replay check; old rooms cleaned up.
- Non-goals: phone version (stays one-device), spectators, more than 2 players, chat, rejoining a quit run.

## How it works
Both computers run the real `CoopGame`/`ChainedGame` from the same seed. Only the players' *picks*
cross the network (one character per player per round). The map is never sent.

Round order matches `choose_round`/`play_round`: slot 0 (host, "@") picks first, then slot 1 (guest, "&")
picks with `game.refusal_after(1, c, {0: pick0})`. Each client posts its own pick and waits for the
partner's. When both picks are known both call `game.play_round(lambda i: chosen[i])`. A dead player
skips picking (its slot sends nothing). The submitted run is the usual co-op `actions` string.

## Data model (append-only; no update/delete rules for clients)
`rooms`: `code` (text, 5 chars from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789`, unique), `seed` (number),
`mode` (select coop|chained), `daily_date` (text, "" or YYYY-MM-DD), `host` (text, valid player name).
`room_events`: `room` (text = room code), `slot` (number 0|1), `kind` (select join|pick|ping|leave),
`round` (number >= 0), `action` (text: one of `hjklyubn.p` for pick, else ""), `name` (text, for join).

Rules: `rooms` create open to anyone (with field validation) and list only when
`code = @request.query.code` (so codes cannot be enumerated); `room_events` create open (validated:
kind/slot/action/name patterns) and list only when `room = @request.query.room`; no client update/delete.
Rate limits (like the existing `equips:create` one): rooms:create, room_events:create, room_events:list.
Server-side purge of rooms/events older than 6 hours is done by the verifier (`tools/verify_runs.py`,
which already logs in as superuser every 15 minutes).

## Client behaviour (`deepdelve/online.py`, stdlib `urllib` only, injectable `opener` like `leaderboard.py`)
- Host: create room (random code + seed, or the daily seed), show the code, wait for a `join` event.
- Guest: enter code, fetch room, post `join` with their name.
- Polling about once a second. Each client posts `ping` every ~10 s.
- **Partner left** = a `leave` event from the partner, or no event of any kind from the partner for 60 s.
  Esc/quit sends `leave`. On partner left: message "Your partner left. Run ended.", back to the menu,
  nothing submitted.
- Network errors: retry for the same 60 s window, then treat as partner left (message says connection lost).
- Names: the player's saved leaderboard name if any, otherwise typed (same validation `valid_name`).
- Submission after death: each player may submit their own run with their own account, exactly as
  one-device co-op does now (`partner` = the other player's name).

## Public API the UI uses (contract)
```
class RoomError(Exception)          # bad code, room full, server problem; str() is player-readable
class PartnerLeft(Exception)        # partner left / timed out; str() is player-readable

class Room:
    code: str; seed: int; mode: str; daily_date: str | None
    slot: int                       # 0 = host, 1 = guest
    names: list[str]                # [host, guest]; guest is "" until joined

def create_room(name, mode, daily_date=None, url=None, opener=...) -> Room        # host
def join_room(code, name, url=None, opener=...) -> Room                           # guest
Room.wait_for_guest(tick=None) -> str      # host; blocks; tick() called ~1/s so the UI can redraw/abort; raises PartnerLeft on cancel (tick returns False)
Room.send_pick(round, action)              # post my pick
Room.wait_pick(round, tick=None) -> str    # partner's pick for that round; raises PartnerLeft
Room.ping()                                # called by wait_pick automatically; safe to call anytime
Room.leave()                               # best effort, never raises
```
`ui.py`: start menu item "Online co-op" (replaces "Online coming soon"): host or join, then the co-op
screen reusing `draw_coop`, with a "waiting for <name>..." line while the partner picks.

## Review focus (tests must cover)
Codes cannot be listed; bad code, full room (third joiner rejected: a second `join` is refused client-side
and invalid server-side if feasible), junk actions/names rejected by the server, partner timeout and
leave handling with a fake clock, both clients reach identical game state from identical picks, a
`refusal_after` conflict (P2 walking where P1 moves) is re-asked not consumed, daily room uses the daily seed.
