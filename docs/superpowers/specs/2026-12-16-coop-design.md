# Deep Delve regular co-op: design

## Intent
Two people descend together. The owner wants both ways to play from the menu: one device
(two players, one keyboard) and online with a room code. This design covers the shared rules
and one-device play. Online play uses the same rules, but needs the owner's server, so it is
built once that server is up. Chained co-op comes later as its own mode.

## Decided with the owner
- **Menu:** Solo, Daily, Co-op on one device, and Co-op online (room code). The online option
  shows "coming soon" until the server exists.
- **When a player dies (option A):** the fallen player watches. When the partner takes the
  stairs, both go down, and the fallen player comes back with half health. The run ends when
  both are dead.
- **Separate co-op leaderboards.** Each mode gets its own board.

## Approaches considered
1. **A separate `CoopGame` in `deepdelve/coop.py`.** Picked. It reuses the map, items and
   monster code, so the solo `Game`, and every solo re-play, stays exactly the same.
2. **Make `Game` support any number of players.** Not picked: it changes the solo code path and
   risks solo re-plays drifting.
3. **Two separate `Game`s sharing a map.** Not picked: monsters and keys can't be shared
   cleanly.

## Rules (the builder's calls, from the design the owner approved)
- **Rounds.** Each living player picks one action, then the actions resolve in order: player 1,
  then player 2, then the monsters act once. One round is one turn.
  - Moves that would do nothing are refused before they count, so they don't use up your
    action. These are walking into a wall, sealed stairs, stairs while your partner isn't
    close, and drinking a potion with none or at full health.
- **Keys.** The 5 keys are shared, and either player can pick them up.
  - A player who steps onto the unsealed stairs takes everyone down, but only if every living
    partner is within 1 tile of the stairs. Otherwise they get "Wait for <name> at the stairs."
  - Going down ends the round.
- **Items.** Potions, whetstones and charms belong to whoever picks them up. Each player's
  health and attack grow when you go down, the same as in solo.
- **Monsters.** There are 1.5× the solo number (rounded).
  - A monster notices you if either player can see it.
  - It chases and attacks whichever living player is nearest by walking distance. Ties go to
    player 1.
- **Vision.** The two players' views are combined. You see what either of you can see.
- **Look.** Player 1 is `@` (cyan) and player 2 is `&` (yellow). The whetstone's symbol
  changes from `/` to `|` in co-op, and `&` stays for player 2. The charm becomes `*` in
  co-op.
- **Recording.** `CoopGame.actions` holds one character for each action actually taken, in
  the order they resolve. Re-playing reads one character per living player each round, and
  stops early if the round ended by going down. Both the UI and the re-play use the same
  `play_round` function, so they can't disagree.
- **Controls on one device.**
  - Player 1: `w a s d` to move, `q e z c` for diagonals, `f` to wait, `r` to drink a potion.
  - Player 2: arrow keys to move, numpad `7 9 1 3` for diagonals, `0` or `.` to wait, `p` to
    drink a potion. `Enter` also waits.
  - A small "waiting for…" marker shows whose action is still needed.
- **Leaderboard.**
  - Runs gain a `mode` field (`solo` or `coop`) and a `partner` field.
  - The verifier re-plays each run in its mode.
  - Boards are kept per version and per mode. The page has Solo and Co-op tabs.
  - A co-op row shows `Star + Bob`. Only the submitter's name is checked against an account.
    The partner name is typed at the start and only has to pass the name rules. Online
    co-op will check both names later.
- **Daily.** Co-op can play the daily seed too, and it goes on the co-op daily board.

## Online play and the leaderboard
Online co-op will use the same leaderboard as one-device co-op (decided with the owner on
2026-12-16). Runs have no "device" field, and the verifier re-plays them the same way.

## Non-goals
- Online play (not until the server is up).
- More than 2 players.
- Chained co-op.
- Friendly fire.
