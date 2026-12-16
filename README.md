# Deep Delve

A terminal dungeon crawler about going **down**.

![Deep Delve gameplay: collecting keys and fighting a rat at 100m](docs/demo.gif)

**[▶ Watch a full run in your browser](https://stxrmoni.github.io/deepdelve/)**: a bot plays from the
Entrance down to 700m, with every frame drawn by the game itself.

**[🏆 Leaderboard](https://stxrmoni.github.io/deepdelve/leaderboard/)**: the deepest verified runs, all time and today's daily.

Every level is a freshly generated cave. Find the **5 keys** hidden in its rooms, carry them to the
sealed **staircase**, and descend another 100 metres. The Entrance is quiet. Below it, things get
worse with every step. There is no bottom. How deep can you get?

[![tests](https://github.com/Stxrmoni/deepdelve/actions/workflows/ci.yml/badge.svg)](https://github.com/Stxrmoni/deepdelve/actions/workflows/ci.yml)

## Play

### Windows: download and double-click

**[⬇ Download DeepDelve.exe](https://github.com/Stxrmoni/deepdelve/releases/latest/download/DeepDelve.exe)** · or get it on **[itch.io](https://starmoney.itch.io/deep-delve)**

You don't need Python. The game opens in its own console window.

The first time you run it, Windows SmartScreen may say it "protected your PC", because the .exe
isn't code-signed. Click **More info**, then **Run anyway**. The .exe is built from this repository's
source by [GitHub Actions](.github/workflows/release.yml), so you can check exactly what's in it.

### Linux, macOS or Windows with Python

You need Python 3.10 or newer. On Linux and macOS there are no dependencies. On Windows,
installing pulls in `windows-curses` automatically.

```bash
pip install git+https://github.com/Stxrmoni/deepdelve.git
deepdelve
```

Or run it straight from a clone:

```bash
git clone https://github.com/Stxrmoni/deepdelve.git
cd deepdelve
python3 -m deepdelve
```

On Windows, use `python` instead of `python3`, and run `pip install windows-curses` once first.

Share a run by its seed: `deepdelve --seed 1234` builds the same dungeon for everyone.

### Daily dungeon and leaderboard

`deepdelve --daily` gives everyone the same dungeon for the day (it changes at midnight UTC).

### Co-op (two players, one keyboard)

Run `deepdelve` and pick **Co-op: one device** from the menu, or start it directly with `deepdelve --coop`
(add `--daily` for the daily dungeon). Each round both players pick one action, then the monsters move.

| | Player 1 (`@`) | Player 2 (`&`) |
|---|---|---|
| Move | `w a s d` | arrow keys |
| Diagonals | `q e z c` | numpad `7 9 1 3` |
| Wait | `f` | `0` or Enter |
| Potion | `r` | `p` |

The 5 keys are shared, and to go down you both have to be next to the stairs. If one of you falls, the
other can carry on: take the stairs and the fallen player gets back up with half health. The run ends
when you both fall. Co-op runs go on their own leaderboard, as "You + Partner". Online co-op with a room code is
planned.

### Achievements

Milestones (depth, kills, turns) and challenges (no potions, no damage, close calls, hardcore and co-op
feats). They're earned from runs the server has re-played and verified, so they can't be faked. Press `a`
in the menu or on the death screen to wear one: it shows beside your name on the website boards. The
death screen also tells you which achievements the run you just finished earned. New achievements get
added over time and are awarded to any run whose stored stats qualify (runs verified before achievements
existed have no stats yet).

### Hardcore (one player, one life, starts deep)

`deepdelve --hardcore`, or pick it from the menu. You start at 500m with 32 HP, a stronger attack and
1 spare potion, and every staircase drops you three levels instead of one, so the monsters scale up
three times as fast. On top of that there are about 60% more of them, they hit and take 40% harder,
and only half as many potions lie around. It has its own leaderboard.

### Chained co-op (two players, one keyboard, one life)

`deepdelve --chained`, or pick it from the menu. Same keys as co-op, but you're tied together and share
one health bar and one stock of potions. The chain follows the floor: 3 steps apart is fine, at 4 it
strains (-1 shared HP a round), at 5 it's stretched (-2 a round), and you can't go further. There's no
reviving: when the shared health is gone, the run is over. It has its own leaderboard. Online co-op will
count on the same boards as one-device play.
When you die, press `s` to submit your run to the
[leaderboard](https://stxrmoni.github.io/deepdelve/leaderboard/).

The first time you submit, you claim a name. Each name has one owner, and `Star` and `star`
count as the same name. The game then shows you a **recovery code, once**. Write it down. To use
your name on another computer, type the name there, choose "it's mine", and enter the code.
Your old computer then stops counting for that name. To switch names, or to try your code again if your runs
stop showing up, press `n` on the death screen. There's no password or email. Your name's
secret key is kept in `~/.deepdelve.json`.

Only your name, your name's key, the seed and your keypresses are sent. The leaderboard re-plays your keypresses
with the real game before a run counts, so it can't be faked. New runs show up within about 15
minutes. Every version keeps its own board, so you can download an older version from
[Releases](https://github.com/Stxrmoni/deepdelve/releases) and play for its board.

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

### Versions

Versions are numbered `year.update`: `26.1` is the first update of 2026, then `26.2`, and so on,
with `27.1` starting 2027. Release a version by pushing a tag such as `v26.1`. Always tag
releases: the leaderboard re-plays each version's runs using that version's tagged code.

### Leaderboard

Runs are recorded as one character per command (`deepdelve/runlog.py`), and
`tools/verify_runs.py` re-plays them. The server is a small PocketBase app. To run it locally or
host it, see [`server/README.md`](server/README.md). The integration tests in
`tests/test_server.py` start a throwaway PocketBase if one is installed, and skip otherwise.

## License

MIT
