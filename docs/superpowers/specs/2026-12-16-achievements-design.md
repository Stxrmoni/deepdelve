# Achievements and username flair

Earn achievements by playing; equip one and it shows beside your name on the website boards.

## Decisions
- Earned from **verified runs only**. The verifier re-plays each run and stores its stats (`runs.stats`);
  a player's achievements are the union over their verified runs. Adding a new achievement later awards
  it retroactively to everyone whose stored stats qualify.
- Catalogue lives in `deepdelve/achievements.py`: milestones (depth, kills, turns) and challenges
  (no potions, no damage, close calls, mode-specific). Extend by adding one entry.
- Co-op / chained runs credit the submitter only, and only the stats those modes track.
- **Equip** from the game (it holds the secret key): an `equips` inbox the verifier applies after checking
  the key and that the achievement is earned, storing `players.flair`.
- The game shows "Achievement unlocked" at the death screen straight away (same predicates, local),
  before the run is verified.
- Website: leaderboard names carry the flair; the page lists the catalogue.
- Flair shows on the website only (symbols may not render in every terminal).
