# The replay's scene

`GET /v1/reports/{code}/pulls/{fight}/scene` answers what the replay draws beside positions, and its
`/casts?player=<actor id>` one player's casts. `encounter/scene/` works both out from the pull's stored rows on each
request; no record, digest or review key depends on them. How to add a section is in the docstring of
`encounter/scene/build.py`.

- **Units** carry the positions route's actor ID and instance. An NPC the log never places is listed in
  `unplaced_units` when an event names it. A player is often a bare actor ID (`by`, `player_id`).
- **Places** (`Spot`) are world yards on a map, as the positions route gives them.
- **Missing data**: `gaps` names a section whose rows were cut short (`truncated`) or never fetched
  (`not_recorded`). An empty section without a gap had none.
- **Encounter facts** come from the file as it is now (`load_replay_view`, and the `not_interrupted` rules), not from
  the pull's records, so a change reaches pulls already loaded. What the file doesn't say, the scene doesn't show.

Figures below were measured over 480 stored pulls holding 16,556 cast starts.

## Casts

A cast is a `begincast` row of an NPC. Ingest fetches enemy casts only for the abilities in the encounter file, so an
ability added to the file later is missing from pulls loaded before it, and no gap says so. A `cast` row with no start is
an instant or a tick, and is left out.

`must_kick` is true when a `not_interrupted` rule lists the ability, judged at the time the cast ended (its start when it
has no end) if the rule is limited to `phases`.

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
each moves), `announce` (more raid and ally utility), `control` (more crowd-control auras) and `placed` (spells with a
spot on the floor). The shared utility list is part of every review's key, so nothing is added to it for the replay. Only
the scene's ETag hashes this list and the cooldown files.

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

`landed_ms` is the time of the sample the flight ends at, the one `to_spot` is, and the replay draws nothing of the
landing before it. The 185 landings of 494 stored pulls come 49 to 2,457 ms after their casts.

Without all three, and a fresh sample at the cast, both spots, `distance_yd` and `landed_ms` are null. Over 480 stored
pulls this reads 78 of 84 Leaps of Faith, 75 of 87 Rescues and 31 of 90 Death Grips on players. A Leap lands a median
1.3 yd from where its priest stands. Run on moments with no grip, the same rule finds a "landing" in 2% of them (dashes,
blinks and the like), so a failed grip can rarely show one. An add is placed only when it swings, casts or is hit, so
only 50 of 1,034 Death Grips on adds have its place.

## Dispels

Every `dispel` row that takes an aura off one of the pull's players; spellsteals are not included. The log writes one
row per aura, and one per copy when a player had it twice, which counts once. Rows with the same dispelling actor and
spell within 200 ms of the first are one cast's (the widest measured spread is 70 ms). A cast with three or more rows is
one event with them all in `removed`; with fewer, each row is its own event.

`on_ms` is how long the player had had the aura: from its application to the event's `t_ms`. Each removal belongs to
the nearest dispel of that aura on that player within 100 ms and to no other. It is null without a debuff row for either
end (13 of 3,302, buffs purged off a player among them).

## How a debuff ended

`encounter/analysis/debuff_ends.py` is the one rule. The positions route serves it with each of the encounter file's
debuffs (`outcome`), and `dispels` and `drops` read it. The first that holds:

| `outcome` | When |
|---|---|
| `dispelled` | A dispel took it off, as above |
| `carrier_died` | Its player died within 200 ms of its removal, or was dead when it ended |
| `pull_ended` | It was never removed, or was in the pull's last 50 ms |
| `reapplied` | It was put on the player again within 100 ms |
| `unknown` | The file gives no length, the log has no application, or Debuffs, Dispels or Deaths rows were cut short or never fetched |
| `early` | It went more than 500 ms before its normal length |
| `not_dispelled`, `ran_out` | It ran its length: the first when the file says a dispel could have taken it off |

A stack or a refresh may start the length again, which no field states. So a renewed debuff ran its length only when it
lasted that long after the last one, and is `unknown` when it went between the two. `reapplied_ms` is the first renewal,
from which no countdown holds. Neither field is to be shown before its moment: `outcome` is of `end_ms`.

## Utility

One event per `cast` row of a cooldown file's `raid` or `external` cooldown, or of an `announce` entry. An `external` or
`ally` spell counts only when cast on another player. Personal cooldowns, enemy-side utility and the `grips` spells are
not here.

## Crowd control

A player can be crowd controlled by another only while turned against the raid, so one event is a crowd-control aura
that one of the raid (or their pet) put on another of the pull's players. No boss or mind-control aura is named. The
auras are the utility cooldowns whose role is `stun`, `incapacitate`, `knockback`, `grip`, `root` or `slow`, and the
`control` entries. It ends at the aura's removal, or the pull's end; one removed in the millisecond it landed is left
out.

That is `control`. What the raid puts on enemies is `enemy_control`, from a request of its own
([replay-auras.md](replay-auras.md#what-the-replay-shows)).

Both give each catch a `cast` number: no row ties two catches together, so one player's catches with one spell name
within 700 ms of the first are one cast's, in either section. The replay's feed counts them ("4 caught") and leaves out
bosses. The 494 stored pulls hold 951 catches from 391 casts.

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
- **`soak_ref`** is the soak whose landing lists that same hit, by the soak's `event_ref`, and null when the hit is
  not part of a soak's landing. Only that soak's box counts it, so a mechanic cast twice a few seconds apart keeps
  each cast's hits apart. A landing lists one row per player, their first, so a later one in it has no `soak_ref`.

## Placed spells

`placed`: totems, zones and raid-wide spells, with where each stood when that is known
([replay-placed.md](replay-placed.md)).

## One player's casts

Rows of the Casts data type by that player, so never an aura (WEB-57), and not their pets' casts.

- `finished`: a `begincast`, then a `cast` of the same ability before the player's next cast start. An empowered spell is
  `empowerstart` (with a `cast` row in the same millisecond) to `empowerend`. An instant of the same spell after a
  given-up cast reads as its finish: nothing tells them apart.
- `not_finished`: no such row. `end_ms` is the next cast start or the player's death. Interrupts on players are not
  fetched, so an interrupted cast reads this way.
- `instant`: every other `cast` row, procs included, as the log records them. Rows of one ability in one millisecond
  are one cast.

## Kicks

`kicks` is one row for each enemy cast, channel or instant that is `must_kick` or was interrupted, in log order, with
its `outcome` and its `kickers`. The browser only lists and draws them.

| `outcome` | Rows |
|---|---|
| `kicked` | A cast with a bar that carries a `kick`, and each interrupted channel or instant |
| `went_off` | A must-kick cast that finished with no `kick`, or one without a bar that nothing interrupted |
| `caster_died` | A must-kick cast ended `caster_died` |
| `open` | A must-kick cast ended `not_logged` or `pull_ended`: never counted as missed |

- **Times.** `end_ms` is when the outcome is known (the first interrupt, the finish or the death), so nothing says it
  earlier. Each kicker has their own `t_ms`.
- **Rows.** A cast with a bar is `casts`' row, under the same `event_ref`. Channels and instant casts have no
  `begincast` and so no bar: their `start_ms` and `end_ms` are the moment itself.
- **Kickers.** A cast's row holds the interrupt its `kick` names. Any other interrupt joins the row on the same unit and
  ability whose first interrupt was at most 100 ms before it, and otherwise has a row of its own. So a cast that starts
  within 100 ms of the last one's kick keeps its own kicker. A player is on a row once, a pet counting as its owner.
- **A must-kick cast without a bar** got through when no bar finished its `cast` row and nothing interrupted the ability
  on that unit before its next cast of it (6 casts). With a bar, 725 casts went off.

## Drops

A debuff whose `replay.debuffs[].then` has the effect `drop` leaves a `drops` row where its carrier stood when it ended.
`then.when` says which [endings](#how-a-debuff-ended) count:

- `dispelled` counts with `dispel`.
- `carrier_died` gives none, since the log can't show whether it dropped, and neither does `pull_ended`.
- Any other removal counts with `expiry`, one before the debuff's normal length included.

`at` is null when the log last placed the carrier more than 1.5 s earlier.

## Holds

`holds` says who each boss was attacking, from the aggro spans the digest uses (`analysis/aggro.py`): a melee swing names
its target and a taunt hands the boss over. A hold says who had the boss, and `swapped_from` whom it left when the hold
began with a swap. Nothing judges a swap: it is normal.

- Bosses are the report's `boss` actors. A span on a pet or a totem, and one with no length (a single swing before the
  boss went quiet), is left out.
- A boss row without an instance number is read as instance 1, so one boss has one holder at a time.
- A span doesn't end at its holder's death: it runs to the boss's next switch, its death or 20 s of quiet.
- A swap is a change of holder where the last listed hold ran to within 2 s of the new one. After longer the boss only
  picked somebody, and `swapped_from` is null.

## Shields

`shields` is each buff on an enemy that `mechanics.enemy_buffs` names, from its apply to its removal: the buffs of every
`enemy_aura_applied` rule, and those listed under a mechanic's `replay.enemy_buffs`, which alone gives a `kind` (shield,
enrage, immunity) and a label. A second apply while it is up is the same buff. One never removed has no `end_ms`; one
removed without an apply was up at the pull and starts at 0.

`ended_by_death` is true when the log has the unit's death within 500 ms of the removal. The death is logged 0 to 54 ms
after the removal it causes, and the next nearest death 601 ms after (200 of 1,599 removals over 494 stored pulls). The
log gives no other reason for a removal, so nothing says a shield was broken.

Enemy buffs are a request older pulls lack. A pull has them when its fetch manifest names `Buffs-Enemies` or any NPC has
a buff row (pets' buffs come with the friendly ones and don't count): 446 pulls. The manifest is needed for a pull where
no enemy gained a buff, the rows for one stored without a manifest. The other 34 report `not_recorded`.

## Stacks near a limit and stack bursts

`lethal` warns of a debuff's stack limit and `stack_bursts` has each time one that bursts was reached:
[replay-stacks.md](replay-stacks.md).

## Mechanics

`mechanics` is the encounter file's replay view for the pull's difficulty, as `load_replay_view` builds it
([replay fields](replay-fields.md)): debuffs, soaks, frontals and enemy buffs. A field added to the view is served with no
change to the scene. It is empty when no file covers the difficulty. A block's `soak`, `merge` and `worsens` aren't in the
view: the sections above serve what they find. `aims` serves which way each frontal pointed
([replay-aims.md](replay-aims.md)); an aim's `cast_ref` can be null, with no row in `casts`.

## Bursts

A burst is one enemy spell from one source hitting at least two thirds of the living raid, and at least 5 players,
within 100 ms. The 480 pulls hold 13,146, about 27 a pull.

- **Window**: 81% of the first hits of a raid-wide hit land within 50 ms of its first. Wider windows join separate hits.
- **Share**: raid-wide hits reach nearly everyone (53,442 at 100%) and few spells stop between 60% and 75% (363 to 768
  a step), so a mechanic for 2 or 3 players is far below it.
- **Living** players are those with no death row, or seen acting since.

### Damage over time

- **A debuff's ticks** carry the debuff's own ability ID. A hit is a tick, and left out, when the player has carried
  that debuff from the same source since an earlier hit and took no new stack within 100 ms. The burst is the first hit
  of each application or new stack.
- **A steady pulse with no debuff** (three or more hits, up to 5.2 s apart, each within 50 ms of the beat) is one burst.
  `pulses` counts its raid hits and `until_ms` is the last. Several sources pulsing in turn stay apart.
- `damage` is the first hit's, absorbed damage included.

### Source

The log often credits the boss with damage a player set off, so the first of these that holds decides:

1. The logged source finished a cast of the spell as it hit: that NPC.
2. Something in this pull sets the spell off: whoever it ended on. That is a debuff that ended on a player, or an NPC
   that died, from 100 ms before the first hit to 50 ms after the last.
3. The source the log names, `boss` or `add`. The Environment, a pet or none is `unknown`.

**What sets a spell off** is found again in each pull. At least 80% of the spell's raid-wide hits must land as the
debuff ends, and at least 80% of its ends (those a death didn't cause) must come with a hit. Then:

| The debuff | Needs besides |
|---|---|
| Has the damage's name, or shares its mechanic in the encounter file | One end in the pull that no death caused |
| Has a `then.effect` of `explode`, `scream` or `wave` ([replay-fields.md](replay-fields.md)) | The same |
| None of these, or it is an NPC's death | 3 raid-wide hits in the pull, and in 80% of them as many players whose debuff ended as times it went off |

- **Never the boss by default.** A spell with such a link names no one when a hit has no ended debuff, and so does one
  whose link is too thin to settle (fewer than 3 hits, or hits that match only half the time).
- **Several at once**: all are named when the spell hit players as many times as debuffs ended, and none otherwise. No
  player is ever picked for being near or being hit first.
- **An add the log names** keeps its own damage, whichever adds die.
- `at` is the one source's last position, at most 1 s old. Several sources give none.
- **`player` is where it came from, not a mistake.** The marked player of a soak is a source too.

A new boss needs nothing authored: all 480 pulls give the same bursts and sources with no encounter file, and only
`mechanic_id` is lost. The one field that helps is `then.effect` on the debuff. It settles a pull with one or two hits,
where timing alone gives `unknown`.

| `source` | Bursts |
|---|---|
| `boss` | 8,250 |
| `add` | 2,446, of them 6 with several |
| `player` | 762, of them 14 with several |
| `unknown` | 1,688 |

What settles each spell of a season is in its own file ([Midnight Season 2](midnight-season-2.md#bursts)).
