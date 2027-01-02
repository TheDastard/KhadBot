# WarcraftLogs API: instances and positions

## Instances and positions

- **`sourceInstance` / `targetInstance`** number NPCs that share one actor ID (every copy of an add is one actor). They
  appear on every data type and are null for unique actors and players. KhadBot keeps them as `source_instance` /
  `target_instance`.
- **Positions**: events with `includeResources` carry `x`, `y`, `facing` and `mapID` for one unit,
  `resourceActor` saying which (1 source, 2 target). 73% of rows in the 62 recorded pulls have one. They cost
  nothing extra to fetch (already in the raw pages). Measured over the 62 pulls with a scratch spike outside the
  codebase: parquet 54.0 MB -> 75.0 MB (+39%); normalize 20.1 s -> 26.1 s in total (about 2 s per night); reading a
  pull 20 -> 22 ms median; an as-of query for the boss-to-target distance at every swing about 8 ms per pull. What
  the positions are good for is in **Position data** below.
- **NPCs have no spawn event.** No fetched data type records an NPC appearing. Its first event (a cast, a melee
  swing, damage, or a player's cast aimed at it) is the earliest sign of it, so its spawn time is unknown, and
  its first position comes from that event, after it may have moved. Something a player carries as a debuff (an
  egg) isn't an actor at all; only the debuff shows it.
- **Some NPCs appear only as targets.** An NPC that deals no damage and never swings shows up only in its own
  casts and in players' casts aimed at it, with no death in the Threat data.

## Position data

Measured on 47 Heroic pulls of one boss from the raw pages in `KHADBOT_DATA_DIR`, with scratch scripts outside the
codebase and no API calls. What KhadBot does with it is in `docs/encounter/analysis-rules.md` (positions).

### What carries a position

2.15 M samples. Every one is on map 2610, and only these data types carry positions:

| Data type | Samples | Whose position |
|---|---|---|
| Healing | 1.52 M | mostly the target player (`resourceActor` 2), sometimes the healer; pets too |
| DamageTaken | 410 k | the player hit (`resourceActor` 2) |
| Casts (friendly) | 212 k | the caster |
| Threat | 7.3 k | the NPC swinging (`resourceActor` 1) |
| Casts (enemy) | 2.3 k | the NPC casting |

Buffs, Debuffs and Deaths carry none. Without damage taken by NPCs, NPC positions come only from their own swings and
casts: a sample every 8 to 15 s. Players have about 7 per second. KhadBot fetches damage taken by NPCs, which adds one
on every hit ("NPC positions from damage taken", below).

- **A hit carries its own position.** 97% of the mechanic damage rows looked at carry the hit player's
  position on that row, so whoever is hit has an exact position at that moment. An NPC's own cast row carries
  its position at the cast.
- **Some bosses stand on a few fixed spots**, and no position between two of them is ever recorded
  ([example](../encounter/midnight-season-2-positions.md#where-the-bosses-stand)).
- **`facing`** comes with every position: which way that unit faces ("Facing", below).

### Every channel surveyed

One request per `EventDataType` and hostility for the 60 s from 180 s into `H7z1fqDXjRTFnbtg:15` (a 618 s
wipe), measured with `scripts/wcl/probe_positions.py` (`survey`). A row has a position when it carries `x`
and `y`; `resourceActor` says whose.

| Channel | Rows a minute | With x/y | Whose position |
|---|---|---|---|
| All (either hostility; the same rows) | 53,000+ (first page of 10,000) | 61% | players, pets and NPCs: every channel below, merged |
| DamageDone, Friendlies | 9,500 (whole pull) | 99.5% | the NPC hit (`resourceActor` 2) |
| DamageTaken, Enemies | 9,500 (whole pull) | 99.5% | the same rows as DamageDone Friendlies |
| DamageTaken, Friendlies | 2,312 | 90% | the player hit; the NPC attacker never |
| DamageDone, Enemies | 2,618 | 91% | the player or pet hit; the NPC attacker never |
| Healing, Friendlies | 10,300 | 76% | the healed player or pet, or the healer |
| Healing, Enemies | 0 | | |
| Casts, Friendlies | 1,275 | 84% | the caster (players only) |
| Casts, Enemies | 52 | 17% | the NPC casting, or the player it aims at |
| Resources, Friendlies | 1,323 | 100% | players and pets (spending and gaining mana, energy, combo points) |
| Resources, Enemies | 0 | | |
| Threat, Friendlies | 118 | 59% | the NPC swinging (the `cast` rows; `death` and `applydebuff` rows carry none) |
| Threat, Enemies | 1,372 | 97% | the player or pet generating threat |
| Buffs, Friendlies | 9,456 | 0% | |
| Buffs, Enemies | 15 | 0% | |
| Debuffs, Friendlies | 377 | 0% | |
| Debuffs, Enemies | 3,731 | 0% | |
| Deaths, Friendlies | 0 | | |
| Deaths, Enemies | 17 | 0% | |
| Summons, Friendlies | 182 | 0% | |
| Summons, Enemies | 0 | | |
| Dispels, Interrupts, CombatantInfo (both hostilities) | 0 to 22 | 0% | |

- **Only damage taken by NPCs places an NPC that does not swing or cast.** Nothing else with an NPC on it carries
  a position: Casts (Enemies) and Threat (Friendlies) place only an NPC's own actions, Resources, Healing and the
  other damage streams place players and pets, and Buffs, Debuffs and Deaths on the Enemies side name NPC
  units (`targetID`, `targetInstance`) without a position.
- **Summons are pets only.** All 1,896 `summon` rows in the pull are players summoning pets; the Enemies side has
  none, so an NPC add's spawn is not an event (see "Instances and positions" in `report-data.md`).
- **Enemy deaths are already fetched.** `Deaths` with `hostilityType: Enemies` returns the 69 NPC deaths of the
  whole of `H7z1fqDXjRTFnbtg:15` in one page (1 point, 11 KB, 0 positions; `probe_positions.py`): the same 69 rows
  (timestamp, target and instance) as the `death` rows in the Threat (Friendlies) pages ingest fetches, so the
  extra request adds nothing. The rows name the `killerID` and `killingAbilityGameID`.
- **`All` ignores hostility.** Both requests returned the same first page.

### NPC positions from damage taken

Damage taken by NPCs (`DamageTaken` with `hostilityType: Enemies`; the same rows as `DamageDone` Friendlies, which
costs more) puts the hit NPC's position on 99.5% of its 98,010 rows on the pull above. Its cost is in
`report-data.md` ("Damage done to NPCs"). Seconds between one NPC unit's consecutive samples, from the recorded
pages of the pull without these rows ("today") and with them; `idle` is the share of the units' first-to-last sample
spans that lie in gaps over 2 s:

| NPC | Samples today | Median / p95 gap today | Idle today | Samples with | Median / p95 gap with | Idle with |
|---|---|---|---|---|---|---|
| The boss | 74 | 4.8 / 21.6 s | 100% | 23,610 | 0.01 / 0.0 s | 28% (longest gap 119 s) |
| A common add (62 units) | 223 | 2.0 / 5.5 s | 90% | 19,200 | 0.03 / 0.1 s | 0% |

Every NPC of the pull is in [Midnight Season 2's
figures](../encounter/midnight-season-2-positions.md#samples-per-npc-with-and-without-damage-taken).

- **A unit is placed only while someone hits it.** Samples arrive in bursts (the medians are tens of
  milliseconds), and a unit nobody hits for a while has a gap. One that is never hit, or
  exists only as a debuff's target, stays unplaced.
- **Every enemy death gets a position.** With these rows each of the 69 NPC deaths has a sample for that unit
  within 1 s (27 of 69 today, 45 within 2 s, 66 within 10 s).
- The count of units is by (actor, instance) pair, which splits a unique NPC across rows that do and do not
  carry an instance, so unit counts are approximate.

### Scale: 1 yard = 100 units

Player speed between consecutive samples 0.4 to 1.5 s apart (128 k segments) peaks at 700 to 750 units/s,
the 7 yards/s base run speed. Smaller peaks at about 1,000 and 1,450 units/s are speed boosts. The measured radii of
known abilities agree with that scale ([figures](../encounter/midnight-season-2-positions.md#distances)).

### Freshness

The age of each living player's latest sample at 501 mechanic moments (six casts and one debuff's removals).
Roles per pull: tank = 10 or more swings taken from a boss; melee = median distance to the boss's current
spot under 2,500; ranged = the rest.

| Role | Player-moments | p50 | p90 | p95 | p99 | Over 1 s |
|---|---|---|---|---|---|---|
| Tank | 897 | 80 ms | 294 ms | 399 ms | 697 ms | 0.2% |
| Melee | 1,061 | 124 ms | 431 ms | 551 ms | 818 ms | 0.2% |
| Ranged | 7,322 | 104 ms | 375 ms | 502 ms | 813 ms | 0.5% |
| The boss | 501 | 2.4 s | 23.9 s | 28.7 s | 31.7 s | |

- At 7 yards/s, a 0.5 s old sample is up to 3.5 yards out for a player who is running. That is close to a
  5- or 7-yard radius, so a rule should prefer the hit row's own position and treat an older sample as
  uncertain.
- A boss's stale samples matter less when it stands on fixed spots, and its own cast rows always carry its exact
  position.

### Which questions positions answer

- **Yes:** whether a boss's holder was in melee range, who failed to spread, and who stood in a soak.
- **Measurable, not verifiable:** who stood inside an area whose hit is the same for everyone, since no damage confirms
  its size.
- **Often the damage already says it.** Where hits inside an area differ from those outside, a damage rule finds the
  same players without positions.
- **A hit row's own position is exact** (0 to 15 ms old at p95), and other players' are at most 1 s old. An NPC that
  only swings while tanked can be 6 s old or more, or have no sample at all.

The measurements are in [Midnight Season 2's
figures](../encounter/midnight-season-2-positions.md#which-questions-positions-answer).

### Shape and cost

| Form | Extra storage on the 47 pulls (events: 2.97 M rows, 38.7 MB) |
|---|---|
| Columns on every event row (the 62-pull spike above) | +39% |
| Separate per-pull table `t_ms, actor_id, instance, x, y` (2.02 M rows) | +11.5 MB (+30%) |
| The same, keeping only rows where the position changed | +7.1 MB (+18%), but loses "still there at t" |

A per-pull table reads in about 7 ms. An as-of lookup of 1,000 (actor, time) probes takes 1.5 to 3.3 ms after the
first call. Normalize already parses every page, so the extra work is about the 2 s per night the columns
spike measured.

## Thinning for the replay

`GET /v1/reports/{code}/pulls/{fight}/positions` keeps a player's sample only when it is at least 200 ms after the
last one kept (or on a new map), and every NPC sample (`api/positions.py`). To check that, each dropped sample of
every player on the longest recorded pull (`H7z1fqDXjRTFnbtg:15`, 618 s, 95,743 samples) was compared with the
position interpolated linearly between its two neighbours in the thinned track, where those are at most 1.5 s apart. Measured with a scratch script outside the codebase:

| Interval | Samples kept | Compared | Error p50 | p95 | p99 |
|---|---|---|---|---|---|
| 100 ms | 50,785 | 44,944 | 0.00 yd | 0.24 yd | 0.48 yd |
| **200 ms** | 35,754 | 59,946 | 0.00 yd | **0.46 yd** | 0.89 yd |
| 300 ms | 27,636 | 68,070 | 0.01 yd | 0.68 yd | 1.25 yd |
| 500 ms | 18,927 | 76,731 | 0.05 yd | 1.08 yd | 2.04 yd |

The 123 s Mythic pull `H7z1fqDXjRTFnbtg:23` gives 0.55 yd at p95 for 200 ms. Under half a yard at p95 is well below
a player's width on the map, and 200 ms keeps 37% of the samples, so 200 ms stays. The largest errors (10 to 16 yards)
are teleports and knockbacks, which no interpolation follows.

### Between samples

How far a unit really was from where a rule puts it in a gap it moved over 1 yard in, mean / p95 in yards. Samples of
three pulls fetched with the damage NPCs take were hidden to make the gaps (a scratch script outside the codebase):

| Gap | Boss, held | Boss, straight line | Add, held | Add, straight line | Player, held | Player, straight line |
|---|---|---|---|---|---|---|
| 2 s | 4.0 / 12.9 | 1.6 / 4.2 | 1.7 / 4.2 | 0.4 / 1.8 | 3.6 / 11.6 | 1.8 / 4.7 |
| 5 s | 6.5 / 22.3 | 3.0 / 8.3 | 3.6 / 10.7 | 1.3 / 5.7 | 6.5 / 23.6 | 3.4 / 9.6 |
| 8 s | 7.4 / 31.0 | 4.6 / 13.4 | 5.1 / 16.3 | 2.1 / 9.6 | 8.3 / 30.0 | 4.9 / 14.9 |
| 18 s | 10.7 / 41.3 | 7.1 / 21.6 | 12.1 / 32.6 | 5.1 / 19.6 | 13.7 / 46.7 | 9.2 / 26.4 |

So the replay moves units through gaps (WEB-129). Averaging the thinned path over 150 ms to either side cuts the p90
change in a moving player's speed per 50 ms from 2.2 to 1.4 yards/s, and leaves the error at p95 as it was (0.43 and
0.45 yards).

A hit can land on a unit just after it died: 13 of those pulls' 50 NPC deaths have a last sample up to 0.5 s later. The
positions route drops samples up to 1 s after a unit's death.

## World coordinates

`x` and `y` are the game's world coordinates in hundredths of a yard, with the axes swapped:

| Game | From WCL |
|---|---|
| World X (north) | `y / 100` |
| World Y (west) | `-x / 100` |

`to_world` (`encounter/analysis/positions.py`) is the one conversion, and the API serves only world yards.

`mapID` is a `UiMap` ID. Each floor's `UiMapAssignment` rows give its world bounds (`Region_0`, `Region_1` = min X, min
Y; `Region_3`, `Region_4` = max X, max Y) and its `MapID`. Several floors hold more than one boss, so a view of one boss
crops to that boss's own samples, not the floor. A few samples carry `mapID` 0, and a few hits on an NPC carry
`x` and `y` of exactly 0 on a real `mapID` (2 on one add in `c2Rd93HJg6Tv1kYw:8`): neither says where the unit was, so
the replay drops both (`placed_samples`).

## Facing

`facing` belongs to the unit `resourceActor` names, like the position beside it. It is in hundredths of a radian and
grows clockwise, from -786 to -158, so the direction in WCL's raw `x` and `y` is `-facing / 100`. In world coordinates
the heading is `-facing / 100 - pi / 2`, 0 to 2 pi, with 0 north and pi / 2 west (`world_heading`).

KhadBot keeps it for bosses and other NPCs, beside the position table and outside its hash (ENC-93). A sample is kept
when the facing changes or 250 ms have passed, so its age reads at most 250 ms too old. Two rows of one unit at one
millisecond rarely disagree (6 of 68,177 moments in 480 local pulls, by 60 to 170 degrees); that moment is stored as
unknown. The longest fixture pull's 62,605 moments take 25 KB. `FacingIndex` (`encounter/analysis/positions.py`) looks a
unit's facing up at a moment, with its age.

### When a caster's facing is known

| Enemy cast row | Has a facing at most 1 s old |
|---|---|
| `cast` (the finish), 480 local pulls | 94% (46,397 of 49,102), on the row itself |
| `begincast` (the start), 480 local pulls, fetched without damage taken by NPCs | 26% (4,375 of 16,556) |
| `begincast`, 7 fixture pulls, fetched with it | 67% (167 of 250) |

A `begincast` row never carries a facing, so at the start it comes from an earlier row. For many casts the aim is
therefore first known at the finish, and a cast shown as it happens has no direction to draw until then.

### Does the facing give a frontal's aim?

On some spells only. A frontal's cone turned to the caster's facing at the finish holds nearly every recorded hit on
some, and under a third on others; on a few the facing logged at the finish is an old one. So each frontal's `aim` is
measured before it is written ([replay-aims.md](../encounter/replay-aims.md)). A season's figures are in its own file
([Midnight Season 2](../encounter/midnight-season-2.md#the-logged-facing-against-the-player-hit)).

### Arena backgrounds

The one image drawn under positions is the boss's own [arena background](../arena-backgrounds/README.md), which covers
exactly its `bounds` in world yards. A position sits `u = (max_y - Y) / (max_y - min_y)` of the way from its left edge
and `v = (max_x - X) / (max_x - min_x)` from its top. `GET /v1/art/arenas` lists the uploaded ones. The game's own
minimap and painted maps aren't used (DATA-13).

## Open questions

- **Boss size.** Distances are measured from a boss's centre, and its size is not known, so a radius measured from it
  can't be confirmed from positions alone.
