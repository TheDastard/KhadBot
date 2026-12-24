# Encounter data pipeline

How a WarcraftLogs report becomes the digest, records and findings encounter mode works from: what each stage does,
what it stores, what it reads from `config/`, and what invalidates it. Runtime data lives under `KHADBOT_DATA_DIR`
(default `.khadbot_data/`). The models are in `src/khadbot/encounter/models.py`; the reasons behind them are in
`docs/decisions/encounter.md`.

```
WCL ──fetch──> raw/ ──normalize──> events/ ──annotate──> annotated/ ──analysis──> PullRecords ──caps──> PullDigest ──render──> text
                 ▲                                ▲                                ▲  │                               │
   encounter-file ability IDs,      encounter file (one         cooldown files, friendly-damage          records/ (persisted)    analyst ──verify──> findings
   cooldown-file IDs                difficulty's view)          registry, encounter file
   (fetch filters)
```

Fetch, normalize, annotate and analysis write to disk. `EncounterData` serves `PullRecords` from its in-process cache,
then from the records store, and builds and stores them only when neither has them (stage 5). The digest is built
with the records. Findings are the only persisted model output.

The raw page cache, the event store, the annotation cache and the records store read and write whole objects through
a `BlobStore` (`src/khadbot/storage/`), under keys equal to the paths below relative to `KHADBOT_DATA_DIR` (`raw/…`,
`events/…`, `annotated/…`, `records/…`). `storage.default_blob_store()` picks the store: the data directory
(`local_blob_store()`), or with `KHADBOT_STORAGE=s3` a bucket (`KHADBOT_S3_*`). Both store `raw/` zstd-compressed
as `<key>.zst` (`CompressedBlobStore`); the stages use the plain keys and other prefixes are stored as they are. The
local store still reads and lists (at stored size, so input fingerprints match) an older directory's plain raw
files; `scripts/data/compress_raw_pages.py` compresses them. Recorded fixtures stay uncompressed. Every put is
atomic (a reader sees the old object or the new one), and local listings skip the `*.tmp` files an interrupted write
leaves. The findings SQLite database is not a blob and stays a file under the data directory.

## 1. Fetch: raw page cache

`encounter/ingest/fetch.py` pages through WCL's `events` query once per fetch spec (a data type, a hostility and an
optional filter) and writes every page to disk as it arrives. An interrupted ingest resumes from the last page; a
finished one never calls WCL again. `pipeline.fetch_report` fetches up to `wcl_pull_concurrency` (3) pulls of a report
at once; every request still waits for the process-wide `wcl_max_concurrency` (2) permits, which is what bounds the
requests in flight. A failed pull is reported and the others go on.

```
raw/<report>/report.json                                   # reportData.report: fights, masterData actors and abilities, phases
raw/<report>/<fight>/<spec>/<filter_hash>/page_000.json    # WCL JSON as returned, or one page split from a batch
raw/<report>/<fight>/<spec>/<filter_hash>/_complete        # written after the last page: empty, or "truncated"
raw/<report>/<fight>/manifest.json                         # the fetch manifest, written once every spec is complete
raw/<report>/batch/<spec>/<filter_hash>/<fights_hash>/page_000.json   # one stream for several fights (transient)
raw/<report>/batch/<spec>/<filter_hash>/<fights_hash>/_complete       # written after the last page
raw/<report>/batch/<spec>/<filter_hash>/<fights_hash>/stalled         # timestamp where a stream stopped advancing
```

The fetch manifest (`FetchManifest`) lists every spec the pull was fetched with (data type, hostility, part and
filter expression) and whether its pagination was truncated. The process job normalizes exactly those pages, so a
registry or encounter-file edit between the ingest and the process job cannot point it at pages that were never
fetched, and the truncation flags reach the event store's `truncated` list. A manifest that is unchanged is not
rewritten. A `_complete` marker holding `truncated` keeps the flag for a later run that finds the spec complete, so a
resumed fetch no longer loses it. `ingest_report` (fetch and normalize in one call) writes no manifest, so an offline
run leaves the raw page cache it reads as it was.

Batch entries are transient: they exist only until their stream has been split by each row's `fight` into the
per-fight entries, which stay the only thing normalize reads. `fetch_batches` fetches the small specs
(`BATCHED_SPEC_KEYS`) once per spec, filter and chunk of up to `wcl_batch_max_fights` pulls; pulls already partly
fetched, single pulls, offline and metadata-refresh runs go per pull, and a failed batch falls back to per-pull requests.
`fetch_report(batch=False)` and `ingest_report(batch=False)` fetch every spec per pull. Ingest jobs batch with or without WCL replay; replay serves a
batch from a recorded stream of exactly those fights (`docs/wcl/replay.md`).

Specs per pull (`DEFAULT_SPECS` plus `specs_for`):

| Spec | Filter |
|---|---|
| Deaths, DamageTaken, Casts (friendly), Debuffs, Interrupts, Dispels, Healing, CombatantInfo (players' builds) | none |
| DamageTaken, enemies | none: the raid's hits on NPCs, with the NPC's position and health; about 10 pages on a long pull (`docs/wcl/report-data.md`) |
| Casts, enemies | the encounter file's ability IDs, every difficulty |
| Buffs | the defensive cooldown file's cast and aura IDs |
| Buffs `:offensive` | the offensive cooldown file's cast and aura IDs; left out when the file is empty |
| Buffs, enemies | none: every buff on an NPC (enrages, shields, add empowerments), about one page per pull |
| Threat (friendly side) | none: NPC melee swings at players, taunts, NPC deaths |

The authored files decide part of what is downloaded: a friendly buff no cooldown file names is never fetched.
`filter_hash` (the first 12 hex of SHA-256 of the filter) is part of the path, so a changed filter refetches only its
own spec. The utility cooldown file and the friendly-damage registry add no request. The enemy Buffs and DamageTaken
specs and CombatantInfo (`OFFLINE_OPTIONAL_SPEC_KEYS`) postdate older caches: offline ingest, a metadata refresh and a
fetch WCL replay refuses (`docs/wcl/replay.md`) leave them out of a pull lacking them; `enemy_buffs=False` (the
fixtures' pinned filters) omits enemy Buffs. Review fetches no enemy Threat or Debuffs ([replay-auras.md](replay-auras.md)).
Requests are retried with backoff on WCL rate limits; `EncounterConfig` sets the page size, concurrency and retry count.

`ingest_report` and `fetch_pull` take an optional `token_provider`, an async callable returning a signed-in user's WCL
access token. With it every request (report metadata, event pages and the points reads) goes to `/api/v2/user` with
that token, and `points_spent` counts the user's budget; without it they use the app token. The provider is called
for every request so it can refresh. On an HTTP 401 it is called once more and the request retried once; a second
401 raises `UserTokenRejectedError`. When ingest fetches `report.json` it adds one key, `khadbotFetchedWith`, set to
`"user"` or `"app"`: which kind of token fetched it, never which user. `"user"` means the report may be private. A
`report.json` without the key (every directory written before it) reads as unrecorded. A second key,
`khadbotFetchedAt` (ISO 8601, UTC), says when it was fetched; the report lookup (`api/raids/lookup.py`) serves a live
log's cached metadata only while that is recent, and metadata without it is of unknown age. A later ingest never
rewrites a cached `report.json`; the lookup and a live watch do when the cached copy is stale, so both keys describe
the fetch that wrote the file.

## 2. Normalize

`encounter/ingest/normalize.py` turns the raw JSON into typed tables. It flattens and cleans; it does not interpret.
It runs in the process job (`process.process_pull_events`, off the event loop), from the pages the pull's fetch
manifest names and the pull and actors in the cached `report.json`, and `normalize_pull_into_store` is the one
function that reads, normalizes, compares and writes. Without a manifest, a `report.json` or a complete spec (raw
pages expired, or a pull fetched before manifests existed) the stored events are final and the job goes on to the
records; with neither raw pages nor stored events it fails with `PullNotFetchedError` (`pull_not_ingested`).

- **Report metadata:** `Pull` (fight ID, encounter, difficulty, kill, start, end and duration, WCL phase transitions,
  fight progress and boss health, friendly player IDs) and `Actor` (player, pet, boss or NPC; pet owner; game ID).
  `abilities.json` is WCL's `{ability_id: name}` lookup.
- **Events:** one polars frame per pull with `store.EVENT_SCHEMA` (20 columns): `seq`, fight-relative `t_ms`,
  `data_type`, `type`, source and target IDs and instances, `ability_id`, `extra_ability_id`, `amount`, `absorbed`,
  `overkill`, `overheal`, `unmitigated`, `hit_type`, `stack`, `hp_pct` and the two friendly flags.
- **Fixes:** death rows get the killing ability and killer copied into `ability_id`, `source_id` and
  `source_instance`; Threat rows that repeat Casts or Deaths (player casts, player deaths) are dropped; rows are
  stably sorted by time, then data-type order, and `seq` is assigned after the sort. Enemy specs keep their data
  type, so damage on players is `DamageTaken` with `target_friendly`, and on NPCs carries the NPC's `hp_pct`.
- **Positions:** in the same pass, every row carrying `x`/`y` gives a sample (`t_ms`, actor, instance, x, y, map) for
  the unit `resourceActor` names, deduplicated. Rows dropped from the events frame still count. Which way bosses and
  NPCs faced goes into a table of its own (`normalize_facing`, [Facing](../wcl/positions.md#facing)).
- **Builds:** CombatantInfo pages become one `PlayerBuild` per player, never rows of the events frame (ENC-41).

## 3. Event store

`encounter/store.py`, behind the `EventStore` protocol (polars and parquet today):

```
events/<report>/pulls.json                 # [{pull, <the hashes below>, facing_version, input_fingerprint, truncated: [spec]}]
events/<report>/actors.parquet
events/<report>/abilities.json
events/<report>/<fight>.parquet            # the normalized event frame
events/<report>/positions/<fight>.parquet  # position samples; facing/<fight>.parquet: the facings
events/<report>/builds/<fight>.json        # [PlayerBuild]; absent (builds() is None) when fetched without CombatantInfo
```

`events_hash`, `positions_hash`, `builds_hash` and `facing_hash` are content hashes. A normalize whose first three and
pull metadata match rewrites nothing but a missing or outdated facing table. `facing_hash` is in no records or review
key. Only the process job, `ingest_report`, `scripts/data/add_facing.py` and [`add_replay_auras`](replay-auras.md) write
the event store; actors and abilities are rewritten only when they differ. `pulls.json` is rewritten under a per-report
lock (`ReportLock`), in hosted mode a Postgres advisory lock (`db/locks.py`): its process jobs run in parallel.

`input_fingerprint` hashes what a pull's stored data is made from: `NORMALIZE_VERSION`, the pull metadata, the actors,
and for each fetch spec its key, filter hash and the name and size of every cached page. It is computed from the raw
cache listing alone, so a pull whose fingerprint and pull metadata equal the stored ones is skipped before any page is
read (`None`, never matching, while a spec is incomplete). The check runs at the top of `normalize_pull_into_store`,
over the specs of the pull's fetch manifest, so a repeated, retried or backfill `ProcessPull` (or `ingest_report`)
reports `unchanged` without reading a page. A pull stored before fingerprints existed is normalized once more; when its
hashes still match it only gets the fingerprint written to its `pulls.json` record. Raw pages are never changed in place
(a changed filter gets a new directory), so names and sizes identify them. Bumping `NORMALIZE_VERSION`, whenever the same
pages would normalize differently, changes every fingerprint, so each pull is re-normalized by its next process job.

## 4. Annotate: annotation cache

`encounter/annotate/` tags each event with what the encounter file says it means. It reads only the encounter file
(the view for the pull's difficulty), the position table and the aggro reconstructed from Threat rows; the cooldown
files and the friendly-damage registry are not used here.

- **Phases:** ordered triggers (`docs/encounter/analysis-rules.md`) become spans; detection stops at the first
  trigger that never fires. Phases marked `repeat: true` form one run, walked again after its last phase fires (one
  span per repeat under one ID) until the phase listed after it fires first or in the same millisecond.
- **Mechanics, damage and burn windows:** `ability_id` maps to `mechanic_id`, `window_id` and `burn_id`; consecutive
  hits (burn markers, or a window's aura spans: `annotate/burns.py`) within `cluster_window_ms` form a cluster or
  occurrence (per source NPC: `cluster_per_source`).
- **Failures and blame:** each mechanic's failure rule marks failure rows and the player charged (`blamed_id`,
  null when no one is, as for `per_cluster` with `by: nobody`). Other `per_cluster` blame also records where that
  player was (in or beyond reach, dead, distance, no position), and a rule's `range` places its hits (`range_state`).
- **Wipe cutoff:** when cumulative player deaths reach `ceil(cutoff_fraction × raid size)`; kills have none.

The cached frame is the event frame plus the annotation columns `annotate/frame.py` lists, with a JSON sidecar for
the phase spans, cutoff, unmatched phase, input hashes, `ANNOTATION_VERSION` and a hash of the pull metadata
annotation reads (start, end, duration, kill, phase transitions, friendly player IDs):

```
annotated/<report>/<fight>__<encfile_hash>.parquet
annotated/<report>/<fight>__<encfile_hash>.json
```

## 5. Analysis: `PullRecords`

`digest.build_pull_records` loads the defensive, offensive and utility cooldown files and the friendly-damage
registry, then runs `encounter/analysis/` over the annotated frame. The records are uncapped, and every evidence ref
(`ev:<report>:<fight>:<kind>:...`) resolves against them.

The records are stored by `encounter/records_store.py`, so a process that did not build a pull's records reads them:

```
records/<report>/<fight>__<hash>.json
```

`<hash>` is the first 16 hex of SHA-256 over the digest's `produced_from` (`digest.records_inputs`): a hash of each
stored table, the pull and each config file analysis reads, `ANNOTATION_VERSION`, `RECORDS_VERSION` and the cutoff
fraction. A blob is never updated; changed inputs give a new key and the old blob stays (nothing deletes them yet).
The JSON holds the deaths, mechanics, cooldown uses, window coverage and the capped digest (`StoredRecords`). The
annotated frame, the pull, the actors and abilities and the encounter file are not in it: a load takes the phases and
cutoff from the annotation cache's sidecar and reads the frame on first use (ENC-37), annotating again if it is
missing, and the rest from the event store and `config/`.

`EncounterData.records` reads the pull's `pulls.json` record once (`EventStore.stored_pull`), then its in-process
cache (32 pulls), the records store, and then builds the records and writes them to the store. A blob that fails to
parse or whose `produced_from` differs from the inputs is a miss, logged, and is overwritten by the rebuild. A failed
write is logged and the read still succeeds. Without a records store (tests, `build_digest`) nothing reads `records/`.

| Record | From | Holds |
|---|---|---|
| `DeathRecord` per player death (`death:<n>`) | `deaths` | killing blow and its killer (the death row's `killerID`, none when WCL gives -1), overkill, time to die, damage taken, healing and self-damage in the last 10 s, top 5 hits, mechanics involved, defensives active, personal defensives ready and unused (`personals_ready`, and `short_personals_ready` for those with a base cooldown under 60 s) |
| `MechanicStat` per mechanic (`mech:<id>`) | `mechanics` | hits, clusters, failures, failures by player, damage, deaths whose window it was in, blame states; the ref also resolves to the encounter file's description and per-cluster rows |
| `CooldownUse` per cast (`cd:<spell>:<n>`) | `cooldowns` | category (defensive, offensive, utility), caster (a pet's cast is its owner's), time, phase. A raid-wide offensive (Bloodlust and its kin) whose buff reached no one, cast while the raid was Sated, is no use and has no record; a pull with no offensive aura row (fetched without offensive Buffs) keeps every cast |
| `WindowCoverage` per window occurrence (`win:<id>:<n>`) | `cooldowns` | defensive raid cooldowns active at the first hit, the encounter file's expected count, covered or not, late ones; defensive file only |
| `FriendlyDamage` | `friendly_damage` | damage from the raid's own abilities by class, self-inflicted damage per player, unclassified abilities |
| `AggroSummary` per boss NPC | `aggro` | melee swings by target (top 3), taunts landed |
| Unregistered damage | `digest` | damage from abilities the encounter file doesn't name, with each one's share |

A `pull` ref resolves to the pull summary: outcome, progress, death counts, coverage, anomalies, aggro, friendly and
unregistered damage; an `event:<seq>` ref to one annotated event; a `burn:<id>:<n>` ref to a burn-window occurrence's
span and stakes (`analysis/burn_windows.py`) with the offensives used, held and spent before it
(`analysis/availability.py`). Each kind's dict has a model in `evidence.RECORD_MODELS`, which `GET /v1/evidence/{ref}` publishes as a union on `kind`.

## 6. Digest

`PullDigest` is built from `PullRecords` by capping and ordering. It is not stored. The caps are constants in
`digest.py`.

| Section | Contents |
|---|---|
| Header | outcome, duration, phase reached, fight progress, boss health, cutoff, coverage |
| DEATHS | capped, before-cutoff first |
| MECHANICS | mechanics with hits or failures, capped, by failures then damage |
| DEFENSIVE COOLDOWNS | capped, time order |
| DAMAGE WINDOWS | every occurrence |
| OFFENSIVE COOLDOWNS, UTILITY COOLDOWNS | capped separately; raid-wide casts rank first, then one cast per spell at a time; shown in time order |
| COOLDOWN AVAILABILITY | capped per kind and per list; for each damage window, death and burn window, the cooldowns ready and unused, held or spent before it; `?` marks a question, never a failure |
| AGGRO, SELF DAMAGE | one line per boss NPC; friendly damage by class and per player |
| UNREGISTERED DAMAGE, UNCLASSIFIED FRIENDLY DAMAGE | capped, by damage |
| ANOMALIES | codes, below |

`render_digest` writes one line per record, each starting with its evidence ref, with times as `12.4s` and numbers
with thousands separators so verify can match them. The rendered digest has a token target, estimated as
`len(text) // 4`; `tests/unit/encounter/test_real_fixtures.py` enforces its ceiling over the recorded pulls.

**Coverage** is `none` without an encounter file for the pull's encounter and difficulty, `full` when unregistered
abilities account for under 10% of friendly damage taken, and `partial` otherwise.

### Anomaly codes

| Code | Meaning |
|---|---|
| `truncated:<spec>` | Pagination for that spec stopped without advancing; its data may be incomplete. |
| `missing_data_type:<type>` | DamageTaken, Casts or Healing has no rows, which means the fetch is missing, not that nothing happened. |
| `no_hp_data` | No event carries health, so time to die and health-based phase triggers are unavailable. |
| `phase_trigger_unmatched:<phase>` | WCL's phase transitions say the pull reached a phase the encounter file's triggers did not detect. |
| `cooldown_unverified:<spell>` | A defensive or offensive cooldown was cast whose entry is unverified or missing. Utility casts are not checked. |
| `unregistered_damage:<pct>` | With an encounter file, unregistered abilities took at least 10% of friendly damage taken. |
| `unplaced_hits:<mechanic>` | The mechanic's rule has a `range`, and some of its hits couldn't be placed, so they were not judged. |
| `friendly_damage_unverified:<id>` | An unverified friendly-damage registry ability hit a player. |
| `unclassified_friendly_damage:<pct>` | Damage from friendly players or pets that the registry does not class reached 10% of friendly damage taken. |

## 7. Analyst and findings

The analyst (`encounter/analyst/graph.py`) answers a question about one or more pulls. It starts from the rendered
digest (one pull) or the pull list (several), calls the read-only query tools within a step budget set by depth, and
ends with `submit_report`. Verify (`analyst/verify.py`) rejects a finding whose refs don't resolve to a pull in the
request, whose numbers don't appear in the resolved records, or that says a named cooldown was ready, held or spent
without citing a record that lists it; the model gets one retry with the reasons.

`/review` (`analyst/review_graph.py`) runs the analyst once per pull with a fixed review question, in parallel, then
synthesizes an answer to the user's question from every pull's findings. Synthesis runs on every review; per-pull
findings are cached in SQLite at `khadbot.sqlite` under `KHADBOT_DATA_DIR`. Partial reports and reports without a
structured submission are used but not cached. Flagging: `docs/encounter/analyst.md`.

The findings `cache_key` (`findings.py`) hashes the pull key, every input of the records hash (stage 5),
`prompt_version`, `GRAPH_VERSION`, the model ID and the depth. `prompt_version` covers the prompt templates, each
tool's name, docstring and argument schema, and `VERIFY_RULES_VERSION`, so a tool docstring edit is a prompt change.

### What the analyst can reach

The query tools (`analyst/query_tools.py`) read `PullRecords` and the annotated frame through `EncounterData`. None
reads the raw cache, the event store files, the position table or WCL. Results are capped by rows and characters;
`get_digest` is exempt because the digest's own caps bound it.

| Tool | Reads | Reach |
|---|---|---|
| `list_pulls`, `compare_pulls` | pull summaries, mechanic stats | one row per pull for a fixed set of metrics |
| `get_digest` | the rendered digest | one pull |
| `query_deaths` | every `DeathRecord` | filters by player and phase; after-cutoff deaths on request |
| `query_mechanic` | one `MechanicStat` plus its cluster rows | any mechanic in the encounter file |
| `cooldown_timeline` | every `CooldownUse` except short defensives, `WindowCoverage` and `BurnWindowUse` | filters by phase |
| `query_events` | the annotated frame | a window of at most 30 s, filtered by player, ability and event type |

## 8. Other consumers

Other readers of analysis, such as a dashboard or desktop app, read `PullRecords` through `EncounterData`, the same
records the analyst cites, rather than the digest or the cache files. Records persist (stage 5), so a reader process
does not rebuild what another one built. Views that aggregate across pulls (the report detail, the night summary,
progression) read per-pull tables in Postgres projected from the records (stage 9).

## 9. Read models (hosted mode)

`db/read_models.py` projects one pull's records and [night data](analysis-rules.md#mechanic-occurrences) into small
Postgres tables (`db/migrations/0002_read_models.sql`, `0014_night.sql`) holding what the views filter, sort or
aggregate on. The rest stays in the records blob each `pulls` row names (`records_key`), and events in parquet.

| Table | One row per | Holds |
|---|---|---|
| `reports` | report | title, start time, the token kind that fetched it (`khadbotFetchedWith`), fetch time when the caller knows it; guild and visibility columns are empty until the report query fetches them |
| `pulls` | pull | the `Pull` fields the report detail and night summary show, the digest's phase reached (and its encounter-file name), coverage, cutoff, death counts, anomalies, `events_hash` and `encfile_hash` from `produced_from`, the records hash and key, `RECORDS_VERSION` and `READ_MODEL_VERSION`, the night key and the short cause |
| `pull_deaths` | player death (`death:<n>`) | time, phase, killing ability, overkill, time to die, after cutoff |
| `pull_mechanics` | mechanic in the encounter file | its encounter-file name, clusters, hits, failures, damage taken, deaths in window |
| `pull_cooldowns` | cooldown cast (`cd:` ref) | spell, category, caster, time, phase |
| `pull_windows` | damage-window occurrence | its encounter-file name, time, covered, defensive cooldowns active, how many came late |
| `pull_players` | player in the pull | name, class, role |
| `pull_occurrences` | occurrence of a mechanic with a failure rule | time, outcome, failures, damage; per player, parallel arrays of hits, damage, failures and chance |

`project(pull, records, night)` is pure. `project_pull` is the writer: in one transaction it upserts the `reports`
row, locks it (so one report's pulls are written one at a time), and, unless the pull's row already has the same
records hash, night key and `READ_MODEL_VERSION`, deletes the pull's rows in all seven tables and inserts them again.
A change to the projection itself bumps `READ_MODEL_VERSION` (`read_models.py`). In hosted mode the `ProcessPull` job
projects each pull after it stores the records (`db.PostgresReadModelProjector`), and without night data when that
can't be worked out (logged); the CLI in local mode never projects.

`api/night.py` builds the report detail and the night summary, and `api/night_mechanics.py` one boss's mechanics,
from rows that `SqlSource` reads through `db/queries.py`; aggregation happens in Python. A pull whose night key is
not the current one is listed as `stale` (`pending` without one) and none of its night data is served. A findings set is stale when its events or encounter-file hash differs from
the pull row's, which are the hashes the records were built from. A pull not yet projected is missing from its
report. The API's unit tests give `create_app(read_source=...)` a `SqlSource` over in-memory projections
(`tests/helpers/db/read_models.py`), so they need no Postgres.

`queries.progression(conn, encounter_id, difficulty)` returns, per night (one report) in start order, the pulls,
kills and best boss health (0 with a kill), and each failed mechanic's failures and pulls failed. It reads
`pulls` through `pulls_encounter (encounter_id, difficulty, report_code)` and the child tables through their
primary keys, which start with `(report_code, fight_id)`. `pytest tests/integration/hosted -m hosted -s -k
query_plans` prints each read's plan. On the fixture reports (a few rows a table) the planner scans the tables
sequentially; with sequential scans disabled, progression's plan is an index scan on `pulls_encounter` matching
`encounter_id` and `difficulty`, so the index is in place for when tables are large enough to prefer it.

## What invalidates what

Every cache is keyed by content hashes (`records/` by the `produced_from` ones), so a change takes effect at the first stage whose inputs it touches and flows
down from there. Changes to fetch filters take effect only when `ingest` runs again: the ingest job writes a new
manifest for the new filter's pages, and the process job normalizes from it. A process job alone (a backfill)
never changes which pages are normalized.

| Change | Re-ingest | Fetch | Annotation | Records and digest | Findings |
|---|---|---|---|---|---|
| Encounter file: ability IDs | yes | that encounter's enemy-Casts spec | rebuilt | rebuilt | miss |
| Encounter file: anything else | no | none | rebuilt for the edited difficulty only | rebuilt | miss |
| Defensive or offensive file: cast or aura IDs | yes | that file's Buffs spec | rebuilt (new `events_hash`) | rebuilt | miss |
| Defensive or offensive file: anything else | no | none | kept | rebuilt | miss |
| Utility file or friendly-damage registry | no | none | kept | rebuilt | miss |
| A field added to the report query | `--refresh-meta` | `report.json` only | kept | rebuilt | miss (`pull_hash`) |
| `--refresh-meta` changing pull start, end, duration, kill, phase transitions or friendly players | `--refresh-meta` | `report.json` only | rebuilt | rebuilt | miss (`pull_hash`) |
| `ANNOTATION_VERSION` or `EncounterConfig.cutoff_fraction` | no | none | rebuilt | rebuilt | miss |
| Analysis or digest code (bump `RECORDS_VERSION`) | no | none | kept | rebuilt | miss once bumped |
| Prompt template, tool docstring or schema, verify rules | no | none | kept | kept | miss (`prompt_version`) |
| Analyst graph logic | no | none | kept | kept | miss once `GRAPH_VERSION` is bumped |
| Analyst model or depth | no | none | kept | kept | miss |

`ANNOTATION_VERSION`, `RECORDS_VERSION` (`digest.py`, hand-bumped when analysis or record-building code changes
its output), the cutoff fraction and `pull_hash` (a hash of the whole stored `Pull`) are in
`PullDigest.produced_from`, so they key the in-process records, the stored records and the findings; a "rebuilt"
records cell above means the stored blob misses too and a new one is written beside the old. The annotation sidecar keeps a
narrower hash of only the pull fields annotation reads. The one gap left is a code change whose author forgot to
bump a version constant.

The read-model rows follow the records and the night key: the next projection of a pull replaces its rows when
either changed, or `READ_MODEL_VERSION` did. A wipe-rule change bumps `NIGHT_VERSION` and moves only the key.
Findings are not projected; the SQL path reads the `findings` table directly.

## Retention and backfill (hosted mode)

Hosted mode keeps `events/` always and expires the stages above it: `raw/` after 14 days and `annotated/` after 90, by
bucket lifecycle rules (`scripts/data/apply_bucket_lifecycle.py`, `docs/hosting/operations.md`). `records/` has no rule: a blob is
never updated, so each change leaves the previous blob behind, and the worker's cleanup job removes `records/` objects
that no `pulls.records_key` references once they are 30 days old. A deleted blob is rebuilt from `events/` on the next
read.

What an expired stage costs:

| Expired | Rebuilt by | WCL points |
|---|---|---|
| `annotated/` | the next records lookup re-annotates from `events/` | none |
| `records/` (unreferenced) | the next lookup or process job builds and stores it | none |
| `raw/` | nothing offline: `ingest --offline` and `--refresh-meta` of that report need the pages. A process job keeps the stored `events/` as final and builds the annotation and records from them | a fresh ingest fetches the pages again |

`python main.py backfill --encounter <id> [--difficulty N] [--since DATE]` queues a low-priority `ProcessPull` for each
projected pull of the encounter (one per pull; a pull with a process job already queued or running is skipped). A process
job never calls WCL: while the manifest's raw pages exist it finds the input fingerprint unchanged (no page read)
and otherwise keeps the stored `events/`, so it works after `raw/` expired. It is the way to
apply an encounter-file, registry or `RECORDS_VERSION` change to stored pulls (the "Records and digest: rebuilt" cells of
the table above): the pull's records get a new key and its read-model rows are replaced. It cannot apply a change that
needs a re-ingest (the "Re-ingest: yes" rows), because that refetches from WCL.

## Cost and size

WCL bills by points, with a budget of 3,600 points per hour for the app. A pull costs about 14 points fetched alone
and is budgeted at 7.2 in a batched ingest (`KHADBOT_BUDGET_POINTS_PER_PULL`). Raw pages dominate disk use: a night is
hundreds of MB of JSON and tens of MB of parquet. Measured costs and their method are in `docs/wcl/costs.md`.

Stored records on a real 21-pull night: 1.66 MB of `records/` (about 79 KB a pull) against 23.2 MB of `annotated/`
and 29.4 MB of `events/`. Getting one pull's records takes about 0.5 s to build from the annotated frame and about
0.19 s to load from the records store (Windows, local disk, annotation cache warm). With the annotation cache cold, a
load still re-annotates the frame, so it saves only the analysis step.

`mise run clean` never touches `KHADBOT_DATA_DIR`. Deleting `raw/` means the next ingest refetches from WCL; deleting
`events/`, `annotated/` or `records/` only costs local recomputation (an offline re-ingest rebuilds `events/` from `raw/`).
