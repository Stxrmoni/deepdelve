"""Game rules. No curses in here, so everything is easy to test."""

from __future__ import annotations

import random
from dataclasses import dataclass

from .mapgen import DIRS8, STAIRS, Level, distance_map, generate

KEYS_NEEDED = 5
METERS_PER_LEVEL = 100
SIGHT_RADIUS = 9
NOTICE_RADIUS = 8
POTION_HEAL = 10


@dataclass(frozen=True)
class MonsterKind:
    name: str
    glyph: str
    min_depth: int  # level number (1 = 100m) where it first appears
    hp: int
    dmg: int
    speed: float  # moves per player turn


MONSTER_KINDS = [
    MonsterKind("rat", "r", 1, 4, 2, 1.0),
    MonsterKind("bat", "b", 2, 5, 2, 2.0),
    MonsterKind("goblin", "g", 3, 8, 3, 1.0),
    MonsterKind("skeleton", "s", 4, 10, 4, 1.0),
    MonsterKind("ogre", "O", 6, 24, 7, 0.5),
    MonsterKind("wraith", "W", 8, 14, 6, 1.5),
    MonsterKind("demon", "D", 10, 30, 9, 1.0),
]


@dataclass
class Monster:
    kind: MonsterKind
    x: int
    y: int
    hp: int
    dmg: int
    aware: bool = False
    energy: float = 0.0

    @property
    def name(self) -> str:
        return self.kind.name


def depth_label(depth: int) -> str:
    return "Entrance" if depth == 0 else f"{depth * METERS_PER_LEVEL}m"


def monster_count(depth: int) -> int:
    return 0 if depth == 0 else min(2 + depth, 20)


def scaled_stats(kind: MonsterKind, depth: int) -> tuple[int, int]:
    hp = max(1, round(kind.hp * (1 + 0.08 * depth)))
    dmg = max(1, round(kind.dmg * (1 + 0.05 * depth)))
    return hp, dmg


# One character per direction, used to record runs so they can be re-played.
_DIR_KEY = {
    (-1, 0): "h", (0, 1): "j", (0, -1): "k", (1, 0): "l",
    (-1, -1): "y", (1, -1): "u", (-1, 1): "b", (1, 1): "n",
}


class Game:
    mode = "solo"
    start_depth = 0  # hardcore starts deeper...
    depth_step = 1   # ...and skips levels on every staircase
    count_factor = 1.0   # how many monsters, relative to the normal count
    stat_factor = 1.0    # monster hp and damage, relative to normal
    potion_factor = 1.0  # how many potions lie around
    notice_radius = NOTICE_RADIUS

    def __init__(self, seed: int | None = None, daily_date: str | None = None):
        self.seed = seed if seed is not None else random.randrange(2**32)
        self.daily_date = daily_date
        self.actions = ""  # every command, in order; see deepdelve.runlog
        self.rng = random.Random(self.seed)
        self.depth = self.start_depth
        self.max_hp = 20
        self.hp = self.max_hp
        self.attack = 2
        self.potions = 0
        self.keys = 0
        self.turns = 0
        self.kills = 0
        self.dead = False
        self.killed_by = ""
        self.potions_drunk = 0  # these three feed achievements (see achievements.py)
        self.damage_taken = 0
        self.lowest_hp = self.max_hp  # lowest HP while still alive
        self.level_damage = 0  # damage taken on this level
        self.clean_streak = 0  # levels in a row cleared without damage
        self.best_clean = 0
        self.messages: list[str] = []
        self.new_level()
        self.log("You stand at the entrance. Find 5 keys, then take the stairs down.")

    # ----------------------------------------------------------------- setup

    def log(self, text: str) -> None:
        self.messages.append(text)
        del self.messages[:-50]

    def new_level(self) -> None:
        self.level: Level = generate(self.rng, n_keys=KEYS_NEEDED)
        self.px, self.py = self.level.start
        self.keys = 0
        self.items: dict[tuple[int, int], str] = {k: "key" for k in self.level.keys}
        self.monsters: list[Monster] = []
        self.explored: set[tuple[int, int]] = set()
        self.visible: set[tuple[int, int]] = set()
        self._place_items()
        self._place_monsters()
        self.update_fov()

    def _free_cells(self) -> list[tuple[int, int]]:
        taken = set(self.items) | {self.level.start, self.level.stairs}
        taken |= {(m.x, m.y) for m in self.monsters}
        cells = []
        for room in self.level.rooms:
            cells.extend(c for c in room.cells() if c not in taken)
        return cells

    def _place_items(self) -> None:
        cells = self._free_cells()
        self.rng.shuffle(cells)
        n_potions = 1 if self.depth == 0 else 2 + self.depth // 4
        if self.potion_factor != 1.0:
            n_potions = max(1, round(n_potions * self.potion_factor))
        wanted = ["potion"] * n_potions
        if self.depth > 0 and self.rng.random() < 0.4:
            wanted.append(self.rng.choice(["whetstone", "charm"]))
        for kind in wanted:
            if cells:
                self.items[cells.pop()] = kind

    def _place_monsters(self) -> None:
        count = round(monster_count(self.depth) * self.count_factor)
        if count == 0:
            return
        kinds = [k for k in MONSTER_KINDS if k.min_depth <= self.depth]
        weights = [1 + k.min_depth for k in kinds]
        sx, sy = self.level.start
        cells = [
            c for c in self._free_cells() if max(abs(c[0] - sx), abs(c[1] - sy)) > 7
        ]
        self.rng.shuffle(cells)
        for _ in range(min(count, len(cells))):
            kind = self.rng.choices(kinds, weights)[0]
            hp, dmg = scaled_stats(kind, self.depth)
            if self.stat_factor != 1.0:
                hp, dmg = round(hp * self.stat_factor), round(dmg * self.stat_factor)
            x, y = cells.pop()
            self.monsters.append(Monster(kind, x, y, hp, dmg))

    # ----------------------------------------------------------------- vision

    def _line_clear(self, x0: int, y0: int, x1: int, y1: int) -> bool:
        """True if nothing opaque lies strictly between the two points."""
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx - dy
        x, y = x0, y0
        while (x, y) != (x1, y1):
            if (x, y) != (x0, y0) and not self.level.walkable(x, y):
                return False
            e2 = 2 * err
            if e2 > -dy:
                err -= dy
                x += sx
            if e2 < dx:
                err += dx
                y += sy
        return True

    def update_fov(self) -> None:
        self.visible = set()
        r = SIGHT_RADIUS
        for yy in range(self.py - r, self.py + r + 1):
            for xx in range(self.px - r, self.px + r + 1):
                if (xx - self.px) ** 2 + (yy - self.py) ** 2 > r * r:
                    continue
                if not (0 <= xx < self.level.width and 0 <= yy < self.level.height):
                    continue
                if self._line_clear(self.px, self.py, xx, yy):
                    self.visible.add((xx, yy))
        self.explored |= self.visible

    # ---------------------------------------------------------------- actions

    def monster_at(self, x: int, y: int) -> Monster | None:
        for m in self.monsters:
            if m.x == x and m.y == y:
                return m
        return None

    def move_player(self, dx: int, dy: int) -> bool:
        """Try to move or attack. Returns True if a turn was spent."""
        key = _DIR_KEY.get((dx, dy))
        if key is None:
            raise ValueError(f"not a direction: {(dx, dy)}")
        if self.dead:
            return False
        self.actions += key
        nx, ny = self.px + dx, self.py + dy
        target = self.monster_at(nx, ny)
        if target:
            self._player_attacks(target)
            self._end_turn()
            return True
        if not self.level.walkable(nx, ny):
            return False
        if self.level.tile(nx, ny) == STAIRS:
            if self.keys < KEYS_NEEDED:
                self.log(f"The stairs are sealed. You have {self.keys}/{KEYS_NEEDED} keys.")
                return False
            self.descend()
            return True
        self.px, self.py = nx, ny
        self._pick_up()
        self._end_turn()
        return True

    def wait(self) -> None:
        if not self.dead:
            self.actions += "."
            self._end_turn()

    def drink_potion(self) -> bool:
        if self.dead:
            return False
        self.actions += "p"
        if self.potions <= 0:
            self.log("You have no potions.")
            return False
        if self.hp >= self.max_hp:
            self.log("You are already at full health.")
            return False
        self.potions -= 1
        self.potions_drunk += 1
        healed = min(POTION_HEAL, self.max_hp - self.hp)
        self.hp += healed
        self.log(f"You drink a potion and recover {healed} HP.")
        self._end_turn()
        return True

    def descend(self) -> None:
        self.clean_streak = self.clean_streak + 1 if self.level_damage == 0 else 0
        self.best_clean = max(self.best_clean, self.clean_streak)
        self.level_damage = 0
        self.depth += self.depth_step
        self.new_level()
        # Surviving a level toughens you a little, so skill can keep pace with depth.
        self.max_hp += 3
        if self.depth % 2 == 0:
            self.attack += 1
        heal = min(self.max_hp - self.hp, round(self.max_hp * 0.4))
        self.hp += heal
        self.log(f"You descend to {depth_label(self.depth)}. It feels colder here.")
        self.log(f"You feel tougher. Max HP {self.max_hp}, attack {self.attack}-{self.attack + 2}.")

    def _pick_up(self) -> None:
        kind = self.items.pop((self.px, self.py), None)
        if kind == "key":
            self.keys += 1
            self.log(f"You find a key! ({self.keys}/{KEYS_NEEDED})")
            if self.keys == KEYS_NEEDED:
                self.log("The stairs unseal. You sense where they are.")
                self.explored.add(self.level.stairs)
        elif kind == "potion":
            self.potions += 1
            self.log("You pick up a healing potion. Press p to drink it.")
        elif kind == "whetstone":
            self.attack += 1
            self.log("A whetstone! Your attack grows to %d." % self.attack)
        elif kind == "charm":
            self.max_hp += 3
            self.hp += 3
            self.log("A charm warms in your hand. Max HP is now %d." % self.max_hp)

    # ----------------------------------------------------------------- combat

    def _player_attacks(self, m: Monster) -> None:
        m.aware = True
        dmg = self.rng.randint(self.attack, self.attack + 2)
        m.hp -= dmg
        if m.hp <= 0:
            self.monsters.remove(m)
            self.kills += 1
            self.log(f"You slay the {m.name}.")
        else:
            self.log(f"You hit the {m.name} for {dmg}.")

    def _monster_attacks(self, m: Monster) -> None:
        dmg = self.rng.randint(max(1, m.dmg - 1), m.dmg + 1)
        self.hp -= dmg
        self.damage_taken += dmg
        self.level_damage += dmg
        if self.hp > 0:
            self.lowest_hp = min(self.lowest_hp, self.hp)
        self.log(f"The {m.name} hits you for {dmg}.")
        if self.hp <= 0:
            self.hp = 0
            self.dead = True
            self.killed_by = m.name
            self.log(f"You die at {depth_label(self.depth)}, killed by a {m.name}.")

    def _end_turn(self) -> None:
        self.turns += 1
        self.update_fov()
        self._monsters_act()

    def _monsters_act(self) -> None:
        dist = distance_map(self.level, (self.px, self.py))
        for m in list(self.monsters):
            if not m.aware:
                if (m.x, m.y) in self.visible and dist.get((m.x, m.y), 99) <= self.notice_radius:
                    m.aware = True
                else:
                    continue
            m.energy += m.kind.speed
            while m.energy >= 1 and not self.dead:
                m.energy -= 1
                if max(abs(m.x - self.px), abs(m.y - self.py)) <= 1:
                    self._monster_attacks(m)
                else:
                    self._monster_step(m, dist)
            if self.dead:
                break

    def _monster_step(self, m: Monster, dist: dict[tuple[int, int], int]) -> None:
        here = dist.get((m.x, m.y))
        if here is None:
            return
        best = None
        best_d = here
        for dx, dy in DIRS8:
            nxt = (m.x + dx, m.y + dy)
            d = dist.get(nxt)
            if d is None or d >= best_d:
                continue
            if nxt == (self.px, self.py) or self.monster_at(*nxt):
                continue
            if self.level.tile(*nxt) == STAIRS:
                continue
            best, best_d = nxt, d
        if best:
            m.x, m.y = best
