# The replay's scene

`GET /v1/reports/{code}/pulls/{fight}/scene` answers what the replay draws beside positions, and its
`/casts?player=<actor id>` one player's casts. `encounter/scene/` works both out from the pull's stored rows on each
request; no record, digest or review key depends on them. How to add a section is in the docstring of
`encounter/scene/build.py`.

- **Units** carry the positions route's actor ID and instance. An NPC the log never places is listed in
  `unplaced_units` when an event names it. A player is often a bare actor ID (`by`, `player_id`).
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

## The replay's spell list

`config/registries/replay_utility.yaml` holds what the cooldown files don't: `grips` (spells that move a unit, and what
each moves), `announce` (more raid and ally utility) and `control` (more crowd-control auras). The shared utility list
is part of every review's key, so nothing is added to it for the replay. Only the scene's ETag hashes this list and the
cooldown files.

## Grips

One event per cast of a `grips` spell. A spot is where a unit's stored samples put it, in world yards.

| `moves` | Event | Spots |
|---|---|---|
| `ally` (Leap of Faith, Rescue) | A cast on another player | Where they stood and landed |
| `unit` (Death Grip) on a player | A turned player pulled back | The same |
| `unit` on an add | | Where the add stood; no landing |
| `unit` on a boss | None: it only taunts | |
| `around_target` (Gorefiend's Grasp) | | `to_spot`: the player or NPC it names; null when it names none |
| `around_caster` (Abomination Limb) | One per press | `to_spot`: the caster |

`around_target` follows the spell's description in the client data, which pulls to the target's location.

A sample is fresh for 1 s. No row says where a unit was moved to, so a landing is read from the player's samples, the
last of each 100 ms:

- a **fast step** covers at least 1 yd at more than 20 yd/s, between samples at most 600 ms apart;
- the flight's first fast step starts within 800 ms of the cast, and later ones join it up to 300 ms apart;
- it has landed within 2.5 s, and a next sample within 800 ms of the landing is not another fast step.

Without all three, and a fresh sample at the cast, both spots and `distance_yd` are null. Over 480 stored pulls this
reads 78 of 84 Leaps of Faith, 75 of 87 Rescues and 31 of 90 Death Grips on players. A Leap lands a median 1.3 yd from
where its priest stands. Run on moments with no grip, the same rule finds a "landing" in 2% of them (dashes, blinks and
the like), so a failed grip can rarely show one. An add is placed only when it swings, casts or is hit, so only 50 of
1,034 Death Grips on adds have its place.

## Dispels

Every `dispel` row that takes an aura off one of the pull's players; spellsteals are not included. The log writes one
row per aura. Rows with the same dispelling actor and spell within 200 ms of the first are one cast's (the widest
measured spread is 70 ms). A cast with three or more rows is one event with them all in `removed`; with fewer, each row
is its own event.

## Utility

One event per `cast` row of a cooldown file's `raid` or `external` cooldown, or of an `announce` entry. An `external` or
`ally` spell counts only when cast on another player. Personal cooldowns, enemy-side utility and the `grips` spells are
not here.

## Crowd control

A player can be crowd controlled by another only while turned against the raid, so one event is a crowd-control aura
that one of the raid (or their pet) put on another of the pull's players. No boss or mind-control aura is named. The
auras are the utility cooldowns whose role is `stun`, `incapacitate`, `knockback`, `grip`, `root` or `slow`, and the
`control` entries. It ends at the aura's removal, or the pull's end; one removed in the millisecond it landed is left
out. In the stored pulls these are 951 events.

## Soaks

A mechanic is here when it has a `replay.soak` or a `soak_count_lt` rule ([replay-fields.md](replay-fields.md)). One row
is one occurrence: from an enemy cast of the mechanic to its next one more than `cluster_window_ms` later, or, with no
cast in the log, the rows no further apart than that.

- **Landings.** A shared soak's hits at most 250 ms apart are one landing: they fall within 50 ms, and separate strikes
  come 900 ms apart or more. Otherwise each hit or debuff is one orb.
- **Missed** orbs are counted from the raid-wide hit of the `missed` mechanic, as many as the player hit most often.
  Taken and missed together make the same number in 185 of 210 recorded casts of one such soak
  ([figures](midnight-season-2.md#soaks-and-merges)). It is a minimum: nobody may live to be hit by all of them.
  The log never says where a missed orb was.
- **`short`** is the mechanic's own `soak_count_lt` failure, found by the same code as the records.
- **`over_soaked`** means more players were hit than `max_players`. The row names them all, since the log doesn't say
  who was the one too many. A player who stood in it and wasn't hit is never shown: as many
  players stand near a landing as a second before it.
- **An orb read from its debuff** (`taken_as: debuff`) is one per new application, stack or refresh. It is a minimum
  too: about one in ten bursts measured had no debuff row within 250 ms.

## Merges

A debuff with a `replay` `merge`: two players clear it by meeting when their counts add up to exactly `total`. One row
is one wave of applications. Figures are from 45 pulls with one such debuff (2,045 of them).

| Meeting | From |
|---|---|
| Right | Two removals within 2 ms, more than 500 ms before the debuff's full length |
| Wrong | Stack rows within 2 ms with the same total, which isn't `total`. Never concluded from counts |

A single early removal is `cleared`. When several pairs meet in one moment, they are the pairing that contradicts the
fewest counts, then the one that stands closest by 2 yd or more; failing both, one row lists them all. A dead player's
body keeps the debuff, and a living one can still meet it (8 stack rows).

### Starting counts

The log never states the count a player starts with. `known` says what it rests on:

| `known` | From | Debuffs |
|---|---|---|
| `tick` | The largest tick before their first meeting, within 8% of one of the `starts` times the pull's unit | 1,790 |
| `total` | A logged wrong total, less what the other player had | 5 |
| `merge` | The exact total, less what the other player had. It proves nothing about whether totals add up | 56 |
| none | Nothing settles it, and the nearest count is never given | 194 |

- **The unit** is the tick that explains the most debuffs of the pull. If two explain as many and disagree on a player,
  that player has no count.
- **Why 8%.** `unmitigated` still carries some defensives, so ticks can be small. Of the largest ticks, 86.1% are within
  5% of a count, 87.5% within 8% and 89.5% within 20%, where counts start to contradict merges (the first at 15%).
- **Agreement**, by ticks and logged totals alone: 801 right and 89 wrong meetings add up and none contradicts, but for
  3 wrong ones at 99, where the stack stops counting. A tick count that did contradict its meeting is dropped.
- **What is left:** a player whose every tick is cut by about a third reads as 2 instead of 3. None of 1,611 debuffs
  whose count the partner alone gives was misread; the smallest largest tick was 0.68 of its true size. Neither the
  mitigated amount nor an active defensive from the cooldown files marks such ticks.

## Hits on vulnerable players

One event per hit on a player who had a debuff that makes that hit worse (`worsens`), whatever the mechanic: a soak, a
tank hit. Measured over the stored pulls:

- **Its own debuff.** The hit that applies the debuff or adds a stack logs that up to 120 ms before itself, so rows less
  than 150 ms before a hit don't count for it. A killing hit's debuff can be removed up to 38 ms before the hit is
  logged; it still counts.
- **Planned hits.** Where the mechanic that lists the debuff has a `debuff_stacks_gt` rule, hits below its `value` are
  the set a player is meant to take: when three slams build to 3 stacks, only a fourth counts.
- **`immune`** is a hit of type 10 with no damage. It is no mistake.
- **`killed`** is a death within 500 ms.

## One player's casts

Rows of the Casts data type by that player, so never an aura (WEB-57), and not their pets' casts.

- `finished`: a `begincast`, then a `cast` of the same ability before the player's next cast start. An empowered spell is
  `empowerstart` (with a `cast` row in the same millisecond) to `empowerend`. An instant of the same spell after a
  given-up cast reads as its finish: nothing tells them apart.
- `not_finished`: no such row. `end_ms` is the next cast start or the player's death. Interrupts on players are not
  fetched, so an interrupted cast reads this way.
- `instant`: every other `cast` row, procs included, as the log records them. Rows of one ability in one millisecond
  are one cast.
