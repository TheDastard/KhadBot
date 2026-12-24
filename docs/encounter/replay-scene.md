# The replay's scene

`GET /v1/reports/{code}/pulls/{fight}/scene` answers what the replay draws beside positions. `encounter/scene/` works it
out from the pull's stored rows on each request; no record, digest or review key depends on it. How to add a section is
in the docstring of `encounter/scene/build.py`.

- **Units** carry the positions route's actor ID and instance. An NPC the log never places is listed in
  `unplaced_units` when a cast names it.
- **Missing data**: `gaps` names a section whose rows were cut short. An empty section without a gap had none.

Figures below were measured over 480 stored pulls holding 16,556 cast starts.

## Casts

A cast is a `begincast` row of an NPC. Ingest fetches enemy casts only for the abilities in the encounter file, so an
ability added to the file later is missing from pulls loaded before it, and no gap says so. A `cast` row with no start is
an instant or a tick, and is left out.

### Endings

Only rows before the same unit's next start can end a cast. The earliest wins.

| `ended` | From | Casts |
|---|---|---|
| `finished` | A `cast` row of the same ability | 11,670 |
| `kicked` | An `interrupt` row that names the ability | 2,014 |
| `caster_died` | A `death` row, at most 500 ms past the cast's usual length | 1,767 |
| `pull_ended` | No ending, and the usual length runs past the pull's end | 471 |
| `not_logged` | None of these | 634 |

- A finish after a logged death stands: in 3 casts an NPC with a death row went on casting and hitting.
- A kick after the finish stopped the channel (20 casts): the cast stays `finished` and carries the `kick`.
- A pet's kick is its owner's.

### Length

A finished cast has its own length. Any other takes the median of the spell's finished casts in the same pull, and has
none when nothing finished, when the finished ones differ by more than 500 ms (54 of 2,832 spells in a pull), or when the
cast ran more than 500 ms past it. 1,778 of the 3,781 kicked or died casts have none.

### Target

`begincast` never names a target. The finishing row names a player in 3,177 casts and another NPC in 134; the
Environment (actor -1) and the caster itself count as none. When it names nobody, the target is the one player named by
the caster's other `cast` rows of the spell (same name or mechanic) within 60 ms of the finish, which adds 876 casts.
Several such players give no target.

### Hits

`hit` lists the players the caster damaged from 50 ms before the finish to 700 ms after it, with the same ability, a
spell of the same name or one of the same mechanic. A cast's damage usually has an ability ID of its own.

Of the first such hits on each player within 3 s of a finish, 72% come within 700 ms, most of them within 100 ms. Later
ones peak at 1, 1.5 and 2 s, as ticks do, so a slow projectile or a ground effect can be missing from `hit`.
