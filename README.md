# Deep Delve

A terminal dungeon crawler about going **down**.

![Deep Delve gameplay: collecting keys and fighting a rat at 100m](docs/demo.gif)

**[▶ Watch a full run in your browser](https://stxrmoni.github.io/deepdelve/)**: a bot plays from the
Entrance down to 700m, with every frame drawn by the game itself.

Every level is a freshly generated cave. Find the **5 keys** hidden in its rooms, carry them to the
sealed **staircase**, and descend another 100 metres. The Entrance is quiet. Below it, things get
worse with every step. There is no bottom. How deep can you get?

## Play

Needs Python 3.10+ on Linux or macOS. There are no dependencies.

```bash
git clone https://github.com/Stxrmoni/deepdelve.git
cd deepdelve
python3 -m deepdelve
```

Or install it as a command:

```bash
pip install .
deepdelve
```

Share a run by its seed: `deepdelve --seed 1234` builds the same dungeon for everyone.

## Controls

| Key | Action |
| --- | --- |
| arrows / `hjkl` / `wasd` | move; walk into a monster to attack |
| `y` `u` `b` `n` | move diagonally |
| `.` or space | wait a turn |
| `p` | drink a healing potion |
| `?` | help |
| `q` | quit |

## What's down there

| Symbol | Meaning |
| --- | --- |
| `@` | you |
| `k` | key (you need 5 per level) |
| `>` | stairs: red while sealed, green once you hold all 5 keys |
| `!` | healing potion |
| `/` | whetstone: +1 attack |
| `&` | charm: +3 max HP |
| `r` `b` `g` `s` `O` `W` `D` | rat, bat, goblin, skeleton, ogre, wraith, demon |

- **Depth.** You start at the Entrance (no monsters), then 100m, 200m, 300m and onward.
- **Monsters.** There are more of them on each level and they hit harder. New kinds appear as you go
  deeper: bats are fast, ogres are slow and brutal, and wraiths are worse.
- **Stealth.** Monsters stay put until they see you, so you can sneak past or pick your fights in
  corridors.
- **Growth.** Every descent raises your max HP and partly heals you, and every second level sharpens
  your attack.
- **Permadeath.** When you die, the run is over. Your depth is your score.

## Development

```bash
python3 -m unittest discover
```

The game rules live in `deepdelve/game.py` and contain no curses code, so they're fully testable.
Map generation is in `deepdelve/mapgen.py`, and the curses front end is in `deepdelve/ui.py`.
Difficulty is tuned by `monster_count`, `scaled_stats` and `MONSTER_KINDS` in `game.py`.

To rebuild the web replay (`docs/index.html`) and the GIF (`docs/demo.gif`) after changing the
game, run the command below. The GIF step needs Pillow (`pip install pillow`).

```bash
python3 tools/replay.py --seed 5
```

## License

MIT
