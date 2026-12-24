# KhadBot plan changes

Contract changes waiting to be applied to the design plans: the "KhadBot Encounter Review Refactor" plan
(https://claude.ai/artifact/Q45H17JuH5EXK8oz17CzQE) and the web portal plan
(https://claude.ai/artifact/RWKPP7XyMXb6Gb2iFGhMqD). Branches don't edit the plan artifacts themselves; they
record their changes here, and a closing plan-sync pass applies every entry to the artifacts and empties this
file.

A contract change is anything the plans specify: models, file formats, evidence refs, failure rules, digest
fields, the API surface.

How to add an entry:

- Add a `##` heading named after your branch (for example `## encounter/ingest-metadata`) and put all of that
  branch's changes under it.
- For each change, name the plan and section it changes, then write the replacement text for that section, not
  just a description of the change.
- Only add to this file. Never rewrite or reorder another branch's heading. On a merge conflict, keep both sides.

## encounter/spike-logs

**Proposed, not implemented.** These come from the log investigations recorded in `docs/encounter/recorded-nights.md` ("Log
investigations", 2026-10-16). Apply them to the plan only once the code exists. Until then, the plan should only
mention them as open work.

### Refactor plan 6.1: DamageDone fetch

Add `"DamageDone"` to `FetchSpec.data_type`. Add to the default fetch specs: "**DamageDone** (Friendlies):
damage by players and their pets to NPCs, the only source of damage amounts on enemies. Used by kill targets
(6.2). Normalize keeps rows whose source is friendly and whose target is an NPC." The fields and cost have to
be confirmed on the live schema first (see `docs/follow-ups.md`, "Wrong-target damage").

### Refactor plan 6.2: kill targets in the encounter file

Add to the encounter-file example, after `damage_windows`:

```yaml
kill_targets:                        # who the raid should be damaging, and when
  - id: heart_during_rage
    name: Venomous Heart during Rage of the Shackled
    difficulties: [heroic]
    during: {damage_window: rage_of_the_shackled}
    # other spans: {phase: <phase_id>}, {npc_alive: <npc_game_id>}
    npc_game_ids: [267460]
    ignore_npc_game_ids: []          # NPCs whose damage counts as neither on nor off target
    failure: {rule: off_target_share_gt, value: 50}
```

New text: "A **kill target** names the NPCs (by game ID) the raid should be damaging during a span. Spans:
`{damage_window: id}` is each occurrence of that window, from its first hit to its last;
`{phase: id}` is that phase; `{npc_alive: game_id}` is each instance of that NPC, from its first event to its
death in the Threat data or the pull end (for a priority add). Only DamageDone rows count. Pets count as their
owner. Damage on an NPC that is in neither list is off target."

New row for the failure-rules table, "charged to the player" group:

| Rule | Params | A failure is | Charged to |
|---|---|---|---|
| `off_target_share_gt` | `value` (0 to 100) | Only on kill targets. Each player whose off-target damage within one span is more than `value` percent of their damage to NPCs in that span. One failure per player per span, on their first off-target row. It belongs to no cluster. | The player |

Validation additions: kill-target IDs are unique per difficulty; `during` names exactly one of `damage_window`,
`phase` or `npc_alive`, and a named window or phase exists in the same difficulty view; `npc_game_ids` is
non-empty and doesn't overlap `ignore_npc_game_ids`; kill targets accept only `off_target_share_gt`, and that
rule is rejected on mechanics.

### Refactor plan 6.3, 6.4, 6.5: kill-target records, digest and ref

6.3, new record:

```python
class KillTargetStat(BaseModel):
    ref: Ref                             # ev:<report>:<fight>:kill:<kill_target_id>
    kill_target_id: str
    spans: int
    on_target_pct: float                 # raid damage on the kill target / raid damage to NPCs in the spans, 1 decimal
    off_target_by_npc: dict[str, int]    # NPC name -> raid damage, top 3
    failures: int
    failures_by_player: dict[str, int]   # player name -> failures, top 10
```

6.4: add `kill_targets: list[KillTargetStat] = []` to `PullDigest` (one per kill target in the view). The
`KILL TARGETS` section renders one line per target under its ref, for example
`heart_during_rage x2: 81.0% on target; off: Ula'tek 1.2M; Dastard 2, Moombly 1`. A pull with no DamageDone
data gets the anomaly `missing_data_type:DamageDone` and no section.

6.5: new ref kind `kill:<kill_target_id>`, which resolves to the `KillTargetStat` plus
`span_rows: list[{n, t_ms, end_ms, on_target_pct, failed_players}]`, so every number in the line verifies.

## web/mechanic-panel-gaps

### Refactor plan 6.5: the `mech` ref record

In the `mech:<id>` row's text, after the `cluster_rows` sentence add: "Then `failure_rows: list[MechanicFailure]`:
each failure that is no hit (cast, aura, aura-removal and stack rules), numbered from 1 in log order, with
`event_ref` (the `event:<seq>` ref of its own row), `t_ms`, `player` (the player charged, null when the rule charges
no one) and `target` (the friendly actor the row lands on). `query_mechanic` leaves them out." In "Resolved record
models", `MechanicRecord` gains `failure_rows: list[MechanicFailure]`.

### Web portal plan 4.2: API surface, timeline route

In the `GET /v1/reports/{code}/pulls/{fight}/timeline` row's Returns cell, replace the `failures` entry with
"`failures: {t_ms, mechanic_id, player, target, ref, failure, event_ref}[]`", and add: "`failure` is its number
among its mechanic's failures outside clusters, the same as its row in the `mech` record's `failure_rows`;
`event_ref` is its own log row's `event:` ref."

### Web portal plan 3.3 Interaction model

Replace the "Two-way linking" bullet's first sentence with: "Clicking a timeline marker selects its ref; a mechanic
marker also sets its cluster (`?c=`) or its failure outside clusters (`?f=`), and the mechanic card highlights that
row (outlining, for a cluster, the deaths inside its window) and offers to zoom the timeline to it. The card's
strip of the pull marks every cluster and failure outside clusters; pressing one focuses its row."

### Web portal plan 3.1: Views, pull investigation

In the timeline's death lane, add: "The deaths after the wipe cutoff (two or more) fold into one marker, a band over
their span and a "Wipe · N deaths" button that unfolds them into a bar each; selecting one of them opens it. Deaths
before the cutoff stay one bar each."

## encounter/npc-damage-taken

### Refactor plan 6.1: damage taken by NPCs (replaces the spike's "DamageDone fetch")

Add to the default fetch specs: "**DamageTaken** (Enemies), unfiltered, per pull: every hit by a player or pet on an
NPC, the same rows as DamageDone (Friendlies) for fewer points. Offline-optional, like enemy Buffs. Normalize keeps
every row as a `DamageTaken` event (friendly source, NPC target, the NPC's `hp_pct`) and takes the NPC's position
from each row. Kill targets (6.2) read these rows; there is no `absorbed` field on them." `FetchSpec.data_type`
needs no `DamageDone`. In 6.2's kill-target text, read "Only DamageDone rows count" as "Only `DamageTaken` rows on an
NPC target count".

## encounter/missing-defensives

### Refactor plan 6.1: death records

Add to `DeathRecord`: "`short_personals_ready: list[ReadyCooldown]`: as `personals_ready`, for personal defensives
with a base cooldown under 60 s. The digest text leaves them out." In the verify rules, add `short_personals_ready` to
the lists that support an availability claim.

### Refactor plan 6.2: window coverage

Add: "A raid defensive with no aura row on the pull is active for its registry duration from each cast."

## pull-story

### Web portal plan 4.2: API surface, new route

Add the row `GET /v1/reports/{code}/pulls/{fight}/story`, returning `PullStory`: "what ended the pull (`cause`, `sure`,
`sources`, `short`), a `verdict` and `detail`, up to five `steps`, what came `after`, and up to three `changes`. Every
sentence is `{parts: {text, kind, id, t_ms, value}[], refs}`. Computed per request, never stored."

## death-verdicts

### Web portal plan 4.2: API surface, new route

Add the row `GET /v1/reports/{code}/pulls/{fight}/deaths`, returning `PullDeaths`: "every death's `group` (before, in or
after the collapse), `verdict` (`avoidable`, `raid`, `survivable`, `check`, `none`, or null after the pull was decided)
and `reason`, with three checks behind it (`time`, `ready`, `hit`), their measured numbers, the `limits` they were judged
by and `counts`. Sentences are the story's. Computed per request, never stored."

## pull-mechanics

### Web portal plan 4.2: API surface, new route

Add the row `GET /v1/reports/{code}/pulls/{fight}/mechanics`, returning `PullMechanics`: "every mechanic's `group`
(`listed`, `under`, `clean`, `none_logged`, `unsettled`, `absent`, `no_rule`) and occurrences, each failure with the
`reason` it stands out or null; `counts` of those that do, those under the `limits` and those after the pull was decided;
`headline`, `summary` and `largest_under` in the story's sentences. Without an encounter file, `taken`: damage by
ability. Computed per request, never stored."

### Web portal plan 4.2: `BossMechanic`

Add `summary: list[Sentence]`: "how the mechanic went over the night's ready pulls, in the story's sentences".
