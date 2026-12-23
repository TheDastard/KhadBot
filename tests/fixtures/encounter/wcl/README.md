# Synthetic WCL fixture (SYNTH01)

**This data is synthetic.** Nothing here comes from a real WarcraftLogs report. All
spell IDs are fake (900001 and up) and all actor names are invented. It exists so the
ingest, normalize, store and (later) annotation code can be tested offline.

Regenerate with `uv run python tests/fixtures/encounter/wcl/build_synth.py`. The generator is the
source of truth; the committed `SYNTH01/` tree is its output.

## Layout

Raw page cache layout, rooted here instead of `$KHADBOT_DATA_DIR/raw`:

    SYNTH01/report.json                              # GraphQL `reportData.report` object
    SYNTH01/<fight>/<DataType>[-Enemies]/<filter_hash>/page_NNN.json
    SYNTH01/<fight>/<DataType>[-Enemies]/<filter_hash>/_complete

`Enemies` hostility gets a `-Enemies` directory suffix so friendly and enemy `Casts` never
share a directory. Filter hashes: `Buffs` has two page sets, one per cooldown file:
`ability.id IN (900301,900302,900311)` (defensive) and `ability.id IN (902001,902002,902011)` (offensive);
enemy `Casts` uses `ability.id IN (900101,900201,900401,900501,900601)`; everything else, enemy `Buffs` included,
is `none`. Fixture ingest replays SYNTH01 per pull with these filters (`SYNTH_FILTERS` in
`tests/helpers/encounter/synth.py`); it has no batch streams.

## Pulls

| Fight | Outcome | Length | Purpose |
|-------|---------|--------|---------|
| 1 | wipe, fight 35% (boss HP 41%), phase 2 | 60 s | deaths, cutoff, missed interrupt, covered + uncovered window, unverified cooldown use |
| 2 | kill | 80 s | clean-ish kill; both Cataclysms covered; every interrupt lands |

## What each event exists to test

- **One-shot death** (fight 1, t=8 s): the player is healed to full at 7.9 s, then a 140k Swirl hit on a
  100k-HP player (`overkill` > 0, time-to-die ~0.1 s).
- **Multi-hit death** (fight 1, t=23 s): after Cataclysm, Fire Pool (ability 900102, deliberately *not* in
  the encounter file, so it shows up as unregistered damage) hits a player at 21, 22 and 23 s.
- **Deaths at the wipe cutoff / after it** (fight 1, t=41 s and t=50 s): with 5 players the
  cutoff is the 3rd death (Fire Pool at 41 s); the tank's death at 50 s is after it.
- **Kill with a death** (fight 2, t=55 s): Swirl then Fire Pool on the same player.
- **`any_hit` mechanic**: Swirl (900101) hits one player every 5 s.
- **Interrupt mechanic**: Shadow Bolt (900401) is interrupted at ~12 s in fight 1 and lands
  at 32 s (missed interrupt). Fight 2 interrupts all three casts.
- **Damage window**: Cataclysm (900201) at 20 s is covered by Link Totem (900301, cast at
  18 s, buff 18-26 s under its own aura ID 900311, as Spirit Link Totem's is); the one at 40 s is not.
- **Cooldown casts**: Link Totem and Guardian (900302) in fight 1; Link Totem x2 in fight 2.
- **Offensive cooldowns**: Battle Cry (902001) at 3 s in both fights buffs every player for 40 s under its own
  aura ID (902011), over the first Cataclysm and the first death, which must still show no defensive. Fight 1
  also has Fury (902002), the Mage's own buff, at 5 s.
- **Utility cooldowns** (casts only; no request fetches their auras): fight 1 has five, more than the
  digest's utility cap. Betadps casts Sprint (903002, personal) at 2, 20 and 40 s, the tank casts Stun
  (903001, enemy) on the add at 30 s and the healer casts Rally (903003, raid) at 45 s, so the cap keeps the
  raid-wide Rally. Fight 2 has one Stun at 30 s.
- **Phase trigger**: Boss cast of Phase Shift (900501) at 35 s (fight 1) and 30 s (fight 2).
- **hitPoints / maxHitPoints** on damage and heal events (target's HP after the event). The generator
  queues damage and heals and applies them in time order, so HP follows the fight's timeline.
- **Pagination**: fight 1 `DamageTaken` is two pages (`nextPageTimestamp` set on page 0).
- **Threat**: the boss swings at the tank every 2 s, one extra swing misses (no damage row), and Alphadps
  taunts the boss at 9.4 s and takes its next swing. As in real reports, the taunt cast is also in `Casts`
  and Threat repeats a player's death; normalize drops both copies. Threat also has the add's death at
  30 s in both fights and, on the kill, the boss's at its last millisecond, which no other data type has; normalize
  keeps them. The add is sampled again after its death (a cast at 32 s on the wipe, 34 s and 58 s on the kill),
  which the replay reads as alive again.
- **Enemy Buffs**: the add gains Synth Shield (900712) at 25 s in both fights (removed at 28 s and 29 s), and on
  the wipe the boss gains Synth Enrage (900711) at 50 s, with a second stack at 55 s and no removal.
- **Debuff duration / dispel**: Curse (900601) on the tank lasts 16 s in fight 1 (dispelled
  late) and 5 s in fight 2.
- **Pets**: actor 6 is owned by actor 3 and casts once, to test the friendly flag for pets.
- **Positions (generated, never recorded)**: so the dev loop and the end-to-end tests have something on the map,
  `build_synth.py` makes up where units stood. It is a script, not a measurement of any game. Every sample is on
  an invented floor (UiMap 900001) around world (1020, 520) yards. Each living player circles the boss on a fixed
  orbit and is sampled every 250 ms, on a Threat row that is a player's cast (normalize drops those rows from the
  events but keeps their position, as it does for real reports), and stops at their death. The boss and the add
  take a position from each of their own enemy casts and from every hit they take (below); the boss moves to a
  second spot at 35 s, and the add walks in from 5 s to 10 s and then stands.
- **Damage taken by NPCs** (`DamageTaken-Enemies`, one page each): the living players take turns hitting the boss
  every 500 ms (with filler abilities 900001 to 900003, 5,000 each), and Betadps hits the add (instance 1) every
  500 ms from 5 s until just before its death at 30 s. Each row carries the hit NPC's position and health
  (`resourceActor` 2, `hitPoints` of 10 M for the boss, 1 M for the add) and no `absorbed` field, as WCL's do. The
  boss's health falls evenly to the fight's boss HP. On the wipe nobody hits the boss from 44 s to 50 s, so its
  track has a 6 s gap there.
- **Builds** (`CombatantInfo`): one `combatantinfo` event per player at each pull's start, with fake spec IDs
  (9001+), talent node entries (910001+), set ID 9100 and a self-cast Synth Flask aura (900020). Node entries 910301,
  910302, 912001 and 912002 stand for the talents granting Link Totem, Guardian, Battle Cry and Fury: the healer has
  Link Totem's and Battle Cry's (and wears 4 set pieces), the Mage Guardian's and Fury's, and Alphadps Guardian's,
  which it never casts.

# Real WCL fixtures

Seven pulls recorded on 2026-10-11 from three public reports of one guild's Heroic Ula'tek progression
(encounter 3492, The Venomous Abyss). The full reports live only in `$KHADBOT_DATA_DIR`; these pulls were
copied from that raw cache. API notes and costs: `docs/wcl/`.

Each report directory has the full `report.json` (every fight), but only the listed fights have pages, so
ingest must pass `fight_ids` (fixture ingest passes the fights with pages). `bossPercentage` was merged into each
`report.json` afterwards (2026-10-11) from a live `fights { id bossPercentage }` query, when the report query started asking for it. Everything under a real report directory is stored in Git LFS (see
`.gitattributes` here); run `git lfs pull` if the pages are pointer files. Pre-commit hooks skip these
directories so the recorded bytes are never rewritten. Filters: `Threat` (Friendlies side) and every
other data type without a filter are unfiltered (`none`). The filtered specs are recorded twice:

- **Pinned** (the first recording): `Buffs` with the 17 cooldown IDs the registry held then (`3c12a331a193`), enemy
  `Casts` unfiltered, no offensive or enemy `Buffs`. Fixture ingest through WCL replay (unit tests, goldens, the
  stack seed, `build_fixture_data.py`; `ingest_recording` in `tests/helpers/encounter/real_fixtures.py`) asks for
  these, through `RECORDED_FILTERS`, so editing a registry or encounter file never changes them.
- **Current** (recorded 2026-12-04 with `scripts/data/record_wcl_fixture.py`): defensive `Buffs` (`34a542229c22`,
  recorded 2026-12-22), offensive `Buffs` (`82ec3b96d801`, recorded 2026-12-20), enemy `Buffs` (`none`) and enemy `Casts` filtered to the encounter file
  (`ca3cd3a332a0` for Ula'tek, `6f1318a83d96` for Nymrissa): what a stock ingest job asks for, which WCL replay
  serves. `CombatantInfo` (unfiltered, `none`) was recorded 2026-12-12 for every real pull, and
  damage taken by NPCs (`DamageTaken-Enemies`, `none`) 2026-12-22. Both have no filter to pin, so fixture ingest
  reads them too: NPC damage is 40 to 50% of a pull's normalized rows and 150 MB of the pages. `H7z1fqDXjRTFnbtg/batch/`
holds the ten batched specs' streams for fights 10 and 15 together. A
  registry or encounter-file edit changes these hashes; record the pulls again (`--dry-run` first lists what is
  missing).

| Pull | Outcome | Length | Why it is here |
|---|---|---|---|
| `H7z1fqDXjRTFnbtg:20` | Ula'tek kill, all 4 phases | 579 s | The clean kill. 11 deaths on a kill, one player dying twice (battle res). |
| `H7z1fqDXjRTFnbtg:15` | Ula'tek wipe at the enrage, Stage Three, 5.6% fight progress | 618 s | Failed Stage Three by attrition: 255 s in Stage Three, deaths in waves, ending in *Fury Unleashed* (the enrage). No enemy casts are recorded after 574 s. |
| `H7z1fqDXjRTFnbtg:10` | Ula'tek wipe, phase 1, boss 95% | 37 s | Early reset; 21-player raid. |
| `H7z1fqDXjRTFnbtg:23` | Mythic Nymrissa wipe, boss 78% | 123 s | Different encounter and difficulty; no phase transitions; WCL `size=20` with 22 players. |
| `trMgApZCVYkv3jdq:11` | Ula'tek wipe, phase 2, boss 53% | 244 s | Typical wipe from the wipe-heavy night; one player dying twice. |
| `trMgApZCVYkv3jdq:18` | Ula'tek wipe, 35 s into Stage Three (phase ID 4) | 398 s | No deaths before Stage Three, then 20 deaths in 3 s around *Unchecked Rage*: a collapse at the start of a stage. |
| `QkVa6GHRK8yfrTbw:14` | Ula'tek wipe, phase 1, boss 80% | 106 s | Early-learning wipe from the first night. |

# Recorded searches (`_search/`)

WCL's answers to the guild, character and server queries (`wcl/search.py`), recorded from the public guild Death and
Destruction on Skullcrusher-US and the character Dastard on the same server. Each file is WCL's whole GraphQL body,
plus `khadbotRecordedAt` and `khadbotPoints` (the query's measured cost). They are small JSON, so they are plain git,
not LFS (`.gitattributes`), and offline tests need no `git lfs pull`.

| Path | Answer |
|---|---|
| `regions.json` | `worldData.regions` |
| `servers/<region id>/page_NNN.json` | One page of a region's servers (1 US, 2 EU) |
| `guilds/<region>/<server>/<name>.json` | A guild's header, name lower case and percent-encoded |
| `guild_reports/<guild id>.json` | A guild's report listing |
| `characters/<region>/<server>/<name>.json` | A character with its recent reports |

The reports those listings name have their `report.json` here too (metadata only, no pages), so a replayed search
can build every night. Report discovery for ingest and seeding (`recorded_reports` in
`tests/helpers/encounter/real_fixtures.py`) counts only reports with at least one fight's pages, so these metadata-only directories are not taken for ingestable reports.
