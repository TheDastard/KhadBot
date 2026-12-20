# Drafting encounter files from PTR logs

How a new raid's encounter files are first drafted, before guides exist: from WarcraftLogs (WCL) reports of PTR
testing and the PTR client's Dungeon Journal. The `draft-encounters` skill (`.claude/skills/draft-encounters/`) runs
the steps; this doc holds the facts it relies on. The file format is in [analysis-rules.md](analysis-rules.md) and
the failure rules in [failure-rules.md](failure-rules.md).

## Sources

| Source | Gives | Limits |
|---|---|---|
| Dungeon Journal, from wago.tools' published client tables (`scripts/data/dump_journal.py`) | Every boss's sections, intended responses, role notes, icon flags (tank, deadly, interruptible, ...), difficulties, spell IDs, and `DungeonEncounterID` | Spell IDs often differ from what WCL logs; `$s1`-style tooltip values stay unresolved |
| WCL PTR reports, ingested like any report | What the bosses cast and what it cost the raid, with timings | Heroic testing windows of a few hours per boss, often without a kill; see [How PTR data differs from live](#how-ptr-data-differs-from-live) |

DATA-8 and DATA-9 in `docs/decisions/game-data.md` set what may be used: published client data may be read for facts, never a
client extractor run against the game install. The journal dump holds Blizzard's full text, so it lives only under
`KHADBOT_DATA_DIR/journal/<build>/` (gitignored) and is deleted once the raid's files are drafted
([game-art.md](../game-art.md#game-client-data-and-blizzards-terms)). Encounter files use the journal to understand
each ability and put it in their own words.

## The journal

```
uv run python scripts/data/dump_journal.py --builds                          # wago's PTR builds, newest first
uv run python scripts/data/dump_journal.py --list-instances                  # journal instances of the newest build
uv run python scripts/data/dump_journal.py --instance 1327 --instance 1328   # one Markdown file per boss
```

- `--product wowxptr` (the default) is the PTR; `wow` is live. wago.tools can lag a new PTR build by hours; until
  the build is listed, its journal isn't available.
- The tables (Spell is about 30 MB) are downloaded once into `<out>/raw/` and reused.
- `index.tsv` maps journal encounter IDs to `DungeonEncounterID`, the encounter ID WCL uses on live reports.
- wago.tools publishes new PTR builds during testing, and the journal changes between them: all four of the
  Worldcore's first bosses changed between 12.2.0.71269 and 12.2.0.71371. Dump the newest build for each batch of
  logs and diff each boss's file against the build its encounter file cites.
- A raid can span journal instances: The Worldcore (1327) has eight bosses and its ninth, Noctinaxx, is filed under
  The Gearhold (1328).

## Choosing and ingesting reports

1. `uv run python scripts/data/list_report_fights.py <code> [<code> ...]` prints each report's zone, bosses, encounter
   IDs, pulls, kills and fight IDs, and an ingest estimate. It costs a few points per report.
2. Skip duplicates: guilds upload the same night twice, or a partial log and then the whole night
   (`4CfFta8Q9ABD1mhg` held the first 12 pulls of `26GPx4n7ChL9K8Tp`). Ingest the most complete report.
3. Ask the user before ingesting, with the estimate. One Heroic PTR pull costs about 7 points with no encounter file
   (232.5 points for 34 pulls of about 5 minutes; `POINTS_PER_PULL` in the script); a 20-player Mythic pull about 6
   (282.7 points for 49 pulls of about 3 minutes).
4. Ingest **before** any encounter file for those IDs exists. Ingest then fetches every enemy cast; with a file it
   fetches only the file's abilities, and a later file that adds an ability needs a refetch
   ([pipeline.md](pipeline.md)). `uv run python main.py ingest <code> --fights 1,2,3`.
   A new difficulty for bosses that already have files is ingested from a scratch worktree off `main` with the raid's
   folder removed (`git rm -r config/encounters/<folder>`), with `KHADBOT_DATA_DIR` set to the shared data directory.
   Run `uv sync --extra dev` there first: a fresh worktree's `.venv` lacks the `cli` extra that ingest imports.
   Remove the worktree afterwards.
5. Survey the stored pulls with `uv run python scripts/data/survey_pulls.py <code> <fight> [...]`: enemy damage on
   players, enemy casts with timings, auras on players, enemy units with spawn times and lowest health, and deaths.
   `digest <code> <fight> --unregistered` lists the damage no file registers yet.

A report still being logged (a testing night uploaded live) grows as the night goes on, and ingest reads its fight
list from the cache. Run `ingest <code> --refresh-meta` before ingesting fights added since the last ingest, or they
are reported as not found. Ingest a boss once its testing is over: a kill, or a later boss has started.

## How PTR data differs from live

Measured on the Worldcore's first two Heroic testing nights (`26GPx4n7ChL9K8Tp` and `mzYRfPraFW94Xh2N`) and its
two Mythic nights (`AycmtXxBFHk8V1Gz` and `1Pagt467ZL9Hjh8w`), build 12.2.0.

| Area | PTR | Effect on drafting |
|---|---|---|
| Zone and encounter IDs | Until WCL adds the raid, its reports have no zone and the journal's IDs (3540 to 3543); after, a PTR zone (60, "The Worldcore (PTR)") and encounter IDs offset by 50000 (53540 to 53543), on earlier reports too | Files go under `<ptr zone>-<slug>/` with the PTR IDs. Pulls ingested before WCL added the raid keep the old IDs until `ingest <code> --refresh-meta` |
| Boss actor | On the first night's report no actor has WCL's `Boss` sub-type, even when rechecked a day later; the second night's and the Mythic night's reports flag every boss | Check each report's actors. Without the flag, `boss_cast`, `boss_aura_applied` and `boss_hp_below` triggers never fire, every pull stays in its first phase, digests have no aggro section and read boss health as 100%. Check triggers by passing the boss actor by hand in a script |
| Phases | WCL reports none | `wcl_phase` triggers can't be used |
| Boss names | WCL may use a placeholder: Azhemoth is "Azerite Elemental" | Name the file from the journal |
| Spell IDs | The logs often use other IDs than the journal: on Azhemoth a dozen abilities, on Keth'rezar Abyssal Crush under 5 IDs | Every ID in a file comes from the logs; match journal abilities by name and behaviour, list mismatches in follow-ups |
| Difficulty | Heroic first, one window per boss, sometimes ending without a kill; a Mythic night later covered four bosses with 20 players | Entries list only the difficulties seen; what no pull reached gets no entry. A later difficulty extends the existing file: entries that fit both list both, others get an entry per difficulty |
| Raid size | Groups change mid-night: one Vixilath pull logged 11 players, the others 26 | Note such pulls; their counts don't compare |
| Player names | Some adds are logged under a player's name (The Oracle's Phantasms) | Never quote an NPC name that looks like a character's; compare repo text against `actors.parquet` player names |
| Unit types | Some adds are logged as pets with no owner (Keth'rezar's Phantasmal Echo, Vixilath's Titanstrike Cannons) | `survey_pulls.py` leaves their damage out of its damage table; the digest still counts it |
| Test pulls | Some pulls run with the boss's abilities off: The Oracle's last two Mythic pulls on `1Pagt467ZL9Hjh8w` cast only melee | Check each pull's enemy casts; leave such pulls out of the counts and say so in follow-ups |
| Player abilities | New class sets show up beside boss mechanics (Shadow Conduit Totem is a Restoration Shaman set bonus) | Check an unfamiliar ability's source before treating it as a mechanic |

## What a draft is

- Every entry is `verified: false` and lists only the difficulties the logs show. Comments give the evidence:
  counts over the pulls, timings.
- Failure rules are checked by annotating and digesting every pull: a rule that fires on nearly everyone or never
  is wrong or untestable, and the follow-ups say which.
- Each raid has a follow-ups file in `docs/encounter/follow-ups/` with a raid-wide section (PTR IDs, stored pulls,
  boss flag, data sources, journal text) and one section per boss: a status line with per-rule failure counts, then
  one bullet per open question. A raid's file that passes the doc size limit is split into a folder: a README
  with the raid-wide section and one file per boss (`docs/encounter/follow-ups/worldcore/`).
- `file_version` stays 1 until the raid is released: nothing reads it, and cached findings go stale on the file's
  content hash (`encfile_hash`) anyway.
- Add the boss to `config/encounters/seasons.yaml` in its raid, at its Dungeon Journal place (the `order` column of
  `index.tsv`); a new raid's first boss also adds its season. A unit test fails while a committed file is missing
  there.
- An ability ID new to the repo needs its icon: rerun `uv run python scripts/data/build_art_manifest.py` (it reads
  wago.tools) in the commit that adds the ID, or the art manifest test fails.
- A new raid gets a `raid` commit sub-tag (`.claude/rules/git-commits.md`) whose path is the PTR folder.

## When the raid goes live

1. Move each file to the live zone's folder and its `DungeonEncounterID` (from `index.tsv`), and update the raid
   sub-tag's path. In `config/encounters/seasons.yaml`, change the season's `zone_id` and its bosses' IDs to match.
2. Ingest a live kill per boss and recheck every phase trigger once WCL flags the boss, then each rule's counts.
3. Mark entries `verified: true` only as the user reviews them.

## Open questions

- Whether WCL keeps the 5xxxx encounter IDs on PTR reports after the raid goes live.
- Whether WCL flags the bosses on reports uploaded before it began flagging them.
