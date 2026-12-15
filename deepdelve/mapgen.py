"""Random level generation: rooms joined by corridors, keys, and a staircase."""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

WALL = "#"
FLOOR = "."
STAIRS = ">"

MAP_W = 72
MAP_H = 19

DIRS8 = [(-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)]


@dataclass(frozen=True)
class Room:
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[int, int]:
        return (self.x + self.w // 2, self.y + self.h // 2)

    def overlaps(self, other: "Room", pad: int = 1) -> bool:
        return not (
            self.x + self.w + pad <= other.x
            or other.x + other.w + pad <= self.x
            or self.y + self.h + pad <= other.y
            or other.y + other.h + pad <= self.y
        )

    def cells(self):
        for yy in range(self.y, self.y + self.h):
            for xx in range(self.x, self.x + self.w):
                yield (xx, yy)


@dataclass
class Level:
    width: int
    height: int
    tiles: list[list[str]]
    rooms: list[Room]
    start: tuple[int, int]
    stairs: tuple[int, int]
    keys: list[tuple[int, int]] = field(default_factory=list)

    def tile(self, x: int, y: int) -> str:
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.tiles[y][x]
        return WALL

    def walkable(self, x: int, y: int) -> bool:
        return self.tile(x, y) in (FLOOR, STAIRS)


def distance_map(level: Level, source: tuple[int, int]) -> dict[tuple[int, int], int]:
    """Step distance (8-directional) from `source` to every reachable tile."""
    dist = {source: 0}
    queue = deque([source])
    while queue:
        x, y = queue.popleft()
        for dx, dy in DIRS8:
            nxt = (x + dx, y + dy)
            if nxt not in dist and level.walkable(*nxt):
                dist[nxt] = dist[(x, y)] + 1
                queue.append(nxt)
    return dist


def _carve_room(tiles: list[list[str]], room: Room) -> None:
    for x, y in room.cells():
        tiles[y][x] = FLOOR


def _carve_corridor(tiles, rng, a: tuple[int, int], b: tuple[int, int]) -> None:
    (x1, y1), (x2, y2) = a, b
    if rng.random() < 0.5:
        corner = (x2, y1)
    else:
        corner = (x1, y2)
    for (sx, sy), (ex, ey) in ((a, corner), (corner, b)):
        for x in range(min(sx, ex), max(sx, ex) + 1):
            for y in range(min(sy, ey), max(sy, ey) + 1):
                tiles[y][x] = FLOOR


def _try_generate(rng: random.Random, width: int, height: int, n_keys: int) -> Level | None:
    tiles = [[WALL] * width for _ in range(height)]
    rooms: list[Room] = []
    for _ in range(90):
        w = rng.randint(4, 10)
        h = rng.randint(3, 5)
        x = rng.randint(1, width - w - 2)
        y = rng.randint(1, height - h - 2)
        room = Room(x, y, w, h)
        if any(room.overlaps(other) for other in rooms):
            continue
        _carve_room(tiles, room)
        if rooms:
            _carve_corridor(tiles, rng, rooms[-1].center, room.center)
        rooms.append(room)

    if len(rooms) < n_keys + 2:
        return None

    # A few extra corridors so the map has loops instead of one long chain.
    for _ in range(3):
        a, b = rng.sample(rooms, 2)
        _carve_corridor(tiles, rng, a.center, b.center)

    start_room = rooms[0]
    level = Level(width, height, tiles, rooms, start_room.center, start_room.center)

    dist = distance_map(level, level.start)
    candidates = rooms[1:]
    stairs_room = max(candidates, key=lambda r: dist.get(r.center, -1))
    level.stairs = stairs_room.center
    tiles[level.stairs[1]][level.stairs[0]] = STAIRS

    key_rooms = [r for r in rooms if r is not start_room and r is not stairs_room]
    if len(key_rooms) < n_keys:
        return None
    for room in rng.sample(key_rooms, n_keys):
        cells = [c for c in room.cells() if c != room.center]
        level.keys.append(rng.choice(cells))
    return level


def generate(
    rng: random.Random,
    width: int = MAP_W,
    height: int = MAP_H,
    n_keys: int = 5,
) -> Level:
    """Generate a level whose start, keys and stairs are all connected."""
    while True:
        level = _try_generate(rng, width, height, n_keys)
        if level is None:
            continue
        dist = distance_map(level, level.start)
        if level.stairs in dist and all(k in dist for k in level.keys):
            return level
