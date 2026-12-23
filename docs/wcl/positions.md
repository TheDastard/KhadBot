# WarcraftLogs API: instances and positions

## Instances and positions

- **`sourceInstance` / `targetInstance`** number NPCs that share one actor ID (both Weakened Doomscales are one
  actor; Blightscale Rawlings 51 to 54 are one actor). They appear on every data type and are null for unique
  actors and players. KhadBot keeps them as `source_instance` / `target_instance`.
- **Positions**: events with `includeResources` carry `x`, `y`, `facing` and `mapID` for one unit,
  `resourceActor` saying which (1 source, 2 target). 73% of rows in the 62 recorded pulls have one. They cost
  nothing extra to fetch (already in the raw pages). Measured over the 62 pulls with a scratch spike outside the
  codebase: parquet 54.0 MB -> 75.0 MB (+39%); normalize 20.1 s -> 26.1 s in total (about 2 s per night); reading a
  pull 20 -> 22 ms median; an as-of query for the boss-to-target distance at every swing about 8 ms per pull. What
  the positions are good for is in **Position data** below.
- **NPCs have no spawn event.** No fetched data type records an NPC appearing. Its first event (a cast, a melee
  swing, damage, or a player's cast aimed at it) is the earliest sign of it, so its spawn time is unknown, and
  its first position comes from that event, after it may have moved. Something a player carries as a debuff (an
  egg on Ula'tek) isn't an actor at all; only the debuff shows it.
- **Some NPCs appear only as targets.** An NPC that deals no damage and never swings shows up only in its own
  casts and in players' casts aimed at it, with no death in the Threat data (the Venomous Heart on Ula'tek).

## Position data

Measured on the 47 Heroic Ula'tek pulls from the raw pages in `KHADBOT_DATA_DIR`, with scratch scripts outside the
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

Buffs, Debuffs and Deaths carry none. Without damage taken by NPCs, NPC positions come only from their own swings
and casts: Ula'tek has a sample about every 8 s, and Gore Rattle (259555) about every 15 s. Players have about 7 per
second. KhadBot fetches damage taken by NPCs, which adds one on every hit ("NPC positions from damage taken", below).

- **A hit carries its own position.** 97% of the mechanic damage rows looked at below carry the hit player's
  position on that row, so whoever is hit has an exact position at that moment. An NPC's own cast row carries
  its position at the cast.
- **The bosses stay on fixed spots.** Ula'tek is only ever seen at 7 spots: one in Stage One, two in Stage
  Two and four in Stage Three. Gore Rattle is seen at 4 (two from 8 to 62 s, two from 73 to 128 s). The
  Spectral Coil NPCs use 8. A position between two of these spots is never recorded.
- `facing` runs from -786 to -158 (a span of 628, so radians × 100 with an offset). Nothing below needed it.

### Every channel surveyed

One request per `EventDataType` and hostility for the 60 s from 180 s into `H7z1fqDXjRTFnbtg:15` (a 618 s
Ula'tek wipe), measured with `scripts/wcl/probe_positions.py` (`survey`). A row has a position when it carries `x`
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
  extra request adds nothing. The rows name the
  `killerID` and `killingAbilityGameID`.
- **`All` ignores hostility.** Both requests returned the same first page.

### NPC positions from damage taken

Damage taken by NPCs (`DamageTaken` with `hostilityType: Enemies`; the same rows as `DamageDone` Friendlies, which
costs more) puts the hit NPC's position on 99.5% of its 98,010 rows on the pull above. Its cost is in
`report-data.md` ("Damage done to NPCs"). Seconds between one NPC unit's consecutive samples, from the recorded
pages of the pull without these rows ("today") and with them; `idle` is the share of the units' first-to-last sample
spans that lie in gaps over 2 s:

| NPC | Samples today | Median / p95 gap today | Idle today | Samples with | Median / p95 gap with | Idle with |
|---|---|---|---|---|---|---|
| Ula'tek | 74 | 4.8 / 21.6 s | 100% | 23,610 | 0.01 / 0.0 s | 28% (longest gap 119 s) |
| Blightscale Rawling (62 units) | 223 | 2.0 / 5.5 s | 90% | 19,200 | 0.03 / 0.1 s | 0% |
| Venomous Heart | 3 | 219 / 289 s | 100% | 3,983 | 0.01 / 0.0 s | 87% (longest gap 269 s) |
| Weakened Doomscale (2) | 19 | 3.5 / 13.7 s | 100% | 3,669 | 0.02 / 0.1 s | 0% |
| Gore Rattle (14) | 26 | 7.5 / 15.0 s | 100% | 3,554 | 0.02 / 0.1 s | 0% |
| Doomscale Warden (2) | 22 | 3.1 / 7.2 s | 100% | 3,289 | 0.02 / 0.1 s | 0% |
| Blightscale Shrieker (3) | 21 | 2.4 / 8.2 s | 100% | 2,961 | 0.02 / 0.1 s | 0% |
| Blightscale Clutch (15 to 18) | 15 | one sample each | | 2,359 | 0.04 / 0.2 s | 5% |
| Spectral Coil (10) | 10 | one sample each | | 10 | never hit | |

- **A unit is placed only while someone hits it.** Samples arrive in bursts (the medians are tens of
  milliseconds), and a unit nobody hits for a while has a gap: Ula'tek's longest is 119 s and the Venomous Heart's 269
  s, both while no one damaged them. Spectral Coils, which are never hit, and the two Doomscale Eggs, which exist
  only as a debuff's target, stay unplaced.
- **Every enemy death gets a position.** With these rows each of the 69 NPC deaths has a sample for that unit
  within 1 s (27 of 69 today, 45 within 2 s, 66 within 10 s).
- The count of units is by (actor, instance) pair, which splits a unique NPC such as Ula'tek across rows that do and
  do not carry an instance, so the unit counts here (Ula'tek 5 seen, 1 placed) are approximate.

### Scale: 1 yard = 100 units

Player speed between consecutive samples 0.4 to 1.5 s apart (128 k segments) peaks at 700 to 750 units/s,
the 7 yards/s base run speed. Smaller peaks at about 1,000 and 1,450 units/s are speed boosts. Every radius
below agrees with that scale.

| Anchor | Distance in units |
|---|---|
| Ula'tek to the target of her melee swings (n=932, target sample ≤ 1 s old) | 1,336 to 2,043 (p5 to p95), median 1,609, max 3,028 |
| Gore Rattle to the target of its melee swings (n=399) | 810 to 1,714 (p5 to p95), median 1,106, max 3,066 |
| Circling Prey hits over 1M before mitigation (n=5), from Ula'tek at her cast | 1,381 to 2,447 |
| Circling Prey hits under 1M (n=228) | 3,057 to 8,203 |
| Volatile Purge: another erupter within this distance of each player hit 2 or 3 times (n=17) | 135 to 515 |
| Volatile Purge: nearest other erupter for erupters hit once (n=244) | 448 and up |
| Serpent's Bite: nearest bitten player, players given Ingested Venom (n=300) | 23 to 660 (p0 to p95) |
| Serpent's Bite: nearest bitten player, players not given it (n=45) | 373 to 3,763, p5 752 |
| Spectral Coils: Soul Constrictor recipients, from that coil's cast position (n=2,293) | all but 1 within 3,000 |

The Circling Prey split is a clean gap with no overlap. It is measured from Ula'tek's centre, and her size is
not known, so it can't confirm the 13-yard radius itself.

### Freshness

The age of each living player's latest sample at 501 mechanic moments (the casts of Unchecked Rage, Rattler Slam,
Mephitic Thrash, Circling Prey, Serpent's Bite and Spectral Coil, and Volatile Purge debuff removals). Roles per
pull: tank = 10 or more swings taken from Ula'tek or Gore Rattle; melee = median distance to Ula'tek's current
spot under 2,500; ranged = the rest.

| Role | Player-moments | p50 | p90 | p95 | p99 | Over 1 s |
|---|---|---|---|---|---|---|
| Tank | 897 | 80 ms | 294 ms | 399 ms | 697 ms | 0.2% |
| Melee | 1,061 | 124 ms | 431 ms | 551 ms | 818 ms | 0.2% |
| Ranged | 7,322 | 104 ms | 375 ms | 502 ms | 813 ms | 0.5% |
| Ula'tek (boss) | 501 | 2.4 s | 23.9 s | 28.7 s | 31.7 s | |

- At 7 yards/s, a 0.5 s old sample is up to 3.5 yards out for a player who is running. That is close to the
  5- and 7-yard radii below, so a rule should prefer the hit row's own position and treat an older sample as
  uncertain.
- Ula'tek's stale samples matter less than they look, because her position only changes from one fixed spot to
  another. Across 74 spot changes, the gap between the last sample at the old spot and the first at the new one is
  6.2 s at the median and 58 s at most. Her own cast rows always carry her exact position.

### Freshness on Mythic

Sample ages at the hits of the Mythic mechanics the position rules were built for (`annotate/placement.py`), on
the recorded Mythic pulls in `KHADBOT_DATA_DIR`, measured with scratch scripts outside the codebase:

| At the hits of | Unit | n | p50 | p95 | Max | 1 s or less |
|---|---|---|---|---|---|---|
| Ula'tek Fester Burst, Mephitic Thrash; Vashnik Deadly Venom; Twin Fangs Coiling Ichor; Protovenom Eruption; Stygian Burst | Player hit | 7,805 | 0 ms | 0 to 15 ms | 951 ms | 100% |
| Coiling Ichor | Other marked players | 6,109 | 0 ms | 167 ms | 951 ms | 100% |
| Stygian Burst | Other infected players | 704 | 79 ms | 446 ms | 814 ms | 100% |
| Protovenom Eruption | Other carriers | 1,334 | 92 ms | 3.1 s | 49.8 s | 94.5% |
| Mephitic Thrash | Gore Rattle (259555) | 3,784 | 2.0 s | 6.0 s | 6.1 s | 19% |
| Vashnik Deadly Venom | Vashnik (259181) | 309 | 2.7 s | 7.5 s | 10.5 s | 18% |
| Fester Burst | The bursting Blightscale Wretch (263942) | 466 of 620 | 6.2 s | 17.7 s | 23.8 s | 13% |

- 68 of the 73 Protovenom carrier samples over 1 s old belong to dead players whose debuff was never removed;
  nearest-carrier blame skips dead carriers.
- A Wretch is tanked and moves, but swings only while tanked: before its first burst it has no sample at all
  (154 of 620 hits), and its latest sample is often from another spot.

### Which questions positions answer

| Question | Answer | Evidence |
|---|---|---|
| Was the aggro holder in melee range at Unchecked Rage or Rattler Slam? | **Yes.** | Raid-wide hits, so the holder's position is on their own hit row (age 0 to 500 ms). Of 21 Unchecked Rages, 9 had a living holder 3,092 to 5,546 units away, beyond all 932 of Ula'tek's swings. 10 had a holder who had already died: 8 in one wipe (`H7z1fqDXjRTFnbtg:10`, holder dead 1.7 s before the first) and 2 within 0.11 s of the death. 2 had no holder. Of 10 Rattler Slams, 6 had a living holder 2,106 to 5,187 away (Gore Rattle's swings: p95 1,714), 1 had a holder dead 1.6 s earlier, and 3 had no holder. Every holder in range was dead, so death and distance together separate "tank out of position", "tank died" and "nobody had aggro". |
| Who stood inside Mephitic Thrash's 35 yards? | **Measurable, not verifiable.** | All 22 players are hit at every impact for the same amount (unmitigated median 401,660 outside 3,500 units, 416,240 inside), so nothing in the damage confirms the radius or the sweep's shape. Of 1,922 impacts, 74 were within 3,500 of Gore Rattle: 59 on the tail's own aggro holder, who has to stand there, and 15 on other players over 13 casts. |
| Who stood inside Circling Prey's 13 yards? | **Yes, but the damage already says so.** | The over-1M hits sit 1,381 to 2,447 from Ula'tek and every other hit is over 3,057 away. The existing `hit_amount_gt` rule finds the same players. |
| Who failed to spread for Volatile Purge? | **Yes; the radius is about 5 yards.** | 21 eruptions, 10 to 19 erupters each. Every player hit 2 or 3 times had another erupter within 515 units; no erupter hit once had one closer than 448. The existing `hits_per_cluster_gt 1` rule finds the failures from damage; positions add whose eruption they stood in. |
| Who stood in a soak? | **Yes, for both soaks.** | Serpent's Bite (27 bites, mostly 3 bitten at once): 291 of 300 players given Ingested Venom stood within 700 units (7 yards) of a bitten player, against 2 of 45 not given it. Spectral Coils: unmitigated damage is the same for everyone at an impact, but Soul Constrictor from a coil lands on the players within about 3,000 units (30 yards) of that coil: 2,292 of 2,293 recipients were inside, and 83 of 3,089 non-recipients were within 2,750. |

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
position interpolated linearly between its two neighbours in the thinned track, where those are at most 1.5 s apart
(the replay does not draw across a longer gap). Measured with a scratch script outside the codebase:

| Interval | Samples kept | Compared | Error p50 | p95 | p99 |
|---|---|---|---|---|---|
| 100 ms | 50,785 | 44,944 | 0.00 yd | 0.24 yd | 0.48 yd |
| **200 ms** | 35,754 | 59,946 | 0.00 yd | **0.46 yd** | 0.89 yd |
| 300 ms | 27,636 | 68,070 | 0.01 yd | 0.68 yd | 1.25 yd |
| 500 ms | 18,927 | 76,731 | 0.05 yd | 1.08 yd | 2.04 yd |

The 123 s Mythic pull `H7z1fqDXjRTFnbtg:23` gives 0.55 yd at p95 for 200 ms. Under half a yard at p95 is well below
a player's width on the map, and 200 ms keeps 37% of the samples, so 200 ms stays. The largest errors (10 to 16 yards)
are teleports and knockbacks, which no interpolation follows.

## Map coordinates and floor art

Source: the game client's tables and files for builds 12.1.7.71586 and 12.2.0.71569, checked against the position
samples of every recorded pull.

### World coordinates

`x` and `y` are the game's world coordinates in hundredths of a yard, with the axes swapped:

| Game | From WCL |
|---|---|
| World X (north) | `y / 100` |
| World Y (west) | `-x / 100` |

`to_world` (`encounter/analysis/positions.py`) is the one conversion, and the API serves only world yards.

`mapID` is a `UiMap` ID. Each floor's `UiMapAssignment` rows give its world bounds (`Region_0`, `Region_1` = min X,
min Y; `Region_3`, `Region_4` = max X, max Y) and its `MapID`. Several floors hold more than one boss (Venomous
Abyss UiMaps 2608 and 2609, Worldcore 2709), so a view of one boss crops to that boss's own samples, not the floor.
A few samples carry `mapID` 0.

### World map art

The floor's painted map: `UiMapXMapArt` → `UiMapArt` → `UiMapArtTile`, 12 tiles of 256 px in 3 rows of 4, each a
client file fetched as for boss art (`docs/game-art.md`). The bounds cover the top-left 1002 × 668 px of the
1024 × 768 grid, so on that area:

- `u = (maxY − worldY) / (maxY − minY)`, left to right
- `v = (maxX − worldX) / (maxX − minX)`, top to bottom

It is hand-painted, at about 1.3 px per yard on the Venomous Abyss floors.

### Minimap tiles

The top-down render of the real geometry, the better backdrop where it exists. There is no db2 table for it: the
map's WDT (the client file `Map.WdtFileDataID` names) has a `MAID` chunk with eight file IDs per
64 × 64 terrain tile, the eighth being the minimap texture. Each is a 512 px BLP covering 533⅓ yards (0.96 px per
yard). Tile (row, col) spans world X from (32 − row) × 533⅓ down and world Y from (32 − col) × 533⅓ down; right is
−Y and down is −X, as on the world map.

### The floor registry

`config/registries/floors.yaml` holds all of the above per floor (`UiMap` ID), generated by
`scripts/data/build_art_manifest.py` and checked by `khadbot.api.floors.load_floors`: `bounds`, the 12
`world_map_tiles` and the `minimap_tiles` (tile `row`, `col` and file ID) that overlap the bounds. Every recorded
position sample with a `mapID` other than 0 lies inside its floor's bounds. The recordings only hold samples on
`UiMap` 2610 (Ula'tek) and 2632 (Nymrissa Wavecaller); the other floors' bounds come from the client tables alone. A
floor with several `UiMapAssignment` rows takes the one with the lowest `OrderIndex`; the rest repeat it.

### Floor art

`upload_art.py` also stitches every floor of the floor registry into two PNGs, both cropped to exactly the floor's
world bounds, so one placement serves either (the formula and the tile geometry are in
"Map coordinates and floor art" above; the code is `scripts/data/floor_art.py`):

| Image | Made from | Result |
|---|---|---|
| World map (`art/floors/<uimap>-world.png`) | The 12 painted tiles (256 px, 3 rows of 4, row-major), joined to 1024 x 768, top-left 1002 x 668 kept | 1002 x 668, the hand-painted map |
| Minimap (`art/floors/<uimap>-minimap.png`) | The registry's 512 px minimap tiles, each placed by its terrain row and column and cropped to the bounds (0.96 px per yard); ground with no tile is black | A top-down render of the real geometry |

A position at world X = `wcl_y / 100`, world Y = `-wcl_x / 100` sits `u = (max_y - Y) / (max_y - min_y)` of the way
from the left and `v = (max_x - X) / (max_x - min_x)` from the top of either image.

**Blank rule.** A minimap pixel is empty when it is black (red, green and blue all at most 8) or the client's flat
filler grey (109, 112, 109, give or take 2 a channel; it surrounds the Venomous Abyss arenas). A minimap is blank when
fewer than 5 % of its pixels are not empty, and a blank minimap is not uploaded (and an earlier one drops out of the
index), so the replay draws the world map. Today only the Worldcore floors 2711 and 2713 are blank (all black); on
the two floors with recorded samples (2610 and 2632) the samples land on rendered ground. The rule is tested in
`tests/unit/scripts/data/test_floor_art.py`.

Floor images have their own index, `art/floors/index.json` (`"<uimap>-<kind>"` to the first 16 hex digits of the PNG's
SHA-256), written after the PNGs; only indexed images are served, so a blank minimap or a floor whose tile failed to
fetch is simply absent. A failed floor keeps what an earlier run stored, and the run exits 1. `--no-floors` skips the
floors. Two public routes in `api/art.py`:

- `GET /v1/art/floors`: `{floors, arenas, attribution}`. `arenas` holds the bosses' own backgrounds ([arena
  backgrounds](../arena-backgrounds/README.md)); `floors` one entry per registry floor in `UiMap` order: `uimap_id`,
  `name`, `bounds` (`min_x`, `min_y`, `max_x`, `max_y`, yards), `minimap_url` and `world_map_url`
  (`/v1/art/floors/<uimap>-<kind>.png?v=<hash>`), each null until that image is uploaded. Cacheable for an hour.
- `GET /v1/art/floors/<uimap>-minimap.png` and `-world.png`: the PNG with the year-long immutable cache. A floor
  outside the registry, an image the index does not name or a malformed name is 404 `art_not_found`.

## Open questions

- **Boss size.** Distances are measured from a boss's centre, and Ula'tek's size is not known, so a radius measured
  from her (Circling Prey's 13 yards) can't be confirmed from positions alone.
