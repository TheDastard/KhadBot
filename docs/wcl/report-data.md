# WarcraftLogs API: report metadata, events and threat

## Report metadata (`report.fights`, `report.masterData`)

`GET_REPORT_META` (`encounter/ingest/wcl_queries.py`, operation `GetReportMeta`) reads a report's fights, actors,
abilities (with each ability's `icon`, `docs/game-art.md`) and phase names, and its `visibility` and
`guild { id name }` (schema in `search.md`; `guild` is null for a personal log). The process job copies those two
into the `reports` read model, where the per-guild budget allowance and the usage ledger read the guild. It uses no
`[Database Points]` field; on the new limits it is user-eligible report data.

- **Who sends it.** Ingest, once per report; the report lookup (`GET /v1/lookup/report`, `api/raids/lookup.py`),
  on the signed-in user's token when they have one, else the app's; and a live watch poll (`costs.md`, "Live watch
  polls").
- **Cost: 2.01 points** for a raid night's metadata (measured before the query asked for `visibility` and `guild`):
  `H7z1fqDXjRTFnbtg` on the app token, with `rateLimitData.currentRequest` asked in the same request (`application`
  0, `user` 2.01, `total` 2.01, no database points; `access-and-points.md`, "Reading the counter"). The lookup
  reserves `KHADBOT_LOOKUP_POINTS` (2) from the budget and settles that estimate.
- **Caching.** The answer is cached as `raw/<code>/report.json` in the raw page cache (`docs/encounter/pipeline.md`,
  stage 1), with two keys of KhadBot's own: `khadbotFetchedWith` (`"user"` or `"app"`: which kind of token fetched
  it) and `khadbotFetchedAt` (when). Ingest never rewrites a cached copy. The lookup serves it while it stands: for
  good when it was fetched at least `KHADBOT_LOOKUP_SETTLED_AFTER_S` (six hours) after the log's last fight, else
  `KHADBOT_LOOKUP_META_MAX_AGE_S` (120 s), after which the next lookup fetches it again so new pulls of a live log
  appear. A lookup followed by opening a pull makes no second metadata request.

Every field below is confirmed on the live schema: `encounterID`, `name`, `difficulty`, `kill`, `startTime`,
`endTime`, `lastPhase`, `fightPercentage`, `bossPercentage`, `size`, `friendlyPlayers`,
`phaseTransitions { id startTime }`.

| Field | Meaning and quirks |
|---|---|
| `encounterID` | Boss encounter ID; `0` for trash. `fights(killType: Encounters)` drops trash. |
| `difficulty` | `4` Heroic, `5` Mythic. One report can mix difficulties (`H7z1fqDXjRTFnbtg` ends with Mythic pulls). |
| `startTime`, `endTime` | Milliseconds relative to the report start, not Unix time. |
| `fightPercentage` vs `bossPercentage` | Not the same. `bossPercentage` is the boss's health; `fightPercentage` is overall progress through the fight, so it is lower than boss health in later phases (`QkVa6GHRK8yfrTbw:20`: boss 38.62, fight 27.51). Both are about 0.01 on a kill. Keep both; use `fightPercentage` for "how close was the pull". |
| `lastPhase` | **The ordinal within its kind, not the phase ID.** Stages and intermissions are numbered separately, so a pull that ends in the first intermission reports `lastPhase=1` (`QkVa6GHRK8yfrTbw:19` ends in phase ID 3, an intermission). For a boss whose third phase is an intermission: phase IDs `[1,2]` report 2, `[1,2,3]` report 1 (intermission 1), `[1,2,3,4]` report 3 (Stage Three). Use the last `phaseTransitions` ID for the phase reached. |
| `phaseTransitions` | Phase IDs in order, with start times. Empty for some encounters, such as the recorded Lair fights. |
| `report.phases` | Per encounter: `phases { id name isIntermission }` and `separatesWipes`. This is what maps phase IDs to names. `GET_REPORT_META` requests `phases { encounterID phases { id name isIntermission } }`; refreshed metadata of the three reference reports gives the names in "Phase IDs" below. |
| `size` | **Not a reliable head count.** Mythic raids are locked to 20 except Lair fights, which allow 15 to 25. The `H7z1fqDXjRTFnbtg` Mythic Lair pulls report `size=20`, yet 22 players took part. |
| `friendlyPlayers` | Player actor IDs for the pull, and accurate: in all 62 recorded pulls every listed player has events in that pull, and no other player does. Take each pull's roster and raid size from here, never from `size` or report-wide actors. |
| `masterData.actors(type: "Player")` | Every player seen anywhere in the report, not the raid. `H7z1fqDXjRTFnbtg` lists 276 for a 22-player raid. |

### Phase IDs

Stages and intermissions share one run of IDs in the order they come, so IDs aren't stage numbers. Players count stages:
when the third phase is an intermission, their "phase 3" is phase ID 4. A season's names are in its own file
([Midnight Season 2](../encounter/midnight-season-2-recorded-nights.md#phase-ids)).

## Events (`report.events`)

`GET_EVENTS_PAGE` (operation `GetEventsPage`) fetches one page of one data type for one or more fights.

### Arguments and paging

- Arguments in use, all confirmed: `dataType` (`Deaths`, `DamageTaken`, `Casts`, `Buffs`, `Debuffs`, `Interrupts`,
  `Dispels`, `Healing`, `Threat`, `CombatantInfo`; the schema's `EventDataType` also has `All`, `DamageDone`,
  `Resources` and `Summons`, surveyed in `positions.md`), `hostilityType` (`Friendlies`, `Enemies`), `fightIDs`, `startTime`, `endTime`,
  `filterExpression`, `includeResources`, `limit`.
- Paged: follow `nextPageTimestamp` until it is null. A long pull needs up to 9 pages for Buffs or Healing.
- A request needs a `dataType`: a Friendlies request without one gets an internal server error (`probes.md`,
  "Merged-filter results").
- **Filter syntax.** `ability.id IN (633,1022,...)` (comma-separated, no spaces) is used for friendly Buffs (one
  request per cooldown file: defensive and offensive registry IDs) and enemy Casts (encounter-file ability IDs).
  `type = "heal"` on Healing is valid and returns exactly the `heal` rows (`probes.md`, "Cross-fight and heal-only
  results"); ingest doesn't use it, because Healing carries rows other code reads (below).
- **One request can cover many fights.** `fightIDs` takes a list, and every row's `fight` field names the fight
  it belongs to, so a multi-fight stream splits back into per-fight rows. With 25 fights no row named a fight that
  wasn't requested. Such a request can be slow: one 25-fight request took longer than the client's 30 s timeout and
  succeeded on a retry.

### What the rows hold

- **Deaths rows name no ability or source.** Every recorded `death` row has `abilityGameID: 0` and `sourceID: -1`;
  the killing blow is in `killingAbilityGameID` and the killer in `killerID`, for example
  `{"type":"death","sourceID":-1,"targetID":10,"abilityGameID":0,"killerID":233,"killingAbilityGameID":1301122}`.
  Normalize fills `ability_id` and `source_id` from those two fields. When several NPCs share the killer's actor
  the row also has `killerInstance` (21 of the 116 recorded deaths with a killer); normalize copies it into
  `source_instance`.
- `includeResources: true` adds `hitPoints` / `maxHitPoints` to events. About 85 to 90% of friendly `damage`
  events carry them across all 62 recorded pulls; the rest have none, so code must tolerate missing HP.
- Events also carry fields KhadBot ignores (`classResources`, `buffs`, `attackPower`, ...). They make raw pages
  large: a 10-minute pull is about 60 MB of compact JSON, mostly Healing.
- **Healing holds more than `heal` rows.** Across the seven recorded fixture pulls it also has `absorbed` rows
  (81,667: a shield absorbing a hit, named by the shield's spell), `removebuff` rows (14,075, mostly absorb
  shields ending, such as Anti-Magic Shell 48707), a few `removedebuff` rows, and `damage` rows from health
  redistribution (279: Tempered in Battle 469704, Spirit Link). Filtering Healing by `type` therefore drops
  data other code reads: redistribution damage counts as friendly damage and as hits in death windows, and a
  shield's `removebuff` may be its only aura row when Buffs doesn't request that spell.

### Casts and auras

From 47 recorded pulls of one boss ([details](../encounter/midnight-season-2-recorded-nights.md#log-investigations)).

- **A channeling NPC logs one `cast`, then nothing until the channel ends.** Its damage carries on, and some
  damage is never cast at all (an enrage). A quiet enemy Casts page doesn't mean the NPC did nothing:
  `H7z1fqDXjRTFnbtg:15` has no enemy cast in its last 44 s, a 20 s channel followed by an enrage that is never
  cast.
- **A filtered Casts page holds only the filtered IDs.** A cast whose ID isn't in the filter is missing even when
  the damage it leads to is listed: on `H7z1fqDXjRTFnbtg:15` the filtered page's last cast is at 567.4 s and the
  unfiltered page's at 573.7 s.
- **An aura's removal is logged before what removed it.** When a hit or a death takes an aura off a player, the
  `removedebuff` row comes first: the hit 0 to 50 ms later (rarely up to 200 ms), the death up to 200 ms later.
  Match a removal to what follows it, not what precedes it (1,235 removals of one debuff).
- **Friendly Casts carry the aimed target** (`targetID`) of player spells. A cast with no target names actor
  -1, the Environment. Auto-attacks and pet spells appear only on the Enemies side of Threat. Damage done to an NPC
  comes from damage taken by NPCs (next section).

### Damage done to NPCs (`DamageDone`)

KhadBot fetches this stream as `DamageTaken` with `hostilityType: Enemies` (spec key `DamageTaken-Enemies`), per pull
and unfiltered. Measured on `H7z1fqDXjRTFnbtg:15` (a 618 s Heroic wipe) with `scripts/wcl/probe_positions.py`, one
request chain per channel, each page 10,000 rows:

| Request over the whole pull | Points | Pages | Rows | Bytes | Wall |
|---|---|---|---|---|---|
| DamageDone, Friendlies | 12.53 | 10 | 98,010 | 54.4 MB | 9.6 s |
| DamageTaken, Enemies | 10.0 | 10 | 98,010 | 43.5 MB | 5.0 s |

- **They are the same rows.** Matching on timestamp, type, source, target, ability, amount and hit type, the two
  streams differ in 0 of 98,010 rows. `DamageDone` only adds a `buffs` field to every row (the source's auras, 10.9 MB
  of the difference) and costs 25% more points; `DamageTaken` with `hostilityType: Enemies` is the cheaper way to
  fetch the stream.
- **Rows** are `damage` events, 9,500 a minute: 75,080 by players and 22,930 by pets, every target an NPC. Fields:
  `timestamp`, `type`, `fight`, `sourceID`, `sourceInstance` (on 18%), `targetID`, `targetInstance` (on 48%),
  `abilityGameID`, `amount`, `mitigated` (on 10%), `unmitigatedAmount`, `overkill` (on the 87 rows that kill),
  `hitType`, `tick` (on 27%), `isAoE`, and, with `includeResources`, the unit's `hitPoints`, `maxHitPoints`, `x`,
  `y`, `facing`, `mapID`, `resourceActor` and the stat fields of the other data types. There is no `absorbed` field.
- **Positions are the NPC hit.** 97,528 rows (99.5%) carry `x`, `y`, `facing` and `mapID` with `resourceActor` 2, so
  the position and `hitPoints` are the target NPC's at the hit. The other 482 rows carry no position.
- **Points follow pages, not rows or bytes:** a request costs about 1 point per 10,000-row page, however large the
  page (a 4.3 MB Healing page and a 3 KB Deaths page both cost 1.0). Each `rate_limit()` read costs 1 point as well.
- **What it costs KhadBot per long pull** (`H7z1fqDXjRTFnbtg:15`, 618 s): 10 points (14 per pull before it, `costs.md`);
  43.5 MB of raw pages, 1.9 MB stored at zstd level 9; 98,010 more event rows, taking the pull's event parquet from
  1.82 MB to 3.64 MB; 62,222 more position samples (101,226 to 163,448), taking its position parquet from 0.55 MB to
  0.76 MB. Measured by ingesting the recorded pull with and without the probe's pages through WCL replay.
- **Normalize keeps every row** as a `DamageTaken` event (source friendly, target an NPC, `hp_pct` the NPC's), and
  each row's position is a sample of the NPC hit (`docs/encounter/pipeline.md`, "Normalize"). The rows are the
  damage amounts on enemies that a wrong-target rule needs; analysis that means damage on players filters on
  `target_friendly`.
- Per-NPC sample gaps with and without it, and enemy deaths, are in `positions.md` ("NPC positions from damage
  taken").

### Players' builds (`CombatantInfo`)

- `dataType: CombatantInfo` returns one `combatantinfo` event per player at the pull's start: spec, `talentTree`
  (SimC trait node entries with rank), `gear` (with `setID`), the `auras` already up and stats. Field list and the
  node-entry check: `probes.md`, "Combatant info results".
- KhadBot fetches it unfiltered, as a batched spec, for about 1 point for a pull alone (measured on
  `H7z1fqDXjRTFnbtg:10`, `scripts/wcl/probe_combatant_info.py`); a multi-fight request splits by each row's `fight`
  like the other data types. Every recorded fixture pull has it, and each pull's events name exactly its
  `friendlyPlayers`.
- **Batched it is far cheaper:** 480 pulls of 27 reports took 32 requests and 90 points, reading the counter included
  (`scripts/data/add_builds.py`). A report of 2 to 25 pulls costs 2 to 5, one of 26 to 50 about 4.
- Normalize keeps `sourceID`, `specID`, each talent's `id` and `rank`, the number of items per `setID` and each
  aura's `ability` and `source` (`PlayerBuild`, `docs/encounter/pipeline.md`). The rest (stats, item and bonus
  IDs, PvP talents) is dropped. An aura's `source` can be another player: a raid buff cast before the pull.

#### Builds for pulls already loaded

A pull loaded before builds were fetched has none, and loading its report again would fetch every request added since.
`scripts/data/add_builds.py` fetches `CombatantInfo` alone, up to 25 pulls a request, and writes only the builds, their
hash and the pull's manifest. It spends WCL points on the app's token (2 to 4 for a report of up to 25 pulls), stops
before `--max-points`, and never splits a failed request into one per pull. Stored reviews of those pulls go out of date.

```
uv run python scripts/data/add_builds.py --dry-run
uv run python scripts/data/add_builds.py --max-points 50 [--report <report code>]
```

## Threat data

`dataType: Threat` is in the live `EventDataType` enum. Probed on `trMgApZCVYkv3jdq:18` through `events`, `table`
and `graph`. **Nothing in it is a threat amount.** WCL's "threat" is target tracking: who is attacking whom.
`hostilityType` picks the direction.

| | Friendlies: NPCs attacking players | Enemies: players and pets attacking NPCs |
|---|---|---|
| `events` | 348 events, 0.1 MB. NPC melee swings as `cast` with `melee: true`, `abilityGameID: 1` (misses included: 30 boss swings against 29 melee damage rows); players' taunt casts; the taunt debuff landing on the NPC (`applydebuff`, player to NPC); **NPC** deaths. | 12.7k events, 4.9 MB, 2 pages. `cast` events from players and pets aimed at an NPC, including auto-attacks (4.8k) and pet spells (Fel Firebolt 1.8k); NPC-caused deaths. |
| `table` | Per player, per NPC type: bands of time that NPC was attacking the player (aggro), each with start and end event. 23 kB. | Per NPC, per player or pet: bands of time they were attacking it. 551 kB. |
| `graph` | Per player: how many NPCs were on them, as a count rising by 1 (max 8). | Per NPC: how many players and pets were on it (max 64). |

- No event carries an amount: only identity fields, `melee`, instance numbers and the resource snapshot. The
  Enemies side also leaves out healing (no Chain Heal, Prayer of Mending) and tank abilities with no single
  target (Revenge, Thrash, Ironfur), so it is not a feed for computing threat by hand.
- KhadBot fetches the Friendlies `events`, about 1 point per pull. Normalize drops the players' taunt casts
  (they repeat the Casts data) and keeps NPC swings, taunt debuffs and NPC deaths (no other fetched data type has
  NPC deaths; the Deaths fetch is players only); the positions route gives each NPC these death times. `Deaths`
  with `hostilityType: Enemies` holds the same rows, so it is not fetched (measured in `positions.md`, "Every
  channel surveyed"). The probe of all four views cost 14.8 points; both `events` sides cost 5.
- **WCL's aggro bands start on an NPC melee swing or a taunt debuff landing**, nothing else. On the probe pull a tank
  holds the boss from a Growl at 390.74 s to 397.14 s although it never swung at them. A band ends at a switch to
  another player, the NPC's death, or, after a quiet spell, somewhere after its last event.
  `encounter/analysis/aggro.py` rebuilds the bands from the Friendlies events, ending a quiet band at its last event
  after 20 s without a swing or taunt. Merged per NPC type and player and compared with WCL's table on three pulls from
  three nights:

  | Pull | WCL bands | Exact match | Share of WCL aggro time | Time ours calls aggro that WCL doesn't | Boss time on a different player |
  |---|---|---|---|---|---|
  | `trMgApZCVYkv3jdq:18` | 36 | 35 | 99.1% | 0 | 0 s |
  | `H7z1fqDXjRTFnbtg:20` (kill) | 67 | 65 | 95.1% | 0 | 0 s |
  | `QkVa6GHRK8yfrTbw:20` | 41 | 40 | 99.4% | 0 | 0 s |

  Every difference is WCL keeping a holder longer after the NPC stops swinging: one add on one tank at
  the same point of the first stage in all three pulls (WCL holds about 20 s past the band's start: 132.58 s against
  ours 127.71 s; 131.87 against 114.03; 131.78 against 128.18), and the boss in the kill's last 24 s (WCL holds
  to the pull end). No event in the stored data, the unfiltered enemy casts or the Enemies-side Threat events
  explains where WCL ends those bands. So the bands are reliable for *who* held aggro; how long a holder lasts
  once the NPC goes quiet is a convention. The first two pulls are unit tests against saved tables
  (`tests/fixtures/encounter/wcl_views/`); the third pull is not a recorded fixture.
- WCL's table merges all instances of one NPC type per player (two copies of an add on one player are one band);
  the events keep `sourceInstance`, so KhadBot's bands stay per instance.
- Taunt spell IDs seen so far: Taunt 355 (warrior), Growl 6795 (druid), Dark Command 56222 (death knight) and
  Challenging Shout 1161 (area taunt, no single target).
