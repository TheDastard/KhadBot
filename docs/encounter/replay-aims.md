# Which way a frontal points

`aims` in the scene ([replay-scene.md](replay-scene.md)) has one row per finished frontal whose direction the log
settles (`encounter/scene/aims.py`). A mechanic's `replay.frontal` ([replay-fields.md](replay-fields.md)) turns it on:
`aim` says what the direction is read from and `turns` when it is fixed. A frontal without an `aim` has no row.

`scripts/data/measure_aims.py --all` prints the figures behind each choice, with `--frontal` for a spell whose boss file
has no `aim` or `cone`. A season's figures are in its own file
([Midnight Season 2](midnight-season-2.md#which-way-they-point)).

## What the direction is read from

| `aim` | The direction | Known during the cast |
|---|---|---|
| `facing` | The way the caster faces at the finish, at most 1 s old | Nothing |
| `cast_target` | To the one player the finish names | Nothing: a cast's start never names one |
| `melee_target` | To the player the caster last swung at | Who, from the start or a later swing |
| `marked_by: <debuff>` | To the one player with the debuff | Who, from the mark |

- **No fallback.** A cast that doesn't settle its own `aim` has no row: a facing that is missing or old, no target or
  several, two marked players, no place within 1.2 s, or a target under 1 yd from the caster.
- **Melee target.** The last swing is at most 8 s before the finish. It doesn't count when a taunt came between it and
  the finish, or when the next swing (within 8 s) is at someone else and no taunt after the finish explains that.
  Requiring both swings to agree drops most casts and aims the rest no better.
- **Marked player.** The mark may end up to 100 ms before the finish. Of several marked players it is the one this
  caster marked.
- **`cast_ref` can be null**, with no row in `casts`, for a spell the log gives no cast time. `start_ms` is then the
  mark, or the finish.
- **`gaps`** names `aims` as `not_recorded` when the pull cast a frontal read from facing and was stored without
  facings, or one read from a player and has no positions.

## Locks or follows

`turns: follows` turns with its target until the finish; `locks` is fixed when the cast starts. Null means not known,
and is served as one that follows. The page needs no rule of its own:

| Field | `follows` or null | `locks` |
|---|---|---|
| `settled_from_ms` | The finish | The cast's start, or the mark when it came later. For `facing`, the first facing logged since the start that is the final one |
| `settled_heading` | To the target's place at the finish | To their place at `settled_from_ms` |
| `preview_from_ms` | From when the log says who it is aimed at | Null |

`settled_heading` holds from `settled_from_ms` and never before. A line drawn from `preview_from_ms` until then is a
preview: it says who the frontal follows, not where it will point.

**How it is measured.** Only a cast whose target had left the cone by the finish tells. The target's own hit proves
little, so the test is everyone else: the cone turned to one of the two places holds the others who were hit and nobody
who wasn't. Fewer than ten such casts leave `turns` null.

- **A caster that stops turning says nothing about its cone.** It can turn to its target at the start and never move
  while the hits follow the target. Facing alone would call that a frontal that locks.
- **No stored pull has facings between a cast's start and its finish** ([positions.md](../wcl/positions.md#facing)), so
  for a `facing` frontal that locks, `settled_from_ms` is mostly the finish.

## When to leave `aim` out

An `aim` is written only when the cone turned that way holds the hits on players it wasn't aimed at, too. Leave it out
when the direction keeps changing after the finish, when the hits lie all round the caster, or when nothing logged
places them.

## Why `facing` has no preview

Before the finish the only guide is the line to the caster's melee target. For one frontal read from facing it is nearly
right halfway through the cast; for another it is far off until the last moment. Nothing in the log tells the two apart,
and the last facing logged before the finish is worse.
