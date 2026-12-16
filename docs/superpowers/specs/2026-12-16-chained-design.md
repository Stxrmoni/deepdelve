# Deep Delve chained co-op: design

## Intent
Two players, one chain, one life. It plays like regular co-op, but you can't wander apart and you
live or die together. The owner picked option C: a tether, shared health, and a pull that gets
worse the further apart you are. One device only for now; online comes later with regular co-op.

## Decided with the owner
- Tether, shared health and a stronger pull when stretched (option C).
- Own leaderboard, like every mode.

## Rules (the builder's calls, for the owner to check)
- **Built on regular co-op.** Same rounds, keys, keys-shared, stairs-need-both, vision, controls and
  look. Everything below is what changes.
- **The chain follows the floor.** Distance is the number of steps to walk between the two
  players, not a straight line, so a wall between you counts as the long way round and nobody
  can get stuck behind a corner.
  - Up to 3 steps: slack, nothing happens.
  - 4 steps: taut. The chain strains: **1 shared HP** is lost at the end of each round it
    stays at 4.
  - 5 steps: fully stretched. **2 shared HP** at the end of each round.
  - A move that would take you to 6 steps or more is refused ("The chain is taut"), before
    it uses up your action. Moves that keep the distance the same or shorten it are always
    allowed, so you can always walk back together.
  - Strain can kill you, with "the chain" as the cause.
- **One life, one health bar.** Both players share a single HP pool. It starts at 30 and gains 4
  each level (a charm adds 3 more). Any monster hit on either player comes off the pool. When
  it hits 0 the run is over. There's no reviving.
- **Potions are shared.** One potion count for the pair. Either player can drink one and it heals
  the pool by 10.
- **Attack** is still each player's own (whetstones go to whoever grabs them).
- **Monsters:** 1.25 times the solo number, rounded. Fewer than regular co-op because there is
  only one health bar and you can't spread out.
- **Going down:** the same rule as co-op (both next to the stairs). The pool heals 40% of its
  maximum, as in solo.
- **Screen:** one HP bar for the pair, "CHAIN: 3/5" with a taut marker, and a line drawn of
  `:` tiles along the floor between the players.
- **Leaderboard:** the `chained` mode, with its own board next to Solo and Co-op, listed as
  "Star + Friend" with the same one-row-per-player rules as co-op. Re-played by the verifier
  from the seed and both players' keypresses.
- **Menu:** `[1] Solo`, `[2] Daily`, `[3] Co-op: one device`, `[4] Chained co-op: one device`,
  `[5] Online co-op (coming soon)`. `--chained` skips the menu.

- **One board per mode, however you play it.** Regular co-op and chained co-op each have one
  leaderboard. When online play arrives it counts on the same boards as one-device play: the
  verifier re-plays the keypresses and doesn't care which way they were typed.

## Approaches considered
1. **A `ChainedGame` subclass of `CoopGame`.** Picked: it reuses everything and only
   overrides the HP, the potions, the move check and the end of the round. Solo and regular
   co-op replays stay exactly the same.
2. **A "chained" option inside `CoopGame`.** Not picked: it puts "if chained" through every
   rule of regular co-op and risks changing its replays.
3. **Straight-line chain length.** Not picked: a wall between you could trap you both.

## Non-goals
Online play, more than two players, the chain blocking monsters, a pull that moves players.

## Open for the owner
- The numbers (chain of 5, strain 1 and 2 HP, pool 30 + 4 a level, 1.25 times the monsters)
  are first guesses. They're easy to change after playing.
