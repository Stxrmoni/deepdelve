"""Hardcore mode: start deep, fall fast, one life. Same rules otherwise."""

from __future__ import annotations

from .game import Game, depth_label

START_DEPTH = 5  # level 5 = 500m
STEP = 3         # every staircase drops you three levels
START_POTIONS = 1


class HardcoreGame(Game):
    mode = "hardcore"
    start_depth = START_DEPTH
    depth_step = STEP
    count_factor = 1.6    # a lot more monsters...
    stat_factor = 1.4     # ...that hit harder and take more hits
    potion_factor = 0.5   # and half the potions
    notice_radius = 12    # and they spot you from further away

    def __init__(self, seed: int | None = None, daily_date: str | None = None):
        super().__init__(seed, daily_date=daily_date)
        # What a solo player would have earned by level 5, plus one spare potion.
        self.max_hp = 20 + 3 * (START_DEPTH - 1)
        self.hp = self.max_hp
        self.attack = 2 + START_DEPTH // 2
        self.potions = START_POTIONS
        self.lowest_hp = self.hp
        self.messages.clear()
        self.log(f"You start at {depth_label(self.depth)}. Every staircase drops you {STEP} levels. One life.")
