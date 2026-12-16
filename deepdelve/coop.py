"""Two-player co-op rules. Reuses the solo map, item and monster code.

A round: each living player takes one action (player 1 first), then the
monsters act once. Taking the stairs ends the round early. `play_round` is
used by the screen and by re-plays alike, so a recorded run always re-plays
the same way.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable

from .game import (KEYS_NEEDED, MONSTER_KINDS, NOTICE_RADIUS, POTION_HEAL, SIGHT_RADIUS, Game,
                   Monster, _DIR_KEY, depth_label, monster_count, scaled_stats)
from .mapgen import DIRS8, STAIRS, distance_map, generate

ACTIONS = {key: d for d, key in _DIR_KEY.items()}
MONSTER_FACTOR = 1.5  # monsters per level, compared with solo


@dataclass
class Player:
    name: str
    glyph: str
    x: int = 0
    y: int = 0
    max_hp: int = 20
    hp: int = 20
    attack: int = 2
    potions: int = 0
    dead: bool = False
    killed_by: str = ""


def _adjacent(ax: int, ay: int, bx: int, by: int) -> bool:
    return max(abs(ax - bx), abs(ay - by)) <= 1


class CoopGame(Game):
    mode = "coop"
    monster_factor = MONSTER_FACTOR

    def __init__(self, seed: int | None = None, daily_date: str | None = None,
                 names: tuple[str, str] = ("Player 1", "Player 2")):
        # Deliberately not calling Game.__init__: the state is per player here.
        self.seed = seed if seed is not None else random.randrange(2**32)
        self.daily_date = daily_date
        self.actions = ""
        self.rng = random.Random(self.seed)
        self.depth = 0
        self.keys = 0
        self.turns = 0
        self.kills = 0
        self.killed_by = ""  # what felled the last player to fall
        self.messages: list[str] = []
        self.players = [Player(names[0], "@"), Player(names[1], "&")]
        self.new_level()
        self.log("You stand at the entrance together. Find 5 keys, then take the stairs down.")

    # ----------------------------------------------------------------- state

    @property
    def dead(self) -> bool:
        return all(p.dead for p in self.players)

    @property
    def living(self) -> list[Player]:
        return [p for p in self.players if not p.dead]

    def player_at(self, x: int, y: int) -> Player | None:
        for p in self.living:
            if (p.x, p.y) == (x, y):
                return p
        return None

    # ----------------------------------------------------------------- setup

    def new_level(self) -> None:
        self.level = generate(self.rng, n_keys=KEYS_NEEDED)
        self.keys = 0
        self.items = {k: "key" for k in self.level.keys}
        self.monsters: list[Monster] = []
        self.explored: set[tuple[int, int]] = set()
        self.visible: set[tuple[int, int]] = set()
        sx, sy = self.level.start
        second = next(((sx + dx, sy + dy) for dx, dy in DIRS8
                       if self.level.walkable(sx + dx, sy + dy)
                       and self.level.tile(sx + dx, sy + dy) != STAIRS), (sx, sy))
        for p, (x, y) in zip(self.players, [(sx, sy), second]):
            p.x, p.y = x, y
        self._place_items()
        self._place_monsters()
        self.update_fov()

    def _place_monsters(self) -> None:
        count = round(monster_count(self.depth) * self.monster_factor)
        if count == 0:
            return
        kinds = [k for k in MONSTER_KINDS if k.min_depth <= self.depth]
        weights = [1 + k.min_depth for k in kinds]
        sx, sy = self.level.start
        cells = [c for c in self._free_cells() if max(abs(c[0] - sx), abs(c[1] - sy)) > 7]
        self.rng.shuffle(cells)
        for _ in range(min(count, len(cells))):
            kind = self.rng.choices(kinds, weights)[0]
            hp, dmg = scaled_stats(kind, self.depth)
            x, y = cells.pop()
            self.monsters.append(Monster(kind, x, y, hp, dmg))

    def _free_cells(self) -> list[tuple[int, int]]:
        taken = {(p.x, p.y) for p in self.players}
        return [c for c in super()._free_cells() if c not in taken]

    def update_fov(self) -> None:
        self.visible = set()
        r = SIGHT_RADIUS
        for p in self.living:
            for yy in range(p.y - r, p.y + r + 1):
                for xx in range(p.x - r, p.x + r + 1):
                    if (xx - p.x) ** 2 + (yy - p.y) ** 2 > r * r:
                        continue
                    if not (0 <= xx < self.level.width and 0 <= yy < self.level.height):
                        continue
                    if (xx, yy) not in self.visible and self._line_clear(p.x, p.y, xx, yy):
                        self.visible.add((xx, yy))
        self.explored |= self.visible

    # ---------------------------------------------------------------- actions

    def refusal(self, i: int, c: str) -> str | None:
        """Why action `c` would do nothing for player `i` right now, or None if it's fine."""
        p = self.players[i]
        if c not in ACTIONS and c not in ".p":
            raise ValueError(f"unknown action {c!r}")
        if p.dead:
            return f"{p.name} has fallen."
        if c == ".":
            return None
        if c == "p":
            if p.potions <= 0:
                return f"{p.name} has no potions."
            if p.hp >= p.max_hp:
                return f"{p.name} is already at full health."
            return None
        dx, dy = ACTIONS[c]
        nx, ny = p.x + dx, p.y + dy
        if self.monster_at(nx, ny):
            return None
        other = self.player_at(nx, ny)
        if other:
            return f"{other.name} is in the way."
        if not self.level.walkable(nx, ny):
            return "That's a wall."
        if self.level.tile(nx, ny) == STAIRS:
            if self.keys < KEYS_NEEDED:
                return f"The stairs are sealed. You have {self.keys}/{KEYS_NEEDED} keys."
            sx, sy = self.level.stairs
            for q in self.living:
                if q is not p and not _adjacent(q.x, q.y, sx, sy):
                    return f"Wait for {q.name} at the stairs."
        return None

    def _destination(self, i: int, c: str) -> tuple[int, int]:
        """Where player i ends up after action c (their own tile if they don't move)."""
        p = self.players[i]
        if c not in ACTIONS:
            return p.x, p.y
        dx, dy = ACTIONS[c]
        nx, ny = p.x + dx, p.y + dy
        if (self.monster_at(nx, ny) or self.player_at(nx, ny) or not self.level.walkable(nx, ny)
                or self.level.tile(nx, ny) == STAIRS):
            return p.x, p.y
        return nx, ny

    def refusal_after(self, i: int, c: str, chosen: dict) -> str | None:
        """Like refusal(), but for player 2 once player 1 has picked: player 1 moves first,
        so what's checked is the board after their move."""
        why = self.refusal(i, c)
        if why or i == 0 or 0 not in chosen or c not in ACTIONS:
            return why
        p = self.players[i]
        dx, dy = ACTIONS[c]
        if (p.x + dx, p.y + dy) == self._destination(0, chosen[0]) != (self.players[0].x,
                                                                       self.players[0].y):
            return f"{self.players[0].name} is moving there."
        return None

    def play_round(self, get_action: Callable[[int], str]) -> None:
        """Each living player acts in turn (get_action(i) gives player i's action), then
        the monsters act. Going down the stairs ends the round."""
        if self.dead:
            return
        for i, p in enumerate(self.players):
            if p.dead:
                continue
            c = get_action(i)
            went_down = self._apply(i, c)
            self.actions += c
            if went_down:
                return
        self.turns += 1
        self.update_fov()
        self._monsters_act()

    def _apply(self, i: int, c: str) -> bool:
        """Do player i's action. Returns True if it took everyone downstairs."""
        why = self.refusal(i, c)
        if why is not None:
            # Player 1 acting first can make player 2's picked action pointless.
            self.log(why)
            return False
        p = self.players[i]
        if c == ".":
            return False
        if c == "p":
            p.potions -= 1
            healed = min(POTION_HEAL, p.max_hp - p.hp)
            p.hp += healed
            self.log(f"{p.name} drinks a potion and recovers {healed} HP.")
            return False
        dx, dy = ACTIONS[c]
        nx, ny = p.x + dx, p.y + dy
        target = self.monster_at(nx, ny)
        if target:
            self._attack(p, target)
            return False
        if self.level.tile(nx, ny) == STAIRS:
            self.descend()
            return True
        p.x, p.y = nx, ny
        self._pick_up(p)
        return False

    def descend(self) -> None:
        self.depth += 1
        self.new_level()
        for p in self.players:
            p.max_hp += 3
            if self.depth % 2 == 0:
                p.attack += 1
            if p.dead:
                p.dead, p.killed_by = False, ""
                p.hp = p.max_hp // 2
                self.log(f"{p.name} gets back up, shaken but alive.")
            else:
                p.hp += min(p.max_hp - p.hp, round(p.max_hp * 0.4))
        self.log(f"You descend to {depth_label(self.depth)}. It feels colder here.")

    def _pick_up(self, p: Player) -> None:
        kind = self.items.pop((p.x, p.y), None)
        if kind == "key":
            self.keys += 1
            self.log(f"{p.name} finds a key! ({self.keys}/{KEYS_NEEDED})")
            if self.keys == KEYS_NEEDED:
                self.log("The stairs unseal. Meet at the stairs to go down.")
                self.explored.add(self.level.stairs)
        elif kind == "potion":
            p.potions += 1
            self.log(f"{p.name} picks up a healing potion.")
        elif kind == "whetstone":
            p.attack += 1
            self.log(f"A whetstone! {p.name}'s attack grows to {p.attack}.")
        elif kind == "charm":
            p.max_hp += 3
            p.hp += 3
            self.log(f"A charm warms in {p.name}'s hand. Max HP is now {p.max_hp}.")

    # ----------------------------------------------------------------- combat

    def _attack(self, p: Player, m: Monster) -> None:
        m.aware = True
        dmg = self.rng.randint(p.attack, p.attack + 2)
        m.hp -= dmg
        if m.hp <= 0:
            self.monsters.remove(m)
            self.kills += 1
            self.log(f"{p.name} slays the {m.name}.")
        else:
            self.log(f"{p.name} hits the {m.name} for {dmg}.")

    def _monster_attacks_player(self, m: Monster, p: Player) -> None:
        dmg = self.rng.randint(max(1, m.dmg - 1), m.dmg + 1)
        p.hp -= dmg
        self.log(f"The {m.name} hits {p.name} for {dmg}.")
        if p.hp <= 0:
            p.hp, p.dead, p.killed_by = 0, True, m.name
            self.killed_by = m.name
            self.log(f"{p.name} falls at {depth_label(self.depth)}, killed by a {m.name}.")

    def _maps(self) -> dict[int, dict]:
        return {id(p): distance_map(self.level, (p.x, p.y)) for p in self.living}

    def walk_distance(self, p: Player, m: Monster) -> int:
        return distance_map(self.level, (p.x, p.y)).get((m.x, m.y), 999)

    def target_for(self, m: Monster, maps: dict | None = None) -> Player | None:
        """The living player nearest to `m` by walking distance (player 1 wins ties)."""
        maps = maps if maps is not None else self._maps()
        best, best_d = None, None
        for p in self.living:
            d = maps[id(p)].get((m.x, m.y), 999)
            if best is None or d < best_d:
                best, best_d = p, d
        return best

    def _monsters_act(self) -> None:
        maps = self._maps()
        for m in list(self.monsters):
            if not m.aware:
                near = min((maps[id(p)].get((m.x, m.y), 99) for p in self.living), default=99)
                if (m.x, m.y) in self.visible and near <= NOTICE_RADIUS:
                    m.aware = True
                else:
                    continue
            m.energy += m.kind.speed
            while m.energy >= 1 and not self.dead:
                m.energy -= 1
                target = self.target_for(m, {id(p): maps[id(p)] for p in self.living})
                if target is None:
                    break
                if _adjacent(m.x, m.y, target.x, target.y):
                    self._monster_attacks_player(m, target)
                else:
                    self._step_toward(m, maps[id(target)])
            if self.dead:
                break

    def _step_toward(self, m: Monster, dist: dict) -> None:
        here = dist.get((m.x, m.y))
        if here is None:
            return
        best, best_d = None, here
        for dx, dy in DIRS8:
            nxt = (m.x + dx, m.y + dy)
            d = dist.get(nxt)
            if d is None or d >= best_d:
                continue
            if self.player_at(*nxt) or self.monster_at(*nxt) or self.level.tile(*nxt) == STAIRS:
                continue
            best, best_d = nxt, d
        if best:
            m.x, m.y = best
