"""Chained co-op: regular co-op, but tethered and sharing one life.

The two players share one health pool and one potion count. They are joined by a chain
that follows the floor: the further apart they are (in steps of walking), the more it
strains the pool, and they can't go further than CHAIN_MAX steps apart.
"""

from __future__ import annotations

from .coop import ACTIONS, CoopGame, Player, _adjacent
from .game import KEYS_NEEDED, POTION_HEAL, depth_label
from .mapgen import STAIRS, distance_map

START_HP = 30
HP_PER_LEVEL = 4
CHAIN_MAX = 5
STRAIN_AT_4 = 1
STRAIN_AT_5 = 2


class ChainedGame(CoopGame):
    mode = "chained"
    monster_factor = 1.25

    def __init__(self, seed=None, daily_date=None, names=("Player 1", "Player 2")):
        self.max_hp = START_HP
        self.hp = START_HP
        self.potions = 0
        self.over = False
        self.killed_by = ""
        super().__init__(seed, daily_date=daily_date, names=names)
        self.killed_by = ""

    @property
    def dead(self) -> bool:
        return self.over

    # ------------------------------------------------------------------ chain

    def chain_distance(self) -> int:
        """Steps of walking between the two players."""
        a, b = self.players
        return distance_map(self.level, (a.x, a.y)).get((b.x, b.y), 99)

    def chain_path(self) -> list[tuple[int, int]]:
        """The floor tiles strictly between the two players, along the shortest walk."""
        a, b = self.players
        dist = distance_map(self.level, (a.x, a.y))
        here, path = (b.x, b.y), []
        while dist.get(here, 0) > 1:
            here = min(((here[0] + dx, here[1] + dy) for dx, dy in ACTIONS.values()
                        if (here[0] + dx, here[1] + dy) in dist),
                       key=lambda c: dist[c])
            path.append(here)
        return path

    def _strain(self) -> None:
        d = self.chain_distance()
        cost = STRAIN_AT_5 if d >= CHAIN_MAX else STRAIN_AT_4 if d == CHAIN_MAX - 1 else 0
        if cost:
            self.log("The chain strains." if cost == STRAIN_AT_4 else "The chain is stretched to its limit!")
            self._hurt(cost, "chain")

    def _hurt(self, dmg: int, cause: str) -> None:
        self.hp -= dmg
        if self.hp <= 0:
            self.hp, self.over, self.killed_by = 0, True, cause
            by = "the chain" if cause == "chain" else f"a {cause}"
            self.log(f"You fall together at {depth_label(self.depth)}, killed by {by}.")

    # ------------------------------------------------------------------ rules

    def refusal(self, i: int, c: str) -> str | None:
        if c not in ACTIONS and c not in ".p":
            raise ValueError(f"unknown action {c!r}")
        if c == "p":
            if self.potions <= 0:
                return "You have no potions."
            if self.hp >= self.max_hp:
                return "You are already at full health."
            return None
        why = super().refusal(i, c)
        if why or c == ".":
            return why
        p = self.players[i]
        dx, dy = ACTIONS[c]
        nx, ny = p.x + dx, p.y + dy
        if self.monster_at(nx, ny) or self.level.tile(nx, ny) == STAIRS:  # attacks and the stairs don't move you
            return None
        other = self.players[1 - i]
        if distance_map(self.level, (other.x, other.y)).get((nx, ny), 99) > CHAIN_MAX:
            return "The chain is taut."
        return None

    def refusal_after(self, i: int, c: str, chosen: dict) -> str | None:
        why = super().refusal_after(i, c, chosen)
        if why or i == 0 or 0 not in chosen or c not in ACTIONS:
            return why
        p = self.players[i]
        dx, dy = ACTIONS[c]
        target = (p.x + dx, p.y + dy)
        if self.monster_at(*target) or self.level.tile(*target) == STAIRS:
            return None
        first = self._destination(0, chosen[0])
        if distance_map(self.level, first).get(target, 99) > CHAIN_MAX:
            return "The chain is taut."
        return None

    def _apply(self, i: int, c: str) -> bool:
        if c == "p" and self.refusal(i, c) is None:
            healed = min(POTION_HEAL, self.max_hp - self.hp)
            self.potions -= 1
            self.hp += healed
            self.log(f"{self.players[i].name} drinks a potion and the pair recover {healed} HP.")
            return False
        return super()._apply(i, c)

    def play_round(self, get_action) -> None:
        before = self.turns
        super().play_round(get_action)
        if self.turns > before and not self.dead:
            self._strain()

    def descend(self) -> None:
        self.depth += 1
        self.new_level()
        self.max_hp += HP_PER_LEVEL
        for p in self.players:
            if self.depth % 2 == 0:
                p.attack += 1
        self.hp += min(self.max_hp - self.hp, round(self.max_hp * 0.4))
        self.log(f"You descend to {depth_label(self.depth)}. It feels colder here.")

    def _pick_up(self, p: Player) -> None:
        kind = self.items.get((p.x, p.y))
        if kind == "potion":
            del self.items[(p.x, p.y)]
            self.potions += 1
            self.log(f"{p.name} picks up a healing potion.")
        elif kind == "charm":
            del self.items[(p.x, p.y)]
            self.max_hp += 3
            self.hp += 3
            self.log(f"A charm warms in {p.name}'s hand. Max HP is now {self.max_hp}.")
        else:
            super()._pick_up(p)

    def _monster_attacks_player(self, m, p: Player) -> None:
        dmg = self.rng.randint(max(1, m.dmg - 1), m.dmg + 1)
        self.log(f"The {m.name} hits {p.name} for {dmg}.")
        self._hurt(dmg, m.name)
