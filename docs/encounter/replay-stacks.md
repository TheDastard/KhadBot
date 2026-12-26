# Stack limits in the replay

Two sections of [the replay's scene](replay-scene.md) read a debuff's [`stack_limit`](replay-fields.md): `lethal`
(`scene/lethal.py`) and `stack_bursts` (`scene/stack_bursts.py`).

## Stacks near a limit

For a debuff with `replay.debuffs[].stack_limit`, `lethal` has a row for each count a player held from `limit - max(2,
limit // 5)` up: two ahead of a small limit, a fifth ahead of a large one. A row lasts until the count changes, and
several stacks gained in one millisecond are one row. A debuff without a limit warns of nothing.

`outcome` says what the next stack does at `limit - 1`: `kills`, or `bursts`, which a player can live through and the page
must not call lethal. A count can stand at the limit itself when two stacks land in one moment, as below.

## Finding a limit

The count is often in the game data: the value of the stacking aura (`EffectBasePointsF` in SpellEffect), per
difficulty. It is the stack that brings the outcome. A hotfix can change it on the server alone, so check it against a
hit in the logs ([Midnight Season 2's limits](midnight-season-2.md#stack-limits)):

- **The kill can replace the stack.** The hit that kills finds its player one stack below the limit, and the log never
  shows the limit itself.
- **Two stacks in one moment pass it.** A player then holds the limit, and the next hit brings the outcome.
- **Look for hits at that count that did nothing.** One that isn't explained by an immunity disproves the limit. A
  player can live through a killing hit on a cheat death or absorbs.

## Stack bursts

`stack_bursts` has a row each time a limit with outcome `bursts` is reached: the player, the stacks held, the hit and
whether the log credits the player's death to it. A burst is a hit of the limit's `burst_id` within 100 ms of the same
player's stacks going (3 ms at most when measured); a hit of that ID at any other time isn't one.

It is a hit on one player, not on the raid: every one measured was on the player whose stacks went, and no raid damage
came with it.
