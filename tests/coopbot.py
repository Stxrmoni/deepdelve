"""A reckless co-op bot, used to make real finished runs for the verifier tests.

Both players walk straight to the nearest key (then the stairs), fighting only what
blocks the way, so a run reaches a few levels and then ends in death.
"""

from deepdelve.coop import ACTIONS, CoopGame
from deepdelve.game import KEYS_NEEDED
from deepdelve.mapgen import distance_map


def play_bot(seed: int, max_rounds: int = 2000, daily_date: str | None = None,
             cls=CoopGame) -> CoopGame:
    g = cls(seed, daily_date=daily_date)

    def pick(i: int) -> str:
        p = g.players[i]
        if g.keys < KEYS_NEEDED:
            goals = [k for k, v in g.items.items() if v == "key"]
            goal = min(goals, key=lambda c: abs(c[0] - p.x) + abs(c[1] - p.y))
        else:
            goal = g.level.stairs
        dist = distance_map(g.level, goal)
        options = sorted(
            (dist.get((p.x + dx, p.y + dy), 999), c) for c, (dx, dy) in ACTIONS.items()
            if g.refusal(i, c) is None)
        return options[0][1] if options and options[0][0] <= dist.get((p.x, p.y), 999) else "."

    for _ in range(max_rounds):
        if g.dead:
            break
        g.play_round(pick)
    return g
