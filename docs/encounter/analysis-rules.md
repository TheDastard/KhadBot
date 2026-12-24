# Encounter analysis rules

How annotation and analysis read a pull: what the encounter file declares, what counts as a hit, a failure and an
anomaly, who a failure is charged to, how aggro and positions feed that, when a cooldown counts as ready, how
player health is read and what ended a pull. What raid cooldowns met is in [damage-taken.md](damage-taken.md). The stages around them are in `pipeline.md`; what the recorded nights showed is in `recorded-nights.md`.

## Encounter files

- **Path.** `config/encounters/<zone_id>-<zone_slug>/<encounter_id>-<encounter_slug>.yaml` (Ula'tek:
  `53-the_venomous_abyss/3492-ulatek.yaml`). The zone ID is WCL's, the only instance ID the data carries. Slugs are
  lowercase, apostrophes dropped, other runs of non-alphanumerics turned into `_`. The file declares
  `zone: {id, name}`; the loader rejects a path that doesn't match the declared zone, encounter ID and name, and an
  encounter ID with two files.
- **Difficulties.** Every entry (phase, mechanic, damage window, burn window, ignored ability) has a required `difficulties` list
  (`lfr`, `normal`, `heroic`, `mythic`; WCL codes 1, 3, 4, 5, of which 4 and 5 are confirmed on recorded reports).
  Validation runs per difficulty, so an ID may repeat on entries whose difficulties don't overlap. Analysis uses
  `load_encounter_view(encounter_id, pull.difficulty)`: that difficulty's entries only, or None (coverage `none`)
  when no phase covers it. `encfile_hash` is taken over the view, so editing one difficulty leaves the others
  cached. The ingest filter uses every difficulty's ability IDs.
- **Mechanic descriptions.** `description` is one line of plain text, at most 300 characters
  (`MECHANIC_DESCRIPTION_MAX_CHARS`): what the mechanic does and, with a failure rule, what a failure means (who
  failed and how). Required on every mechanic with a `failure` rule, optional on the rest; damage windows have none.
  It is in `encfile_hash` when set (an unset one is left out of the dump), and the `mech:` ref, `query_mechanic` and
  `GET /v1/encounters/{id}/names` (`mechanic_descriptions`) carry it. The digest leaves it out: Ula'tek's 30
  descriptions come to about 1.1k tokens (`len(text) // 4`), nearly a third of the 3,600-token ceiling
  (`tests/unit/encounter/test_real_fixtures.py`).
- **Verified.** Every mechanic carries `verified` (default `false`), as registry entries do: it turns `true` only
  after a person has inspected the entry (IDs, rule, threshold, blame and description) against the logs. Authored
  files write it explicitly. It is left out of `encfile_hash`, so flipping it rebuilds no annotation, digest or
  finding; analysis and the analyst never read it. `GET /v1/encounters/{id}/names` serves it (`mechanic_verified`)
  and the dashboard tags unverified mechanics in the Mechanics section, the mechanic panel and the death panel.
- **What-to-do lines.** `fix` (optional, any mechanic) is one line saying what to do differently on the next pull,
  at most 70 characters (`MECHANIC_FIX_MAX_CHARS`); a longer one, or one with a line break, fails at load. A mechanic
  with a failure rule and no `fix` gets its rule's default (`encounter/fix_lines.py`), which fills in only the name
  and the rule's own numbers, and may run longer. `mechanic_info` on the names route serves the line and whether it
  is `authored`. It is left out of `encfile_hash`, so editing it rebuilds nothing; analysis and the analyst never
  read it.
- **Mechanic icons.** `icon_ability_id` (optional) names which of the mechanic's `ability_ids` stands for it as an
  icon; one outside them fails at load. Unset, it is the first ability ID (`Mechanic.icon_id`). It is in
  `encfile_hash` only when set. `GET /v1/encounters/{id}/names` serves the resolved ID in `mechanic_info`, beside
  the abilities, kind, severity and `failure_summary`, the failure rule in plain words (one template per rule in
  `api/names.py`, after `failure-rules.md`).
- **Burn windows.** `burn_windows` (optional) lists stretches of the fight to spend offensive cooldowns in. Three
  kinds qualify: (A) a prolonged stretch where the boss takes increased damage (Forgewatcher Eccutus's Protocol:
  Forge Order); (B) a damage check, where a set amount of damage must land in time, on the boss or on adds, or the
  boss heals, wipes the raid or casts a devastating mechanic (Ula'tek's Venomous Heart); (C) a stretch where the
  raid deals increased damage. An execute that exists only on kills is not one. Mark a window by its aura when the
  aura's apply and remove rows are stored, else by hits or casts already in the file, since a new ability ID
  refetches enemy casts. `stakes` (required) says what missing it costs, and the entry's comment names the ground.
  `critical` on either of two: missing it wipes the raid directly (a final mechanic that kills everyone, a
  berserk, a lethal raid-wide mechanic: Kith'ix's last Eightfold Eclipse), or it is the fight's dedicated burn,
  light on mechanics, with an enrage tight enough that missing it ends in an enrage wipe (Ula'tek's Venomous
  Heart). `optimal`: using it eases or shortens the fight, but the enrage leaves room to miss it. One value covers
  every difficulty the entry lists; stakes that differ by difficulty take two entries. Fields: `id`, `name`,
  `stakes`, `difficulties`, `ability_ids` and `aura_ids` (at least one of the two), `npc_game_id` (optional, only
  with `aura_ids`), `cluster_window_ms` (required, above 0), `phases` and [`ends_with_adds`](burns-and-tanks.md) (optional). Its markers are hits on players and casts by enemies of `ability_ids`. Its aura spans run from each
  apply of an `aura_ids` buff or debuff to its remove on the same actor (and instance), on any actor or only those
  with game ID `npc_game_id`: another apply, stack or refresh extends a span, one still up at the pull's end ends
  there, and a remove that is the first row of that aura on that actor starts at 0 (later removes with nothing open
  add nothing). `phases` keeps the markers and the spans that start in one of them. Markers and spans whose gap is
  at most `cluster_window_ms` form one occurrence, from its first marker or span start to its last marker or span
  end (`burn:` ref; `annotate/burns.py`). Which aura rows exist: enemy Buffs (every buff on an NPC), player Debuffs
  (unfiltered) and player Buffs of the cooldown files only; debuffs on NPCs are not fetched (`pipeline.md`,
  "Fetch: raw page cache"). An ability may be in a damage window and a burn window at once, but in one burn
  window per difficulty, and an aura in one burn window per difficulty. Aura IDs are not ability IDs: they don't
  filter enemy casts or count as registered damage. An empty list, empty `aura_ids` and unset `npc_game_id` and `phases` are left out of
  `encfile_hash`. Cooldown availability reads them (below).
- **Unknown keys are errors** (`extra="forbid"`), so typos fail at load. `replay`: [replay-fields.md](replay-fields.md).
- **Phase triggers** are `pull`, `boss_cast`, `boss_aura_applied`, `npc_aura_applied`, `boss_hp_below`, `time`
  and `wcl_phase`. `boss_hp_below` reads the boss's health on the raid's hits on it (damage taken by NPCs), so it
  matches nothing on a pull fetched before that spec.
  `boss_aura_applied` matches an apply of its ID with a boss as source or target; the boss's own buffs come from
  the enemy Buffs data (none on pulls fetched before it), and debuffs on the boss are not fetched.
  `npc_aura_applied` (`ability_id`, `npc_game_id`) fires on an apply or stack row of the aura on any
  actor with that game ID, so it works for an allied NPC, whose auras are fetched: Kith'ix's intermission ends
  when Exhausted (1307662) lands on Lady Liadrin (268181), an apply the first time and a stack after
  (pLJz7kf2P1a4xVcR 13, GaxN3yPwk4YQ16D7 9).

## Hits, clusters and windows

- A **hit** is a `damage` event on a friendly target. Clusters, `window_occurrence`, `MechanicStat.hits` and
  `damage_taken`, and the death window all use hits. Damage figures use WCL `amount` (after absorbs and overkill).
- **Window coverage counts `target: raid` cooldowns only.** A damage window is raid-wide damage; an external on one
  player does not cover it. A `WindowCoverage` spans its occurrence's first hit (`t_ms`) to its last (`end_ms`).
- **A raid cooldown is active while its aura is up**, or, when the pull has no row of its aura at all, for its
  registry duration from each cast. On 480 stored pulls no row of Darkness's or Invoke Chi-Ji's aura was ever logged,
  and Healing Tide Totem heals from the totem (its pulses, 114942, last 10.0 s from the cast); every other raid
  cooldown with a duration logs its aura on each pull it was cast on.
- **`time_to_die_ms`** is None when the actor had no reading at 90% HP or more in that life. A second death's
  window and time-to-die are clipped to after the previous death (battle res).
- **Death rows take the killing blow.** WCL Deaths rows carry `abilityGameID: 0` and `sourceID: -1`, so normalize
  sets `ability_id` from `killingAbilityGameID`, `source_id` from `killerID` and `source_instance` from
  `killerInstance`, which WCL sends only when several NPCs share the killer's actor; the killer's name then carries
  it (`Gore Rattle #2`), as top hits do. `death_records` treats an ability of 0 as unknown and falls back to the last
  hit.

## Timeline-only data

The pull timeline (`api/views.py` `timeline`) adds what no record holds, computed per request from the annotated
frame; none of it reaches the digest or the analyst.

- **Failures outside clusters** (`analysis/mechanics.py` `unclustered_failures`): every failure row that is not a
  hit (cast, aura, aura-removal and stack rules). `player` is the `blamed_id` player, as `MechanicStat` charges it,
  so a rule that charges no one (`debuff_stacks_gt`, `not_interrupted`) leaves it null; `target` is the friendly
  actor the row lands on, such as the carrier of a debuff that stacked too high. Each marker carries its number
  among its mechanic's failures outside clusters and the `event` ref of its own row; the `mech:` ref's
  `failure_rows` (`mechanic_failures`) list the same failures with the same numbers.
- **Dispels** (`analysis/dispels.py`): `dispel` rows on friendly targets. WCL puts the dispeller in `source_id`, the
  dispel spell in `ability_id` and the removed aura in `extra_ability_id` (recorded fixture `H7z1fqDXjRTFnbtg`
  fight 15). The application is the latest `applydebuff` or `applybuff` of that aura on that actor before the
  dispel, null when there is none; a pet's dispel (Poison Cleansing Totem) is credited to its owner.
- **Damage taken and healing per second** (`analysis/per_second.py`): one integer per whole second of the pull.
  Damage taken is `amount` plus `absorbed` of every hit except the friendly-damage registry's abilities; healing is
  `amount` plus `absorbed` of `heal` rows (overheal is never in `amount`) plus the `amount` of `absorbed` rows, the
  damage a shield soaked, so the shielded damage counted as taken is matched on the healing side.

## Cooldown availability

`encounter/analysis/availability.py` judges, from casts, auras, deaths, the players' builds (CombatantInfo,
`EventStore.builds`) and `config/registries/cooldown_builds.yaml` ([cooldown-registries.md](cooldown-registries.md)),
which cooldowns a player had ready or had spent at the moments that matter. The log records casts and auras, never
cooldown state, so every claim is a bound that holds for every value the player's build allows.

- **Knows the spell** (`known_by`): `cast` when they cast it in the pull; `talent` when their build has a node entry
  in the spell's `talents` and none in its `replaced_by`; `baseline` when `baseline_spec_ids` is `[]` (every spec)
  or holds their spec, their class (`Actor.sub_type`) is the spell's, and nothing in `replaced_by` is taken. A
  player with no build (a pull fetched without CombatantInfo, or a player missing from it) knows only what they
  cast. An aura of the spell up at the pull's start from the player's own cast counts as a cast.
- **Uses.** Each cast, plus one at 0 for an aura the player had up when the pull started (a CombatantInfo aura they
  are the source of, or a Buffs remove with no apply before it). Otherwise every cooldown is ready at the pull's
  start. A use whose effect (its aura, else the registry's duration) covers part of a window counts as used on it.
- **Which modifiers apply.** A talent modifier when the build has its node entry, a set one when the build wears
  `pieces` of the set, a baseline one always; each only for the specs in `spec_ids` (none: every spec). With the
  build or its spec unknown a modifier may apply, and is applied wherever that keeps the claim safe.
- **Longest recovery**: base cooldown and charge cooldown with every static modifier that lengthens them and may
  apply (Retribution's Divine Protection, +30 s; Unyielding Will, +20 s on Anti-Magic Shell), at the base charges.
  **Shortest**: with every static modifier that shortens them or adds a charge and may apply. Time to get a use
  back follows `CooldownBuild.base_recovery_ms`; flat changes apply before percentages.
- **Ready** at `t`: knows it, alive just before `t` (no death since the last cast or resurrect), and a charge left
  just before `t` when uses are replayed with the longest recovery and the base charges, one recharge running at
  a time. With one charge that is: no use in the longest recovery before `t`.
- **On cooldown** at `t`: no charge left when uses are replayed with the shortest recovery and the most charges.
  `certainty: exact` when no `proc: true` modifier that may apply touches the spell and its cooldown is known not to
  scale with haste (`hasted: false`); otherwise `prompt`, a question for the reviewer, never a failure. Between the
  two bounds nothing is claimed. A spell with no entry in the cooldown-builds file gets no claims.
- **Damage windows** (`WindowCoverage`): `ready_unused` lists every alive player's raid and external defensives
  ready at the first hit and not used on the occurrence (first to last hit); `spent_before` those on cooldown at
  the first hit because of an earlier cast whose effect ended before the window, with the cast's `cd:` ref and
  `before_ms`.
- **Deaths** (`DeathRecord.personals_ready`): personal defensives ready at the death and not used in its window
  (clipped to the previous death). Those with a cooldown under 60 s are in `short_personals_ready` instead, which the
  digest leaves out ([cooldown-registries.md](cooldown-registries.md#short-cooldowns)).
- **Burn windows** (`BurnWindowUse`, the `burn:` ref): `offensives_used` (casts whose effect covers part of the
  window), `held` (personal and external offensives ready at the start, not used, their player alive throughout)
  and `spent_before` (offensives of any target on cooldown at the start). Raid offensives are never `held`:
  Bloodlust and its kin are gated by a raid-wide debuff the cooldown data doesn't show. The record carries the
  window's `stakes`: through a `critical` window a held offensive is a missed use, a finding in its own right;
  through an `optimal` one it is a question for the reviewer, like a `prompt`.
- **Dead players** are never ready and never listed as having spent a cooldown, since they couldn't have used it.
- The digest's `COOLDOWN AVAILABILITY` section shows a few names per line (`AVAILABILITY_*` caps in `digest.py`),
  marks prompts with `?`, and puts uncovered windows, deaths before the cutoff and critical burn windows first. A
  burn line names its stakes and lists holds as `held, missed:` (critical) or `held?:` (optimal).
  `cooldown_timeline` and `query_deaths` return every item.

## Player health

`encounter/analysis/health.py` reads health from the stored events. A **reading** is the health a `damage` or `heal`
row shows for a player it targets (`hp_pct`, after the hit or heal, one decimal). The log has no other health, so
nothing is filled in between readings. `GET /v1/reports/{code}/pulls/{fight}/health` serves three reads:

- **Raid per second.** For each second of the pull, the average of every player's lowest reading in it, and the
  players alive. The lowest, because the last reading of a second hides a hit that was healed within it.
- **Who is alive** is `availability.Lives`, as for cooldowns: from the pull's start, and after a death once a cast of
  their own (not a Demon Hunter's souls, nor within 200 ms: ENC-90) or a resurrect shows it; per second, at its end.
- **The dead count as 0** in the average.
- **A living player with no reading in a second** keeps their last second's low, with no time limit, unless they have
  died since: after a resurrection their health is unknown until the next reading. A player whose health is unknown is
  counted alive and left out of the average, which is null when nobody's is known. On the example night a silence
  between two readings of a living player lasts 9 s at most, and 98.6% of readings follow none.
- **Lows in a window** (at most 30 s, both ends included): each player's lowest reading. One who died in it is at 0,
  at the death; one dead throughout is at 0 with no time. With no reading in it, their last one before it since any
  death, whose time is then earlier than the window.
- **One player's readings** in such a window are every row, unreduced.

## What ended a pull

`encounter/analysis/pull_cause.py` names what a wipe's collapse began with, or says why it can't. It reads
`pull_facts.py` (deaths, damage by source, failures, windows, enrages) and keeps every number in one frozen
`CauseLimits` (`cause_limits.py`), an argument with defaults. It is computed for each request beside the records: it is
in no record, hash or cached review.

The idea: take the players whose deaths lost the pull, count the health each lost in their last ten seconds by source,
and leave out what the same sources do to everyone all fight long. A failed mechanic counts for more than damage that
was always coming.

- **A source** is a mechanic, a damage window or an ability neither names. Abilities with one name are one source, and
  an ability named like a mechanic or window belongs to it. The friendly-damage registry's abilities and Falling are
  none. Melee and mechanics of `low` severity are weighed but never named.
- **Health lost** is in percent of the player's full health, which the log doesn't give: it is the median, over their
  hits, of the damage over how far their health fell.
- **Lost** means half the raid was dead at once: a player brought back is alive again, so one who died twice counts
  once. Later deaths count only if they came with that point.
- **The collapse** is the biggest run of deaths no more than 15 s apart that a hit explains. When none holds a quarter
  of the raid, the deaths added up one by one (`spread`).
- **A death no hit explains** had a health reading well above what the hits since then took, and no overkill.
- **Tanks** come from stored builds, else from who took a tenth of the bosses' melee swings in the pull.

It asks, in order, and the first answer stands:

| Step | Answer |
|---|---|
| Under 30 s and half the raid lived | none: `short` |
| Most of the deaths were off the platform, each just after the living were moved as one faster than players run | `off` |
| The last deaths have no hit to explain them, and too few others do | none: `called` |
| Too few died to lose it | none: `stopped` |
| A boss gained its enrage before the deaths, or the enrage did half the killing | `enrage` |
| A tank died, then melee hits did much of the killing, and the raid outright failed nothing that would be the cause | `tanks` |
| One source did enough alone | `failed` (charged to no one), `mistakes` (charged to players), `window` (fewer raid cooldowns up than it needs), `heavy` (nobody failed it) or `spread` |
| Two sources did enough together | `pair` |
| The living were below 80% for 15 s before anyone died | `healing` |
| Otherwise | none: `mixed` |

- **Stated or `Probably`.** One source is stated from a score of 0.5: half its share of the damage and half its share
  of the killing blows, times 1.5 when it was failed. Enrages and pushes are always stated; the rest never are.
- **A short pull lost all the same** can only be an enrage, a failed mechanic or a dead tank: in the opening seconds,
  damage nobody failed kills only a raid that wasn't fighting.
- **Off the platform** is judged against where the living stood in the pull, never a boss's floor plan: a player last
  seen where the living hardly ever were. That alone doesn't tell a push from a jump after a called wipe. The living
  being moved together at 10 yards a second or more does: on the stored pulls only Sszorak's winds do it (up to 11),
  and the most elsewhere is 6.9. Without positions such a pull reads as `called`.
- **An enrage** is an `unavoidable` mechanic of `high` severity with an `enemy_aura_applied` rule, and only
  a gain that rule counts. Two bosses' files give theirs no rule, so an ID with `enrage` or `berserk` in it counts too.
- **A damage window** needs `expected_defensive_cooldowns` raid cooldowns up at its first hit (one, or two on some).
  With fewer, one of two included, it can be the `window` cause.

How often it is right:

- **Blind.** The rule as first written was tested on 60 wipes set aside and read without sight of its answers. It named
  52: 47 right, 3 a contributing cause, 2 wrong. The later changes (short pulls, off the platform, half the raid dead
  at once, how damage windows and enrages are read) weren't part of that test.
- **Fitting.** On the 139 wipes the limits were set on, as the rule is now, it names 112: 99 right, 11 half right (one
  of two causes, or a later one) and 2 wrong.

### How it is told

`encounter/analysis/pull_story.py` words the answer; `GET /v1/reports/{code}/pulls/{fight}/story` serves it.

- **A sentence is parts and refs**, never a bare string: each name, time, count and health figure is a part with its
  ID, time or value, and the sentence carries the refs of the records it rests on. One with neither a ref nor a health
  or alive figure can't be built.
- **Times** to a tenth are a record's own, never rounded (WEB-108); one to the second is a health reading's.
- **A wipe** gets a verdict, at most five steps and at most three things to do. A mechanic's comes from its `fix` line
  or its rule's default; an uncovered damage window's from which raid cooldowns were up. A cooldown the log can't say
  was back is asked about (`check`), never stated. When deaths added up, the cause's step is at its failure or hit.
- **A damage window short of raid cooldowns** is told by what was up: "no raid cooldown up" only when none was, else
  "with only Rewind up; it needs 2".
- **An enrage** quotes the first sentence of its mechanic's description for what brings it on. The log can't choose
  between several ways to let one happen, so none is chosen.
- **A kill** gets its closest calls (the living raid under 40%, or three deaths together) and what to clean up.
- **With no encounter file** it names abilities, claims no failure and suggests nothing.
- **Players** are named only where a failure is charged to them or they died, never in what to do.
- What it leaves out or cuts short is counted ("and 4 more"). `StoryLimits` holds how much is told.

## Death verdicts

`analysis/death_verdicts.py` gives each death one word, the first that fits; `death_text.py` words it and
`GET /v1/reports/{code}/pulls/{fight}/deaths` serves it. Every number is in `DeathLimits`, one argument.

**The damage that killed them** is the hits of that life, back from the death and at most 20 s, until they add up to
one full health bar. A failure or damage window **did enough** with 40% of it. So did a failure that struck the killing
blow, if that blow with its overkill was 40% of full health. What it did (`CAUSED`), adding up a mechanic's failures:

- `any_hit` and `hit_amount_gt`: the hits that failed. The other rules that judge hits: the failed occurrence's hits
  from the one that failed on, never a later occurrence's. A damage window: its hits up to its next occurrence.
- Rules that judge an aura or a cast: every later hit of the mechanic. With an `ms` to last, from when it had.

| Word | When |
|---|---|
| No clear answer (`none`) | No hit explains the death |
| Raid problem (`raid`) | An enrage killed them |
| Avoidable (`avoidable`) | A failure charged to them did enough, and more than any of the raid's |
| Raid problem | A failure of the raid's, or a damage window short of raid cooldowns, did enough |
| Survivable (`survivable`) | A personal defensive was ready for 1.5 s and unused, and they had fallen under 90% health that long before or a known damage window killed them |
| To check (`check`) | The same, but the defensive is only possibly back |
| No clear answer | Nothing above |

- **The raid's failures** are those charged to no one, to another player under `per_cluster` (any other rule's charge
  says that player was hit, not this one), or to five or more players and half of those alive as it began. Not another
  player's stacks past `debuff_stacks_gt`, nor an aura that only ended because its carrier died.
- **Shown, never deciding:** personals with a short cooldown, those used in the last 10 s and ready again, those only a
  proc could have readied, and externals, which are counted and their holders never named.
- **With no encounter file** no failure or window is known, so only Survivable, To check and No clear answer appear.
- **In a list**, deaths to one killer within 1.5 s (`fold_ms`) are one row. The verdicts stay each death's own.
- **Groups** are `pull_cause`'s: before, in or after the collapse. A death after the pull was decided (the collapse's
  last death, or half the raid dead if later; the call on a called wipe) keeps its checks and gets no word.
- **How often it is right:** of 48 deaths set aside and read without its answers, 39 agree; on Avoidable, 15 of 15.

## Mechanic occurrences

`analysis/occurrences.py` lists, per pull, each time the log shows a mechanic's failure rule being put to the raid:

| Rule judges | One occurrence is | Clean ones in the log |
|---|---|---|
| hits | one cluster of hits, as the timeline draws it | all but `any_hit`, `per_cluster` and `hits_per_cluster_gt` 0 |
| casts | the casts begun within `cluster_window_ms` of each other | yes |
| auras | the applications within `cluster_window_ms`; a later removal or stack failure is its application's | all but `aura_applied` and `enemy_aura_applied` |

- Where the log records no clean one, a view says how often it failed and never "N of M" (`basis`). A soak nobody
  takes leaves no hit, so no row: `soak_count_lt` is judged only where somebody stood in it.
- **A chance** is an occurrence a player could have failed: they were alive, and the rule could have charged them
  (they carried the aura, were not who the hit was meant for, could be placed for a `range`). Rules that charge
  nobody, and failures-only ones, have no chances and no rate.
- **Casts.** One still going when the pull ends is `unresolved`, neither clean nor failed: unfinished, its caster
  not dead or interrupted, begun within the longest completed cast's time of the end (with none completed, any
  time). Under `cast_completed`, a unit that begins again within the window of its own completed cast and never
  finishes adds no occurrence.
- Each failure, hit and point of damage in the pull's mechanic records is in exactly one row; the hits of a cast or
  aura mechanic share one `damage` row per pull.
- **After the wipe.** Every figure keeps the part after the cutoff beside the total. A wipe counts as failed by a
  mechanic only for a failure before the cutoff; wipes with failures only after it are counted apart.

`analysis/night.py` puts a pull's occurrences, its players and its story's `short` cause together for the night view,
under a key over everything that decides them (`night_key`): the encounter file, the registries, the cooldown builds,
the specialization registry, the cutoff, the code versions and the wipe rule's limits. Bump `NIGHT_VERSION` when the
wipe rule, `short`'s wording or the rules above change. The cause is the story's own; no view words it again.

## Phases and anomalies

- `GET_REPORT_META` requests `report.phases`, and each `Pull` carries its encounter's `wcl_phases` (id, name,
  is_intermission). `phase_reached` is the last detected encounter-file phase; without an encounter file it is WCL's
  name for the last transition, or its ID as text.
- **`phase_trigger_unmatched:<id>`** (`annotate.unmatched_phases`) is raised for an undetected `wcl_phase` phase
  when its WCL phase ID occurs after 0 ms at least as often as phases are listed with that ID up to it, and once
  for a `repeat: true` phase whose ID occurs more often than spans were detected for it. Phases with other
  triggers are judged in file order, for as many as the pull has distinct WCL transitions beyond those detected;
  repeating ones are not judged. An early wipe that never reached a phase is not an anomaly, and a kill doesn't
  raise it by itself.
- **`missing_data_type:<T>`** checks only DamageTaken, Casts and Healing, which every real pull has; zero Deaths,
  Interrupts or Dispels rows are legitimate.
- **`unregistered_damage:<pct>`** is raised only when an encounter file exists and the share is at least 10%.

## Aggro

- **Threat data.** Ingest fetches `Threat` (Friendlies side, about 1 point a pull). It has no threat values: it is
  NPC melee swings (misses included), taunts and NPC deaths. Normalize keeps those and drops players' taunt casts,
  which repeat Casts. The event schema carries `source_instance` and `target_instance`, which number NPCs sharing
  an actor ID; event rows and death top hits name NPCs with their instance (`Blightscale Rawling #51`).
- **Digest.** `aggro` lists per boss NPC its swings, top 3 targets with shares, and taunts by player, rendered as
  `AGGRO`; the `pull` ref resolves with the same list so verify can check it.
- **Aggro bands** (`analysis/aggro.py`): a band starts at a swing or taunt on a new player and ends at the next
  switch, the NPC's death, 20 s with no swing or taunt (`AGGRO_QUIET_MS`), or the pull end. This reproduces WCL's
  threat table: 140 of 144 bands match to the millisecond on three pulls, the rest are WCL holding a quiet band
  longer (`docs/wcl/report-data.md`). `aggro_holder(bands, npc_ids, t, instance)` answers who held an NPC. The
  digest and blame don't use the bands; the [Tanks view](burns-and-tanks.md#tanks) and the timeline do.

## Positions

The measurements behind this are in `docs/wcl/positions.md`.

- **Storage.** Normalize collects samples in the same pass as the events (`normalize_pull_with_positions`) and the
  store writes `events/<report>/positions/<fight>.parquet` (`t_ms`, `actor_id`, `instance`, `x`, `y`, `map_id`),
  recording `positions_hash` in `pulls.json`. A separate table costs +30% storage against +39% for columns on every
  event row and leaves `events_hash` alone. Facings are kept apart (ENC-93). A missing `positions_hash` makes ingest rewrite
  the pull.
- **Scale.** 1 yard = 100 units, from the run-speed peak (700 to 750 units/s against 7 yards/s).
- **Lookups** (`analysis/positions.py`): `position_at` (latest sample at or before `t`, with its age; callers pass
  `max_age_ms`) and `distance_yd` (None across maps). A hit row carries the hit player's exact position; otherwise a
  player's latest sample is 0.1 s old at the median and 0.5 s at p95. NPCs are sampled only on their own swings and
  casts.
- **Blame context** for aggro-holder blame, in order: `no_holder`; `dead` (a Deaths row at or before the first hit
  with nothing since that shows them alive again); then distance and age, recorded only for living players with a
  position. A missing NPC sample, or samples on two maps, is `no_position`. The player's sample may be at most
  1,500 ms old; the NPC's latest is used however old, since bosses stand on fixed spots.
- **Reach.** `reach_yd` is the p95 of the NPC's own swing distances rounded up: Ula'tek 21 yd (p95 20.4, max 30.3,
  n=932), Gore Rattle 18 yd (p95 17.1, max 30.7, n=399).
- **Failure rules** read positions too (`annotate/placement.py`, `failure-rules.md`): a hit rule's `range` and
  `nearest_carrier` blame place players by samples at most 1,000 ms old (`PLAYER_POSITION_MAX_AGE_MS`) and NPCs by
  their latest sample, of any age unless `npc_max_age_ms` limits it. The ages these defaults rest on are in
  `docs/wcl/positions.md` (freshness on Mythic).
- **Several maps.** `mapID` is the UI map a unit's client was on. Blame takes each NPC unit's latest sample, keeps
  units whose latest sample is on the blamed player's map, and measures from the latest of those. No recorded pull
  has samples on two maps; unit tests cover it.
- **Cache keys.** The annotation sidecar stores `positions_hash`; `PullDigest.produced_from`, `findings.cache_key`
  and the `EncounterData` records key all take it.
- **Dumps.** The blame-context fields of `MechanicStat` and `MechanicCluster` are left out when empty, so mechanics
  without blame serialize as before.

## Fixtures and goldens

- `tests/unit/encounter/test_real_fixtures.py` snapshots the first 20 normalized events and the full digest of
  every recorded fixture pull (`tests/golden/{normalized,digests}/`) using `config/`, and checks each digest stays
  under the token ceiling. It skips without the Git LFS pages. An edit to an encounter file or registry changes
  these goldens: regenerate with `pytest --update-goldens` and review the diff.
- Fixture ingest (`tests/helpers/encounter/real_fixtures.py`, through WCL replay) reads enemy Casts unfiltered, so an encounter file's
  ability IDs never leave the fixtures without that data type.
- Offline ingest of SYNTH01 through the CLI misses the cache: the CLI derives filters from `config/` while SYNTH01
  was recorded with synthetic IDs. Tests pass them explicitly.
- Tests of a whole night read the example night, 17 pulls of one Mythic Vashnik night reduced to records, occurrences
  and health lows in plain git ([README](../../tests/fixtures/encounter/example_night/README.md)). An encounter-file
  or registry edit doesn't reach it until `scripts/data/build_example_night.py` runs again.
