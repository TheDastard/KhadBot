# KhadBot follow-ups

Open work that is not a plan task yet. One item per gap, deleted in the commit that fixes it or decides against
it (`.claude/rules/docs.md`). Encounter-specific items live in `docs/encounter/follow-ups/`, one file (or folder) per
raid, under the encounter's heading, which the encounter file's header comment points to. Decisions and their reasons
are in `docs/decisions/`.

Current track: the hosted service ([work plan](https://claude.ai/artifact/KaomaNz2SSroTk45DSy9zv)), then the web
dashboard ([web portal plan](https://claude.ai/artifact/RWKPP7XyMXb6Gb2iFGhMqD)) and the agents on the web.

## Owed by a person

- **Cooldown values unverified.** All 73 entries in `defensive_cooldowns.yaml` are `verified: false`. Five have no
  `duration_s` (Exhilaration, Restoral, Revival, Lay on Hands, Holy Word: Sanctify): instant heals, where null is
  likely right; confirm those and the rest.
- **Golden questions and eval thresholds.** `tests/golden/questions.yaml` is empty; `expected_refs_any` can only
  come from digests of ingested real pulls (the fixture pulls and the full nights in `KHADBOT_DATA_DIR`).
- **Engineering-principles doc.** The external doc still predates this design.

## Cooldown registries

- **Scripted cooldowns the data can't classify.** The review file's `scripted` list (63 spells) needs a person:
  Vampiric Embrace, Stasis (370537), Time Spiral and others.
- **Defensives an entry can't express** (left out, `defensive_cooldowns.yaml` header).
  - Defensive only with a talent: Fade (Translucent Image, node 103835), Mirror Image (Refractive Images, 137842),
    Evasion (Elusiveness, 112632, or Bait and Switch, 126029). Add a required-talent field to the entry, resolve it to
    node entries in the builds file, and have `known_by` and the cast list check it.
  - On cooldown without a cast: Alter Time, which Temporal Realignment (1244090) triggers at low health (its heal is
    on 246 of 480 stored pulls); count heal 1244092 as a use. Holy Bulwark (432459) shares two charges with Sacred
    Weapon (432472); 324 of 327 casts name the caster as the target.
  - Greater Invisibility's aura 113862 still carries 60% damage reduction in SimC, but no spell applies it: check a
    log's Buffs for it (points).
  - Consumption (1263824) and Demolish (436358), found at `--min-cooldown 15`: undecided.
- **Defensive Buffs of stored pulls to fetch again** (points; ask first). The filter is now `34a542229c22`. Pulls
  ingested before it show no aura of the spells added with it until they are ingested again.
- **Offensive file scope.**
  - Damage abilities and enemy debuffs on long cooldowns (Frostwyrm's Fury, The Hunt, Fury of Elune, Execution
    Sentence, Divine Toll, Touch of the Magi, Reaper's Mark, Touch of Death): decide whether the file takes them.
  - Left-out candidates: Nature's Swiftness, Invoke Yu'lon, Avenging Crusader and Apotheosis are healing
    cooldowns (defensive file if anywhere); Incarnation: Guardian of Ursoc raises maximum health 30% and may be
    defensive; Heart of the Wild's duration is unknown.
  - Bladestorm is cast as 446035, which SimC doesn't list as a player spell.
  - Racials and potions are cast every pull but the file is per class; decide whether and with which `class`.
  - SimC has no player spell for Icy Veins, Storm, Earth, and Fire, Coordinated Assault, Summon Gargoyle and about
    fifteen more, and none was cast on the recorded nights. Confirm in game that they are gone or passive.
  - The heuristic can't tell a damage spell modifier from a healing one; reading spell class flags would.
- **12.1.7 candidates not in a registry.** The review files propose no removals. Undecided: defensive Raise Ally
  (61999), Bestow Weyrnstone (408233) and Rescue (370665), which change the Buffs filter (rerecord the fixtures);
  utility Deep Breath (357210), Breath of Eons (403631), Upheaval (396286), Flurry (44614), Strike of the
  Windlord (392983), Wake of Ashes (255937) and Sundering (197214).
- **Cooldown builds' blind spots** ([cooldown-registries.md](encounter/cooldown-registries.md#open-questions)): a
  ranked talent's value per rank, category-mask recharge auras, and whether the description match flags too many
  procs (495 of 704 modifiers), which makes most "spent before" items prompts.
- **Utility cooldowns SimC can't find.** Add by hand: the battle resurrections, Mana Tide Totem, Symbol of Hope,
  Wind Rush Totem, Time Spiral and Rescue.
- **Friendly damage nobody has classed.** Price of Progress (1233429), Guardian's Hide (1272097), Fiery Rush
  (365199), Blessing of Dawn (210380), Shadow Mend (186439), Void Leech (451963), Killing Spree (424564); Stagger,
  Roar of Sacrifice and Cauterize have proposed classes, unverified.

## Encounter analysis

- **What ended a pull can turn on one death's timing** (`analysis/pull_cause.py`): only deaths up to `tie_ms` after half
  the raid was dead count, so on `xk73VCBywmavDKz9` 23 the early Viscous Cyst pop at 101.5 s, which did much of the
  killing 2 s later, loses to the Venomous Surge window before it.
- **A resurrected player reads as dead until they cast** (`analysis/availability.py`, `Lives`): no stored pull has a
  `resurrect` row, so their first cast is what shows it. In 37 of 396 returns a health reading came more than 2 s
  before it, and 6 of those players never cast again.
- **Cooldown availability gaps** ([analysis-rules.md](encounter/analysis-rules.md#cooldown-availability)): healer
  cooldowns used away from their assignment need raid-plan assignments; offensives cast in intermissions, when
  nothing can be hit, need the encounter files to say which phases have no target; cooldown reductions from other
  players' spells show in no build of the caster.
- **Cooldowns a random proc can also trigger.** Ascendance is the known one (`KNOWN_PROCS` in
  `analysis/damage_taken.py`, which only words it). Record which others there are, from game data or a person, and keep
  their procs out of availability everywhere. `cooldown_builds.yaml` already names a talent with a proc, Deeply Rooted
  Elements, among what may touch Ascendance; nobody has checked it. Handled: a proc during the pull is no use of the
  cooldown, since `Availability` counts casts. Not handled: a proc already up as the pull starts, which
  `_auras_at_start` takes for a use, so the cooldown isn't listed as ready. Any later list of what was ready has to go
  by casts too.
- **Coverage of long damage windows** (`analysis/cooldowns.py` `window_coverage`): `covered` is judged at the first
  hit only, and a raid cooldown started before the last hit counts as late. Kith'ix's Eightfold Eclipse spans six
  hits over 43 s, so the later eclipses go ungraded and cooldowns aimed at them read as late (Mythic kill: two
  at +8.5 and +10.4 s, at the second eclipse). Judge coverage tick by tick for such windows.
- **No field says a mechanic swaps tanks**, so the Tanks view takes a stacks rule as the tanks' from who held a boss
  ([the share](encounter/burns-and-tanks.md#the-holder-share)). Stone Breaker, Bonecrumble Slam and Devastated have
  pulls where no hit lands on a boss holder, not yet explained, and drop out of those. A per-mechanic field outside
  `encfile_hash`, set by a person, would settle it.
- **Utility auras aren't fetched.** Ally auras need a third Buffs filter, enemy ones an Enemies Debuffs request
  whose cost no fixture has measured. Add when an analysis needs durations or who was stunned.
- **The analyst can't reach most cooldown casts.** A 10-minute pull casts about 320 cooldowns; the digest shows 46
  and `cooldown_timeline` returns at most 25 rows filtered by phase only. Choose between exposing the full stream
  with filters and paging, per-spell summary records, or both
  ([sizes and options](https://claude.ai/code/artifact/5a2d02ed-c264-4e0a-8f2d-a79e0f86fff3)).
- **The Mechanics tab is over its speed limit on the longest pull.** Opening it takes about 125 ms on
  `H7z1fqDXjRTFnbtg:15` on the dev server, against 100 (`INPUT_BUDGET_MS`), nearly all of it script time: rendering
  every row and building each spell icon's address (`useSpellIconUrls`). `tabs.spec.ts` checks it, but only with that
  report in `E2E_REPORTS`, which CI leaves out.
- **Wrong-target damage.** Design settled (`docs/encounter/midnight-season-2-recorded-nights.md`, "Log investigations";
  contract text in `docs/plan-changes.md`, `encounter/spike-logs`): (1) done: the fetch measured on one long pull
  (`docs/wcl/report-data.md`, "Damage done to NPCs": `DamageTaken` with `hostilityType: Enemies`, the same rows for 20%
  fewer points; there is no `absorbed` field, so amounts are `amount` only); (2) done: ingest fetches it and keeps every
  row as a `DamageTaken` event on an NPC target; (3) add `kill_targets`, an `off_target_share_gt` rule, a `KILL TARGETS`
  digest section and a `kill:<id>` ref; (4) author Ula'tek's Venomous Heart entry. The same fetch places every NPC the
  raid hits in the replay (WEB-70). Every real fixture has its pages, so kill targets can be tested on a real pull.
- **Other uses of positions.** Only per_cluster blame and the replay use them. Not built: who stood in Volatile Purge
  or a soak, formation checks (stacking, splits, subgroups from a raid plan), an analyst position tool. The positions
  route leaves pets out.
- **Timeline markers without a place** (`api/views.py`, `Places`): cooldown casts are not placed (a pet's cast is
  stored as its owner's, so the cast row's own unit is lost in `analysis/cooldowns.py`), dispels and aura failures
  have none (Dispels, Buffs and Debuffs rows carry no position), and a hit from a Threat swing row carries the NPC's
  position, not the player's. Carry the cast row's own source through `CooldownUse` to place casts.
- **Older pulls change `events_hash` when they are processed again.** 235 of the 480 pulls in the maintainer's data
  directory were stored before `NORMALIZE_VERSION` 2 and normalize to another `events_hash` now; in the 40 compared, only
  `source_instance` on Deaths rows differs. Their next process job rebuilds their records and makes any cached review
  stale. Decide whether to let that happen, or to keep a review across a change its findings don't depend on.
- **Positions on encounters that change maps.** No recorded pull has several maps. When one is recorded, check
  `mapID` changes at the move; anything over time must split samples at a map change, and blame assumes an NPC
  stays where it was last sampled.
- **Failures charged to no one.** Occurrences with no aggro holder and soak failures need raid-plan assignments.
- **The CLI's `/review` doesn't use `ReviewPull`.** It needs the cross-pull synthesis `ReviewPull` leaves out; give
  the graph a way to synthesize from findings it is handed if `/review` should report per-pull progress.

## Pull reviews

- **Measure the prompt-cache hit rate and the cost per pull.** Review a recorded night on the real analyst model
  (it spends money: ask first) and record both in `docs/decisions/web.md` (WEB-22), replacing the architecture page's
  estimate. The usage ledger already holds cached and cache-write tokens per call.
- **Choose the analyst model and the quota.** The worker uses whatever `ANALYST_MODEL` or the provider setting names;
  `KHADBOT_REVIEWS_PER_DAY` defaults to 10 until the real numbers are set.

## WCL fetching and points

- **Choose a limit scheme and tier.** KhadBot is on the current 3,600 points an hour; the new scheme gives 1,000
  application and 250 database points plus a per-user pool, and Gold or Platinum subscriptions multiply them.
  Before opting in, check the user-eligible label on every field ingest reads; after, run the budget probe with a
  non-owner account to learn the user pool's size and what `rateLimitData` reports, then set
  `KHADBOT_BUDGET_USER_POINTS_PER_HOUR` and turn `KHADBOT_BUDGET_USER_TOKENS_SPEND_APP` off. A night is about 180
  points with batching.
- **WCL approval for commercial use.** Confirm against the schema that ingest uses no database-point fields, and
  ask WCL before any paid tier, with the questions on storing and serving derived data.
- **WCL's limit on filter length** is unknown; the defensive Buffs filter holds 100 IDs.
- **Ten replay aura IDs are unconfirmed** and left out of `config/registries/replay_auras.yaml`: Asphyxiate 221562,
  Mighty Bash 5211, Typhoon 132469, Landslide 414257, Intimidation 474421, Mass Polymorph 383121, Ring of Frost
  82691, Holy Word: Chastise 200200 and Heroic Leap 6544 and 362043. Confirm each from a log, then add it.
- **Watched pulls can stay without replay auras** (`docs/encounter/replay-auras.md`, "At the end of a watch"); only
  `scripts/data/add_replay_auras.py` adds them then.
- **Batched fetch saving unmeasured.** The saving (ENC-22) hasn't been measured through the shipped code path.
- **Filter Healing to `type in ("heal", "damage")`.** Saves about 20% of Healing's points and kept every record on
  the fixtures apart from one Buffs-filter artifact. Before setting it: probe the `in (...)` form live, pin recorded
  ingest to unfiltered Healing, and check an absorb defensive still shows from Buffs alone.
- **Sign-in details unconfirmed.** Whether a refresh rotates the refresh token, and WCL's error text for a private
  or missing report, are unrecorded. A retried ingest re-reads the stored token rather than forcing a refresh.
- **WCL ability icons unconfirmed.** `masterData.abilities.icon` is in the query but no recording has it.
- **Report guild and visibility unrecorded.** `GET_REPORT_META` asks for them, but no recorded `report.json` has
  them (replay answers from those), so the fields and the query's cost with them are unconfirmed until a live fetch.
- **Character matching by name.** Metadata gives no server per actor, so a same-named player from another server
  matches; ask for the actor's `server` if the schema has it.

## Jobs, budget and retention

- **The access check never marks a report gone.** Only an ingest, a watch poll and a report lookup do, so a deleted
  report nobody opens again stays listed (`docs/hosting/operations.md`, "Reports Warcraft Logs no longer has"). A
  deleted report's answer is also unrecorded (`docs/wcl/access-and-points.md`, "Open questions").
- **Retention gaps.** The lifecycle script and records cleanup have run only against moto and fakes; run the
  script against R2 on staging. A backfill selects every projected pull, current ones included.
- **Live watch gap.** Whether WCL lists an in-progress fight with a future end is unverified.
- **WCL budget gap.** Concurrent jobs are charged each other's points (no per-request cost from WCL).

## Logs and observability

- **Error tracker service not chosen.** The API, worker and web app report through the Sentry SDKs once a DSN is
  set; whether that is Sentry's hosted plan or GlitchTip run ourselves is open (HOST-26), and no DSN is set anywhere.
- **Hosted logs aren't collected.** Staging and production lines stay on the platform's stdout. It waits on the
  hosting platform and on choosing Grafana Cloud or a Loki run ourselves (HOST-23). `config.alloy` finds containers
  through the Docker socket of the `khadbot` compose project, which a platform doesn't offer: use the platform's log
  drain or an Alloy sidecar. Measure line volume on staging before choosing retention.
- **Hosted deploys don't set `KHADBOT_ENV`.** Only `deploy/stack.env` and the dev loop set it; without
  `env=staging`/`prod` the dashboards' env picker can't tell environments apart. Set it in the platform's config.
- **The read-only Postgres role exists only on the local stack.** `deploy/observability/postgres/readonly.sql` runs
  from the `obs-readonly` compose service. A hosted database needs the role made by an operator step, its password in
  the platform's secrets, Grafana's `khadbot-pg` data source over TLS, and a read replica if dashboard queries load the
  primary.
- **No hosted Grafana access model.** The local Grafana lets anonymous users act as Admin because it binds to
  127.0.0.1. A hosted one needs real sign-in, a decision on who gets access, and data sources provisioned with the
  UIDs the dashboards name (`loki`, `khadbot-pg`).
- **Hosted log retention isn't set.** Lines hold WCL user IDs and report codes; choose how long they're kept and
  record it in `docs/hosting/operations.md` beside the bucket retention.
- **Alerts have no contact point.** The rules show only in Grafana's Alerting list until a channel is chosen.
- **Not yet: traces** (OpenTelemetry to Tempo, with `trace_id` in the log contract) **and Postgres slow-query
  logging** (`log_min_duration_statement` on staging, collected by Alloy).

## Storage and read models

- **A registry or version change needs a backfill run for every boss** (`main.py backfill --encounter`). Until a
  boss's run, its pulls show no cause or mechanic figures (`stale`); nothing lists the bosses or queues them all.
- **A set of casts the wipe falls inside counts whole in the night's grid.** `pull_occurrences` keeps how many of a
  player's failures came after the wipe, not how many charged to no one did, so a set with one cast finished before it
  and one after shows 2 there and 1 on the pull's own page. It takes a new column (7 of 2,682 failed times in 480 pulls).
- **Read-model equality runs on SYNTH01 only in CI** (no LFS in the `hosted` job).

## Hosted API

- **No hosting platform chosen** for the API, the worker and the web app. Every hosted item in "Logs and
  observability" and the web app's "Not deployed" wait on it;
  `docs/hosting/observability.md` ("Open questions") lists the decisions due with it.
- **Unused Blizzard client.** Game art no longer uses Blizzard's Game Data API (`docs/game-art.md`). Review
  removing the `blizzard` package and its tests, `BlizzardConfig` and the `BLIZZARD_*` settings (`.env.example`,
  `docs/hosting/configuration.md`), its import-linter layer and `CLAUDE.md` mention, and the `blizzard` commit tag;
  keep it only if raid tiles or class and spec icons are wanted from it.
- **Game art uploads are manual.** Each environment's bucket is filled by running `scripts/data/upload_art.py`
  by hand (`docs/game-art.md`). A deploy step could run it, since it skips unchanged files, but it would need
  Pillow outside the `dev` group and would make a deploy reach wago.tools, so a wago outage must only warn.
- **Client data isn't read from the install yet.** The art manifest, the art files, the spec roles and the journal
  dump all read published copies. DATA-8 now allows extracting from the maintainer's install; move them to a local
  extraction step (a CASC reader in `scripts/data/`) so an outage or a lag on a new build no longer blocks them.
- **No placeholder for a boss without an arena background.** Its replay draws a plain grid until its room is captured,
  as every boss of a new raid does at first. Add one fallback image for all of them: a neutral floor that can't be
  taken for a real room, sized to the pull's own samples since it has no bounds, and named as a placeholder in the
  replay's caption.
- **No background for a broken piece of Ula'tek's platform.** Circling Prey destroys pieces during Stage Three; the
  replay keeps drawing all four.
- **NPCs without a portrait.** These are in the recorded logs with no known display, so the replay draws their plain
  marker: Summoner Jawae, Hoji, Useless Junk, Axegrinder, Spectral Coil, Toxin Cloud Stalker, Weakened Doomscale,
  Mindstinger Egg, Rocky, Worldcore Watcher, [DNT] Forged Bow, Titanstrike Cannon, Gemellus Unbound, The Dark Eclipse.
  Recipes with empty `npc_ids` (`config/portraits/`) wait for a log that names the creature.
- **Viewer fixes to offer wow.export.** `scripts/data/arena_capture/` corrects four things in its map viewer that aren't
  about capturing: buildings and their models drawn once per map tile they span, ground chunks with more than eight
  textures, liquids stored in buildings never drawn, and texture-set liquids drawn wrongly.
- **Icons cover only cooldowns, dispels and mechanics.** The art manifest takes cooldown spells, dispel spells and
  mechanic icon abilities; other report abilities draw no stored icon (Wowhead's links show theirs). More would need
  lookups driven by report data.

## Web dashboard

- **The replay's scene data** (`encounter/scene/`). The entries of `replay_utility.yaml` are `verified: false`. No
  stored ability table has Mana Tide Totem or Symbol of Hope, so neither is announced.
- **Procs fill the followed player's recent casts** (`layers/followed.ts`): the log records a proc as a `cast` row
  (Soul Fragment, Shadowy Apparition), so the list of five can show little else. Nothing says which casts are procs.
- **Channels have no cast bar.** A channel has no `begincast`, so the scene's `casts` leaves it out and the replay shows
  nothing while it runs; a kick on one is only in the kick list.
- **A debuff applied with several stacks reads as 1** until its next stack row: `applydebuff` carries no count,
  so the replay's frames and `lethal` show too few until it changes.
- **Talent data for every pull, then delete the talent guessing.** The next task once the replay visuals land.
  - Load `CombatantInfo` for the pulls stored without it ([report-data.md](wcl/report-data.md)): all 480 as of
    2026-12-26. About 1 WarcraftLogs point a pull, so ask first. It changes `builds_hash`, so saved reviews of those
    pulls go stale and cost money to redo. Then check that each `placed` spell has one size and time.
  - Delete `encounter/scene/talent_guess.py` whole: `specs_from_casts` with its call in `reach.py`'s `specs_of`, and
    `sizes_that_fit` with its call in `ring_fit.py`.
  - In `ring_fit.py`, give `RingAsk` one `radius` in place of `radii` and `size_group`, and drop `RingFit.radii`, the loop
    over sizes in `fit_rings` and the size groups in `placed.py`'s `_rings`. A spell with several sizes is then not fitted.
  - Delete `spec_spells`: `SpecSpells` and its field in `config_files.py`, `build_spec_spells` in
    `scripts/data/build_cooldown_builds.py`, and the block in `spell_reach.yaml`.
  - Delete the several `radii_yd` and `stands_s` of `replay_utility.yaml`, with the check against them in
    `parse_spell_reach`: the reach file has the base value and its talents.
  - Their tests: `test_the_casters_own_casts_tell_their_spec`, `test_a_builds_spec_goes_before_what_was_cast` and
    `test_a_spot_whose_size_alone_is_open_has_no_ring_to_draw` (`test_placed.py`), the four about sizes in
    `test_ring_fit.py`, and `test_reach_file_says_which_spells_tell_a_spec`.
  - Their docs: the `talent_guess.py` paragraph and list in
    [replay-placed.md](encounter/replay-placed.md#size-time-and-range), and `spec_spells` in
    [cooldown-registries.md](encounter/cooldown-registries.md#spell-reach).
  - Keep: a build's talents, a spec that rules a talent out, and leaving a size or time open for a player without a build.
- **Spatial Paradox isn't counted in a spell's reach** (406732, another player's Evoker buff). It doubles the cast range
  of spells and the radius of Stampeding Roar (106898, 77764), so a 15 yd ring is too small while it is up. The stored
  pulls have 33 casts of it. `encounter/scene/reach.py` reads only the caster's own talents.
- **Replay gaps** (`apps/web/src/components/replay/`): the raid frames show encounter debuffs only (WEB-66): revisit whether
  a player's own auras (defensives, externals) belong on them, which needs the positions route to send them; the frames
  aren't in raid groups, which the log doesn't carry. Not built: authored mechanic shapes (soak circles, lanes) drawn from encounter
  files with a source and `verified` (WEB-69); later lenses and layers (the kill's ghost over a wipe, one mechanic
  across the night, raid-note assignments on the floor). In Beside (WEB-67) the whole-pull strip under the timeline keeps its funnel
  pointing down and its phase names overlap at half width; it wants a compact variant there. An NPC nobody hits,
  casts or swings for a while still goes stale and leaves after 20 s with no death known (WEB-70): Spectral Coils
  and Doomscale Eggs are never placed, and a pull fetched before damage taken by NPCs (every real fixture) keeps the
  sparse tracks. Adds that share a name and appear at once take their numbers by instance (WEB-73).
- **What the scene doesn't say about enemy casts** (`layers/casts.ts`, `layers/frontals.ts`): `casts[].hit` has no times,
  so hit rings show at the finish; a kicked frontal has no aim row, so no shape; and `meant_for` can't tell a tank
  who took a frontal wrongly from one who belonged in it, so a tank is never marked.
- **A totem's dispel is its owner's** in the scene (`encounter/scene/dispels.py`), with nothing saying a totem did it, so
  the replay's line comes from the shaman.
- **Adds hidden under a boss.** The replay draws bosses over adds (`drawNpcs` in
  `apps/web/src/components/replay/layers/units.ts`), so an add standing against a large boss is partly or fully covered, more
  so when zoomed in, since a boss's disc grows with the floor. Seen in part on Vixilath (Mythic). Pointing at the add
  only names it; it isn't drawn on top.
- **Class colours on dark map art in the light theme.** The replay takes the theme's class colours (`readPalette` in
  `apps/web/src/components/replay/draw.ts`), and the light theme darkens them for text on white, so on the dark arena
  art markers lose contrast and hunter, monk and rogue look alike. Likely fix: use the dark theme's class colours,
  outlines and text halos whenever map art is drawn, and keep the light ones on the plain grid.
- **Replay moments** (`apps/web/src/components/replay/`, WEB-62 to WEB-65): under `nearest_carrier` blame the line
  starts at the failed hit's own row, since the marker doesn't carry the occurrence's victim's sample when the victim
  is another player; under a range rule the measured other end isn't in the marker, so no line is drawn; an evidence
  chip clears `?t` before the replay puts it back, so a chip for the ref already selected briefly reads 0:00.
- **Pop-up replay** (`apps/web/src/components/replay/mini-replay.tsx`, WEB-84, WEB-85): with 20 players on the least
  floor (160 px) the groups and the ringed player read, but stacked players and their names overlap; a boss at the
  edge of the raid's part of the floor can be cut off. "Open full page" shows only for the kinds with a page of their
  own (`recordPagePath` in `lib/pull-route.ts`). Cluster and failure times inside a mechanic's chips open its record, so
  replaying one takes a second click.
- **The detail window gives focus back late**, once its closing animation ends (`onCloseAutoFocus` in
  `components/panel/detail-window.tsx`), so a key pressed on the page before that loses its place.
- **Other close calls** (low health without dying) are not on the Deaths tab.
- **The Deaths pages against a whole night** are checked by hand: CI's stack seeds only SYNTH01, which has five
  deaths and no two in the same moment, so `e2e/deaths.spec.ts` makes its folded row by rewriting the answer.
- **A player's page is a first version** (`apps/web/src/components/players/`, WEB-99 to WEB-101). Not built: close
  calls and the health line through the pull, ready stretches and "of a possible" on their cooldowns, jobs,
  preparation, output, comparing with another player or pull, and a player over a night. The API relates only raid
  cooldowns to what they met, so a personal or external says which damage window it was up for and nothing of one it
  came after.
- **The breadcrumb names a pull by its report code and fight number**, not its raid and pull number
  (`pull-route.tsx`).
- **Healing by player** in a damage window is not on Throughput: the damage-taken answer has no healing by player.
- **Phone layouts.** The 390-wide artboards: rail selector, panel as bottom sheet, account sheet, phone sizes,
  phone-width Playwright and axe runs.
- **Not deployed.** Add the web app as its own service with the deploy pipeline (`NEXT_PUBLIC_API_BASE` per
  environment, its origin in `KHADBOT_WEB_ORIGINS`, `NEXT_PUBLIC_SENTRY_DSN` once a tracker is chosen, with
  `NEXT_PUBLIC_KHADBOT_ENV` and `NEXT_PUBLIC_KHADBOT_VERSION` matching the API's), and a
  Content-Security-Policy with the hosts in `docs/game-art.md` (the Wowhead hosts) and the error tracker's ingest
  host in `connect-src`.
- **"So busy nights mean less waiting"** is left out of the sign-in copy until WCL's user points are on; restore it
  then.
- **The long-pull e2e tests don't run in CI** (`H7z1fqDXjRTFnbtg:15` is about 105 MB of LFS). Fetch it in CI or record a
  smaller pull with deaths past the cutoff.
- **The pull rail lists only loaded pulls** until the night overview exists.
- **Timeline cooldown lanes** (`apps/web/src/components/timeline/`): one caster's overlapping offensives share their
  row and overlap; an offensive selected by URL while the strip shows has no marker to focus; battle rezzes (in the
  Externals channel) stay absent until the rezzes are in the utility file (above); axe runs only on the default view,
  not with the toggles on or a selection.
- **Burn windows show no damage by target.** The window's page only says whether the pull holds the damage to
  enemies (`damage_by_target`). It needs that damage per window and target in the burn-windows answer, and, for pulls
  loaded without it, a route that loads one part of a pull again.
- **Damage done row** (the Damage done channel, locked in the Channels menu as "Needs a new WCL fetch"): the fetch
  exists (damage taken by NPCs, `docs/wcl/report-data.md`); it needs per-second damage done in the timeline payload,
  a row of its own beside damage taken vs healing, and the channel unlocked.
- **Tunable checks**: let a reader change what counts as a failure and what is shown, filter what feeds it (short
  cooldowns, by length or by spell), add and remove checks, and build queries to grade any pull against, alone or
  shared with their raid. The encounter files' failure rules become each boss's default set. To settle: where sets are
  stored and who may change them; which set reviews, the wipe's cause and shared links use; how a changed rule number
  (a soak count) is judged when the records keep only the verdict. Until then, so little is redone: filter over the
  stored records and never change them or a hash; keep default limits as data in one place, applied by one function;
  serve the measured number beside a verdict; key by mechanic, rule and spell ID; always count what is hidden.
- **What ended a pull, where the encounter files say too little** ([rule](encounter/analysis-rules.md#what-ended-a-pull)).
  - No field says a mechanic is meant to happen in a phase, so its damage there can be named as the cause: Sszorak's
    Viscous Cyst has to be popped in the Howling Maelstrom intermission. Its failure rule can be limited to phases, its
    weight can't. A field such as `not_a_cause: {phases: [...]}`, outside `encfile_hash`, would do it.
  - No field says a phase or mechanic pushes players, so a push shows only in how fast the raid moved, and the story
    can't say what to do about it.
  - Ula'tek's and Forgewatcher Eccutus's enrages have no failure rule, so they are found by `enrage` in their IDs.
- **Focusing the timeline on one player**: no way to draw only one player's mechanics, deaths, dispels and casts;
  the personal rows follow a selected death only.
- **Timeline on touch**: panning is native scrolling and the brush (`?t`) is mouse and pen only, since the chart
  draws its own brush (`track-gestures.ts`); a touch reader picks a window only through Z on a marker or the events.
- **Zoom by wheel or keys can open the whole-pull strip off-screen**: only the Zoom in button scrolls it into view
  (`revealStrip` in `whole-pull-strip.tsx`), since scrolling the page under the pointer or a focused marker would
  move what the reader is on. A reader deep in a tall chart who wheels in may not see the strip above.
- **More than one detail inspector.** The pull page's detail window pops out into a single inspector, so comparing
  two records means stepping Back and Forward. If that proves common, add a pin that keeps a window and opens the
  next record beside it: at most two, only the focused one's ref in the URL.

## Dev loop

- **WCL's real missing-report answer isn't recorded**, so replay's wording may differ from WCL's (ask before the
  live call).
- **A worker start costs about one WCL point** with real credentials (budget sync).
- **WCL replay limits.** The point counter is per process; a short reset period confuses the budget until its next
  sync; the live report hides fights only in metadata; a stock worker can't replay SYNTH01; a registry or encounter-file
  edit makes replay refuse the changed spec until the fixtures are recorded again (points); no e2e spec opens
  `H7z1fqDXjRTFnbtg` fights 10 and 15 in one request, so only unit tests replay a batch.
- **The real recorded reports' queue replay cases don't run in CI.** The `hosted` job skips LFS, so
  `test_replay_pg.py` replays only SYNTH01 there, and a break in the real cases shows only in a local
  `mise run test:integ`. Run them in a
  scheduled job that fetches LFS, or add the smallest real pull to a CI LFS fetch, within the bandwidth budget
  `check.yml` describes.
- **Not verified:** a real WCL sign-in through the dev loop; `dev:smoke` in CI.
- **Tests of a one-off probe script.** `scripts/wcl/compare_merged_filters.py` runs only by hand and its results are in
  `docs/wcl/probes.md`, yet it has 679 lines of unit tests. Drop the tests, or the script with them. Keep
  `probe_wcl_budget.py` and its tests, which choosing a limit scheme still needs.

## Security (code review, 2026-11)

The review's high and medium findings are fixed (HOST-17 to HOST-21 and WEB-21). Open, most severe first:

- **Medium. The rate limit counts the proxy.** Set `FORWARDED_ALLOW_IPS` with the staging deploy; uvicorn has no
  `limit_concurrency`, and each API process counts on its own.
- **Medium.** The CI `audit` job skips three `orjson` 3.11.8 advisories (PYSEC-2026-4403, 4405 and 4406) that no
  release fixes yet; 3.13.0 is affected too. Upgrade `orjson` and drop the `--ignore-vuln` flags once one does.
- **Low.** One watch per report, held by whoever asks first; a later watcher gets 409 `watch_in_progress`. Letting
  them join (see it, keep it when the owner stops, take over polling) needs a watchers table: a migration.
- **Low.** Docker base images are pinned by tag; pin digests with the deploy pipeline.
- **Low.** The "not plain-HTTP localhost" interlocks have run only in unit tests; confirm on staging.
- **Low, suspected.** Record builds hold one API-wide lock; include it in the staging load test.
- **Deferred to staging:** TLS and HSTS, CSP, production origins and redirect URI, cookies across web and API
  hosts, platform secrets, the container's user and permissions, proxy settings for event streams, Postgres roles,
  and a real WCL sign-in end to end.
