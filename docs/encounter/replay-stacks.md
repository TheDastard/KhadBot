# Stack limits in the replay

Two sections of [the replay's scene](replay-scene.md) read a debuff's [`stack_limit`](replay-fields.md): `lethal`
(`scene/lethal.py`) and `stack_bursts` (`scene/stack_bursts.py`).

## Stacks near a limit

For a debuff with `replay.debuffs[].stack_limit`, `lethal` has a row for each count a player held from `limit - max(2,
limit // 5)` up: two ahead of a small limit, a fifth ahead of a large one. A row lasts until the count changes, and
several stacks gained in one millisecond are one row. A debuff without a limit warns of nothing.

`outcome` says what the next stack does at `limit - 1`: `kills`, or `bursts`, which a player can live through and the page
must not call lethal.

## Stack bursts

`stack_bursts` has a row each time a limit with outcome `bursts` is reached: the player, the stacks held, the hit and
whether the log credits the player's death to it. A burst is a hit of the limit's `burst_id` within 100 ms of the same
player's stacks going (3 ms at most when measured); a hit of that ID at any other time isn't one.

It is a hit on one player, not on the raid: every one measured was on the player whose stacks went, and no raid damage
came with it.
