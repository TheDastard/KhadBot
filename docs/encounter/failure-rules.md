# Failure rules

Every condition an encounter file can mark as a failure, and who each one is charged to. A mechanic takes at most
one rule, as `failure: {rule: <name>, ...}`; the names and parameters are validated by `FailureRule` and `Blame` in
`src/khadbot/encounter/config_files.py`, and `annotate/failures.py` applies them.

## How failures are recorded

- **Failure rows.** Annotation sets `is_failure` on the row that is the failure (a hit, an aura row, a cast) and
  `blamed_id` to the player charged, or null when no one is. `MechanicStat.failures_by_player` and
  `MechanicCluster.failed_players` count `blamed_id`, and an `event:` ref on a failure row adds `blamed` (a name).
- **Hits** are the mechanic's `damage` rows on friendly targets. Hits closer than the mechanic's
  `cluster_window_ms` (default 1,000) form one cluster, one occurrence of the mechanic. With
  `cluster_per_source: true` on the mechanic, each source NPC (actor and instance) clusters its own hits, so adds
  that hit together are one occurrence each (Nymrissa's Berserkers); clusters are numbered by first hit.
- **Once per cluster.** Rules marked "per player per cluster" judge each player at their first hit in a cluster,
  so later ticks of the same occurrence never add failures.
- **Phases.** `phases: [<phase id>, ...]`, allowed on any rule, keeps only the failures whose row (for occurrence
  rules, the occurrence's first hit) falls in one of those phases' spans; every other row is judged as before.
  Phase detection runs before the failure rules, and each ID must be a phase of the same difficulty.
- **Aura spans**, used by the aura rules: an aura is active from its apply (or a refresh or stack with nothing
  open) to the matching remove, both ends inclusive, or to the pull end. A remove with nothing open counts from the
  pull start when it is the first row of that aura on that player; a later one is a repeat (the log carries some
  removes twice) or an apply the log left out, and counts for nothing. `aura_removed_by` counts a removal carried
  twice at one time once.

## Damage taken

The player hit is charged.

| Rule | Params | A failure is |
|---|---|---|
| `any_hit` | none | Every hit |
| `hits_per_cluster_gt` | `value` | The hit that takes a player past `value` hits in one cluster: one failure per player per cluster |
| `hit_amount_gt` | `value` | Each hit above `value` before mitigation (`unmitigated`, else `amount + absorbed`) |

## Damage judged against auras

The player hit is charged; per player per cluster. `aura_ids` is required by both and rejected on every other rule.

| Rule | Params | A failure is |
|---|---|---|
| `hit_while_aura` | `aura_ids`, optional `grace_ms`, `min_age_ms` | A hit on a player carrying any listed aura (a debuffed player standing in the raid, a carrier who shouldn't be hit) |
| `hit_without_aura` | `aura_ids`, optional `grace_ms`, `min_age_ms` | A hit on a player carrying none of the listed auras (a bystander near a carrier, a player outside a protective zone) |

An aura counts at a hit from `min_age_ms` after its span opens to `grace_ms` after it closes (both default 0):

- `grace_ms` is for damage that follows the aura's end: without it the carrier reads as unprotected. Measured on
  the stored pulls (hits on players whose aura had ended at most 1.5 s before): Water Jet's tank hits land up to
  52 ms after the mark, Mythic Raging Crosswinds blasts up to 34 ms, Heroic Gloombomb up to 86 ms, and none
  between 100 and 1,500 ms, so 200 is safe.
- `min_age_ms` is for an aura the hit itself applies in the same millisecond: with `min_age_ms: 1` only an aura
  carried from before counts (Mutilate's gash: 827 of 828 Mythic first hits land with the soaker's own new gash,
  age 0).

## Damage on the wrong player

The player hit is charged; per player per cluster.

| Rule | Params | A failure is |
|---|---|---|
| `hits_on_non_tank` | `ms` | A hit from an NPC on anyone other than its aggro holder: the player behind the latest melee swing or taunt on that NPC instance in the `ms` before, from the Threat data. A hit while the NPC has no holder is a failure too |
| `hits_on_non_target` | `ms` (> 0) | A hit on anyone other than the friendly target of the latest completed enemy `cast` of one of the mechanic's own `ability_ids` in the `ms` up to the cluster's first hit |

- `hits_on_non_tank` judges the first hit because NPCs stop swinging while they cast, so later DoT ticks on the
  tank would read as failures. Instances matter because adds of one kind can share an actor ID.
- `hits_on_non_target` reads completed `cast` rows only: `begincast` rows carry no target. The completed cast keeps
  its target through a taunt during the cast, which `hits_on_non_tank` would follow. A cluster with no such cast is
  not judged. The cast's ID must be in the mechanic's `ability_ids`, which also puts it in the enemy Casts filter.

## Occurrences

One failure per cluster, on its first hit.

| Rule | Params | A failure is | Charged to |
|---|---|---|---|
| `soak_count_lt` | `value` | A cluster hitting fewer than `value` distinct players | No one, until raid-plan assignments exist |
| `per_cluster` | `blame` (required) | Every cluster: for mechanics that punish the raid for one player's mistake, or that are the whole raid's failure | The player the blame spec points at; no one if it finds nobody or is `by: nobody` |

`blame` is required on `per_cluster` and rejected on every other rule. It is looked up at the cluster's first hit:

| Blame spec | Charges |
|---|---|
| `{by: cast_target, ability_id, ms}` | The friendly target of the latest enemy cast of `ability_id` in the `ms` before. The cast names the boss's real target even when a taunt lands during it |
| `{by: aggro_holder, npc_game_id, ms}` | The player behind the NPC's latest melee swing or taunt in the `ms` before (none after the NPC's death). It matches by game ID, since a boss can have two actors with one name. This is the **last** holder with no quiet rule, because punishments for nobody being in melee happen after the NPC stops swinging |
| `{by: nearest_carrier, aura_ids, max_yd}` | The player carrying one of `aura_ids` (to 1,500 ms after its remove), alive, who stood nearest the occurrence's victim, at most `max_yd` away: the victim is its first player hit who carries none, else its first player hit (a carrier victim is charged at 0 yd). Positions as for `range`. Takes no other key |
| `{by: nobody}` | No one, and no blame context is recorded. It takes no other key |

`ms` defaults to 10,000. `reach_yd` (optional, `cast_target` and `aggro_holder`) is the NPC's swing reach: with it,
the blame context judges a living blamed player as in or beyond reach at the hit (from positions); without it, only
as alive. `nearest_carrier` records `alive` with the carrier's distance from the victim, `no_holder` when no carrier
stood within `max_yd`, and `no_position` when the victim or a carrier couldn't be placed and nobody qualified. With
a distance, the blamed player's sample it was measured from is kept too (`blame_x`, `blame_y`, `blame_map_id`), so
the pull timeline shows where the rule saw them.

## Hit range

`range` (optional) on any rule above that charges the player hit (`any_hit`, `hits_per_cluster_gt`,
`hit_amount_gt`, `hit_while_aura`, `hit_without_aura`, `hits_on_non_tank`, `hits_on_non_target`) limits the rule to
the hits whose player stood within, or beyond, a distance. The other hits are not judged at all: a rule that counts
hits or takes each player's first hit in a cluster counts and takes only the hits in range.

| Key | Meaning |
|---|---|
| `npc_game_id` | Measure from this NPC (game ID): the hit's own source unit when it is one, else the nearest of its units |
| `aura_ids` | Measure from the nearest other player carrying one of these auras: to 1,500 ms after its remove, or on an aura rule within its `grace_ms` and `min_age_ms` when set |
| `within_yd` / `beyond_yd` | Count the hits at most / more than this far away. Exactly one is required |
| `npc_max_age_ms` | With `npc_game_id`, the oldest NPC sample used; unset, any age (bosses stand on fixed spots) |

- **Placement.** The player hit is placed by their latest sample at most 1,000 ms old (a hit row usually carries
  the player's own position). Each NPC unit or carrier counts by its latest sample, and only when that sample is on
  the player's map. A hit with no usable sample on either side is `unplaced` and not judged; annotation records
  `range_state`, `range_dist_yd` and the hit player's sample (`range_x`, `range_y`, `range_map_id`,
  `range_pos_age_ms`) on every hit of the mechanic, and the digest raises `unplaced_hits:<mechanic>`.
- **Moving adds** are sampled only on their own swings and casts, so their latest sample can be many seconds old
  (`analysis-rules.md`, positions): set `npc_max_age_ms` for an NPC that moves, or expect `unplaced` hits.
- **With `phases`**, the range picks the hits first and `phases` then keeps the failures inside its phases.

## Auras and debuffs

These judge aura rows, not hits, so their failures belong to no cluster.

| Rule | Params | A failure is | Charged to |
|---|---|---|---|
| `aura_applied` | none | Each application of the mechanic's aura (`applydebuff` or `applybuff`) on a player | The player |
| `debuff_duration_gt` | `ms` | A debuff application kept longer than `ms` (or still open at the pull end past `ms`); the apply row is the failure | The player |
| `debuff_stacks_gt` | `value` (>= 0) | The mechanic's friendly stack rows above `value`, grouped by `cluster_window_ms`: one failure per occurrence, on its first row | No one, since the stacks come from enemies left alive |
| `debuff_duration_lt` | `ms` (> 0) | A debuff removed less than `ms` after its apply; the remove row is the failure. One still open at the pull end is not judged | The player; no one when the removal is within 200 ms of the player's death |
| `aura_applied_within` | `ms` (> 0) | An application (apply or stack row; refreshes don't count) of the mechanic's aura on a player less than `ms` after its latest application on a different player; same-millisecond rows go by log order | The later player |
| `enemy_aura_applied` | optional `ms` (> 0) | Each application of the mechanic's aura on an enemy (an enrage, a shield, an empowered add), from the enemy Buffs data, on its `applybuff` row. Each NPC instance counts on its own; stack and refresh rows, and an apply while the aura is already on (WCL logs a two-stack shield as two applies), don't count. With `ms`, only an application kept longer than `ms` (or still on at the pull end past `ms`): a shield not broken in time | No one: the raid failed to prevent it |
| `aura_removed_by` | `ability_ids`, optional `followed_by_ids`, `on_death` | A removal of the mechanic's aura from a player when one of `ability_ids` hit or landed on that player within 200 ms of it | The player; with `on_death`, a removal within 200 ms of the player's death also counts, charged to no one |

`debuff_duration_lt` is for debuffs that must run their course, such as one that bursts on the raid when it ends
early. A removal at the carrier's death still counts, since the early end has the same effect, but the death is
the carrier's failure elsewhere, so it is charged to no one. `aura_applied_within` is for auras each player
takes in turn, such as orb soaks that each hit the raid.

`aura_removed_by` is for shells and shields the raid must not break. `ability_ids` may be other mechanics' IDs. With
`followed_by_ids`, one of those auras must also open on any player within 200 ms after the removal, confirming
the break. `ability_ids`, `followed_by_ids` and `on_death` are allowed on this rule only.

## Casts

| Rule | Params | A failure is | Charged to |
|---|---|---|---|
| `not_interrupted` | none | An enemy `cast` of the mechanic with no interrupt of that caster (actor and instance) in the 100 ms up to the cast | No one, until raid-plan assignments exist |
| `cast_completed` | none | Every enemy `cast` of the mechanic | No one |

Use `not_interrupted` for casts players can interrupt and `cast_completed` for casts that can't be, where
finishing is the failure (a totem or add left alive, an egg that hatches). An interrupt row names the NPC it
stopped, so a kick on one add never excuses another add's completed cast of the same ability.

## Not expressible yet

Open requests from authored files are in `docs/encounter/follow-ups/`, under each encounter. The recurring ones:
aura-application versions of `hits_on_non_target` (a stun that deals no damage). Position rules can't yet judge an occurrence other than a cluster of hits (a burst of
debuff applications such as a Venom Rupture chain), nor exempt the first tick of a growing zone.
