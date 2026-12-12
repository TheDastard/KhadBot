# WarcraftLogs API: probes

## Budget and merged-filter probes

Two scripts measure point accounting and fetch shapes. Both spend WCL points, so each prints an estimate and waits
for a typed `yes` before every live step. Neither prints or writes a token. Run them from a checkout whose `.env`
holds `WARCRAFTLOGS_CLIENT_ID` and `WARCRAFTLOGS_CLIENT_SECRET` (a worktree finds the main checkout's `.env`).

**Whose budget a user-token request spends** (`scripts/wcl/probe_wcl_budget.py`). It signs you in to Warcraft Logs
with PKCE: your browser opens, and a listener on `http://localhost:8976/callback` catches the redirect (`--port`
changes the port). Register that exact URL as a redirect URL on the WCL client first. The client is used without
its secret unless you pass `--with-secret`, and WCL refuses the token exchange without it (HTTP 400,
`invalid_request`) when the client is not registered as public, so pass it for a normal confidential client. Then it
reads `rateLimitData` with the app token and with your token (twice each, to see what a read costs), fetches the
current specs of the shortest recorded pull (`H7z1fqDXjRTFnbtg:10`, 37 s) with your token, reads both again and
prints which counter moved.

    uv run python scripts/wcl/probe_wcl_budget.py

**Whether merging fetch filters pays** (`scripts/wcl/compare_merged_filters.py`). On `trMgApZCVYkv3jdq:26` (526 s; its
metadata comes from the recorded `report.json`, so it costs nothing) it fetches the current specs through
`fetch_pull`, then two merged variants: `hostility` (one request per hostility, no `dataType`, so it first sends a
one-second probe to see whether the API accepts that) and `datatype` (one request per data type and hostility, the two
Buffs filters merged). Per run it reports points, requests, pages, bytes, events and wall time, and whether the rows
normalize to the same frame as the baseline (assigned back to specs by row identity, then through the real
`normalize_pull`). `--max-pages` caps any stream. `--variants` picks a subset. `--friendly-filter` and
`--enemy-filter` replace the `hostility` variant's filters; only the `ability.id IN (...)` form is known to work
(`report-data.md`, "Events"), so the default Friendlies request is unfiltered.

    uv run python scripts/wcl/compare_merged_filters.py

Two more variants measure their own baseline, the requests they would replace, so they can run without the
single-pull baseline:

- `crossfight` fetches the small specs (Deaths, both Buffs, Debuffs, Dispels, Interrupts, Threat, enemy Casts;
  `--batch-specs` changes the list) once per pull through `fetch_pull`, one pull at a time as ingest does, then
  once per spec with every pull's fight ID. Enemy Casts get one request per encounter filter. The batched rows are
  split back by their `fight` field and compared per pull. `--batch-fights` picks the pulls: `encounter` (every
  pull of `--fight`'s encounter, the default; 25 pulls and 200 baseline requests on `trMgApZCVYkv3jdq`), `all`,
  or a list such as `4,5,6,7,8,9`.
- `healonly` fetches Healing unfiltered, then with `--heal-filter`, and checks that the filtered rows are exactly
  the baseline's `heal` rows. It also reports how many rows and position samples the filter drops. The filter
  has no default; `type = "heal"` is the one confirmed so far. A one-second probe runs first, so a rejected
  filter costs about one request.

`--variant-first` runs these two before their baselines, to see whether WCL-side caching favours whichever goes
second.

    uv run python scripts/wcl/compare_merged_filters.py --variants crossfight --batch-fights 4,5,6,7,8,9
    uv run python scripts/wcl/compare_merged_filters.py --variants healonly --heal-filter 'type = "heal"'

### Budget probe results

`scripts/wcl/probe_wcl_budget.py --with-secret` on `H7z1fqDXjRTFnbtg:10` (37 s), fetched with a user token of the
account that owns the client, on the current limits:

| Counter read with | Limit per hour | Spent before | Spent after | Moved | Cost of one read |
|---|---|---|---|---|---|
| app token | 3600 | 5 | 18 | 13 | 1 |
| user token | 3600 | 6 | 19 | 13 | 1 |

- **On the current limits a user token and the app token spend one pool.** Both counters moved by the same amount,
  and a second run gave the same result. The reads interleave (app 5, user 6, fetch, app 18, user 19) and each read
  costs 1 point, so the fetch itself cost about 11 points.
- Because the signed-in user owns the client, the probe alone can't tell "a user token spends the app's pool" from
  "the client owner's token shares the client's pool". WCL's point-type documentation settles it
  (`access-and-points.md`, "Rate limits and point types"): the current scheme tracks no user-eligible spending, and
  the new one spends a signed-in user's own small pool first on user-eligible fields. How the new scheme reports that
  pool is still open (`access-and-points.md`, "Open questions").

### Merged-filter results

`scripts/wcl/compare_merged_filters.py` on `trMgApZCVYkv3jdq:26` (526 s), app token, one run of each variant. A
back-to-back `rateLimitData` read moved the counter by 1.

| Run | Requests | Pages | Bytes | Events | Wall s | Points | Points saved | Time saved | Frames identical |
|---|---|---|---|---|---|---|---|---|---|
| baseline | 11 | 21 | 52156515 | 123799 | 9.8 | 24.31 | | | |
| hostility | rejected: Friendlies/all: WarcraftLogs GraphQL error: Internal server error | | | | | | | | |
| datatype | 10 | 20 | 52156480 | 123799 | 4.1 | 21 | 14% | 58% | True (ignoring tie order: True) |

- **No `dataType` is refused.** The one-second probe of a Friendlies request with no `dataType` got an internal
  server error from the API, so one request per hostility is not possible.
- **Merging same-type requests keeps the rows.** The `datatype` variant (the two Buffs requests as one, with
  their ability IDs unioned) normalized to the baseline's frame exactly: 0 unassigned, 0 missing and 0 ambiguous
  rows. It saved 13.6% of points (21 against 24.31), under the 15% bar: about one request's cost.
- **The 58% time saving is not trustworthy.** It ran straight after the baseline fetched the same pull, so
  WCL-side caching may explain part of it.

### Cross-fight and heal-only results

`scripts/wcl/compare_merged_filters.py` on `trMgApZCVYkv3jdq`, app token. Each variant measured its own baseline in
the same run, and every run normalized to frames identical to its baseline's.

**Cross-fight batching** (`--variants crossfight`): the eight small specs (Deaths, both Buffs requests, Debuffs,
Dispels, Interrupts, Threat, enemy Casts) fetched per pull through `fetch_pull`, against one request per spec
with all six pulls' fight IDs. Run twice on different pulls, once in each order.

| Run | Fights | Order | Requests | Pages | Events | Wall s | Points | Points saved | Time saved |
|---|---|---|---|---|---|---|---|---|---|
| baseline | 4–9 | first | 48 | 48 | 11244 | 7.0 | 49 | | |
| crossfight | 4–9 | second | 8 | 8 | 11244 | 0.5 | 9 | 82% | 93% |
| baseline | 10–15 | second | 48 | 48 | 11258 | 6.0 | 49 | | |
| crossfight | 10–15 | first | 8 | 8 | 11258 | 1.5 | 18.57 | 62% | 76% |

- **Batching keeps the rows.** In both runs every batched row named a requested fight, and assigned back to its
  pull's specs it gave 0 unassigned, 0 missing and 0 ambiguous rows. Each pull's frame matched exactly.
- **A one-page request costs about 1 point**: 48 one-page requests cost 49 points in both runs.
- **The batched fetch saves 62 to 82% of the small specs' points.** It cost 9 points when it ran second and 18.57
  when it ran first, while the per-pull baseline cost 49 in either order. WCL-side caching seems to favour
  whichever fetch runs second; the 62% from the variant-first run is the conservative figure.

**Whole night** (`--variants crossfight --batch-fights encounter --variant-first`): all 25 pulls of
`trMgApZCVYkv3jdq`'s encounter (fights 4 to 28), the batched fetch first.

| Run | Fights | Order | Requests | Pages | Bytes | Events | Wall s | Points | Points saved | Time saved |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline | 4–28 | second | 200 | 200 | 8120915 | 57816 | 26.7 | 201 | | |
| crossfight | 4–28 | first | 8 | 11 | 8114293 | 57816 | 3.0 | 28.91 | 86% | 89% |

- **The saving holds over a whole night**, even with the batched fetch first: 28.91 points against 201, about 8
  points per pull down to about 1.2. The eight streams took 11 pages between them.
- Frames were identical for every pull, with 0 unassigned, 0 missing, 0 ambiguous and 0 stray rows.
- **A batched request can outlast the client's 30 s timeout.** One did on a first attempt at this run; the client
  raises a network error that nothing retries, and the points it spent go unrecorded.

**Heal-only Healing** (`--variants healonly --heal-filter 'type = "heal"'`) on `trMgApZCVYkv3jdq:26` (526 s), one
run, the variant second:

| Run | Requests | Pages | Bytes | Events | Wall s | Points | Points saved | Time saved |
|---|---|---|---|---|---|---|---|---|
| healonly baseline | 1 | 9 | 38857494 | 89685 | 7.7 | 10 | | |
| healonly | 1 | 7 | 32713657 | 64555 | 6.5 | 8 | 20% | 15% |

- **`type = "heal"` is a valid filter expression** and returns exactly the baseline's `heal` rows: 0 extra and 0
  missing rows, identical frames. That confirms the `type = "<event type>"` form for this one value.
- It drops 28% of Healing rows (the `absorbed`, `removebuff` and other rows) and 16% of its bytes, and saves 2
  of 10 points on this pull. Only 73 of 58,902 Healing position samples are lost.

## Combatant info probe

**What WCL records about each player's build** (`scripts/wcl/probe_combatant_info.py`). For one recorded pull (fight
times from its `report.json`) it fetches `events(dataType: CombatantInfo)` and `playerDetails(includeCombatantInfo:
true)`, reads `rateLimitData` around each, and prints the shape of both responses. `--dump DIR` writes them raw;
they hold player names, so keep `DIR` out of the repo.

    uv run python scripts/wcl/probe_combatant_info.py --code H7z1fqDXjRTFnbtg --fight 10

### Combatant info results

On `H7z1fqDXjRTFnbtg:10` (Mythic Ula'tek, 37 s, 21 players). Both fields are in the live schema (`CombatantInfo` in
the `EventDataType` enum; `includeCombatantInfo` on `playerDetails`), checked by introspection before fetching.

| Source | Points | What it returns |
|---|---|---|
| `events(dataType: CombatantInfo)` | 1 | One `combatantinfo` event per player (21 of 21), at the pull's start |
| `playerDetails(includeCombatantInfo: true)` | 2 | Players grouped as `tanks`, `healers`, `dps`, each with a `combatantInfo` |

- **An event's fields:** `sourceID`, `specID`, `talentTree` (74 to 80 entries a player, each `{id, rank, nodeID}`),
  `gear` (18 items, each `id`, `itemLevel`, `bonusIDs`, `setID`, `permanentEnchant`), `auras` up at the pull's
  start (`ability`, `source`, `stacks`), `pvpTalents` and stats. `talents` is empty; `talentTree` replaces it.
- **`playerDetails` adds** item and enchant names, spec names and potion and healthstone use, and gives stats as
  `{min, max}`. It has the same talents and gear.
- **Talent IDs are SimC's node entry IDs.** All 1,622 `talentTree` entries matched a row of SimC's
  `trait_data.inc` (midnight branch, commit `920d7abf`, WoW build 12.1.7.71401) by its node entry, and every
  `nodeID` agreed with that row's node, so a talent resolves to its spell through the trait table.
- **Set pieces:** every player had 4 to 7 items with a `setID`, across 15 set IDs. Which set IDs are tier sets, and
  which spells their bonuses are, is not mapped.
- The combat log records casts and auras, never a cooldown's state, so a talent or set bonus that shortens a
  cooldown on a proc leaves the true cooldown unknown unless the proc shows as an aura.

## Open questions

- **WCL-side caching.** Each comparison above ran once or twice, and the second fetch of the same data was faster
  every time; how much of the saving caching explains is not measured.
