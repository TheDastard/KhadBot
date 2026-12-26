# The example night

One guild's night on Mythic Vashnik the Malignant (encounter 3455, report `PXtykQ9xrwgJ81h3`): 16 wipes and a kill,
one file per pull named after its WCL fight ID. It is plain git, so every checkout and CI run has it, unlike the Git LFS
pages under `../wcl/`. The maintainer approved this one night, real player names included. **No other report's data goes
in this folder.**

It serves tests that need a whole night: what ended each pull, a verdict per death, what each raid cooldown met, the
raid's health lows and each mechanic's occurrences. Read it with `example_night()` or `example_pull(fight_id)`
(`tests/helpers/encounter/example_night.py`, whose models define the format).

## What a pull holds

| Field | Contents |
|---|---|
| `pull` | The stored `Pull` |
| `players` | Name, class and role of each player. `role_source` is `log` where no build is stored, as here (see the script) |
| `records` | The whole `StoredRecords` body: deaths, mechanics, cooldowns, damage windows and digest |
| `occurrences` | Every mechanic's clusters of hits, as rows; `clusters(mechanic_id)` turns them into `MechanicCluster`s |
| `failures` | The failures outside clusters (`unclustered_failures`), such as Malignance finishing its cast |
| `lives` | Each death, with the player's next resurrection and next own cast, for counting who is alive |
| `health` | Each player's lowest health reading per second, null where a second has none |
| `death_facts` | What each death's verdict reads that only the events hold: the hits of its last health bar, the failures before it, and the defensives ready |
| `cause_facts` | What the wipe rule reads that only the events hold: tanks, the damage that killed each player, every failure, usual damage per 10 s |
| `mechanic_occurrences` | Every occurrence of each mechanic with a failure rule, clean or failed, with each player's part in it |
| `casts` | Malignance's casts and the deaths of the totems casting it; `cast_records()` reads them as events |
| `raid_casts` | Every raid-wide defensive cast: its ref, who cast it and when its effect ended |
| `damage_per_s`, `healing_per_s` | Damage the raid took and healing it received in each second (`analysis/per_second.py`) |
| `full_health` | Each player's full health, as the wipe rule works it out from the log |

`views/night.json` holds, for every pull, who held the boss and when (`bands`, `taunts`) and the personal and external
defensives cast (`defensives`), for the Tanks view, and when each set of adds was opened (`set_openings`), for Burn
windows; `night_views()` reads it.

Left out: the other events, positions, other enemy casts and healing by player.

Fight 6 is a 19-second reset with no deaths, and fight 30 is the kill.

`NightPull.facts()` gives the wipe rule's whole input (`analysis.pull_facts.PullFacts`), without positions, so no death
is off the platform; `pull_records()` gives a `PullRecords` whose events raise when read.

## Rebuilding

    uv run python scripts/data/build_example_night.py --data-dir <the data directory that holds the night>

The script needs only the night's stored events in that directory (`events/PXtykQ9xrwgJ81h3/`), never the network or
its stored records, and only reads them. Rebuild when `RECORDS_VERSION` changes the records' format, or when a change to
Vashnik's encounter file or a registry should reach these tests: nothing regenerates the copy by itself.
