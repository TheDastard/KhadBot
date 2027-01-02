# Replay fields

A mechanic's optional `replay` block says how the replay draws it: what a debuff leads to, how long it runs, the sizes
to draw and which cast is a frontal. Only the replay reads it. The models are in
`src/khadbot/encounter/config_files/replay_fields.py`.

```yaml
- id: example_wave
  difficulties: [heroic, normal]
  ability_ids: [<cast ID>, <debuff ID>, <hit ID>]
  replay:
    debuffs:                                  # one item per aura ability ID
      - ability_id: <debuff ID>
        lasts_s: {heroic: 8, normal: 6}       # or one number for every difficulty of the entry
        then: {effect: wave, when: [expiry], label: Waves}
        radius: {yd: 4.5, source: "this entry's description"}

- id: example_frontal
  ability_ids: [<cast ID>, <hit ID>]
  replay:
    frontal:
      ability_id: <cast ID>                   # the cast to aim
      aim: facing                             # what tells its direction
      turns: follows                          # or locks; left out while unknown
      cone: {angle_deg: <degrees>, range_yd: <yards>, source: "<where from>"}
```

## Fields

| Field | Holds |
|---|---|
| `debuffs[].ability_id` | The ID the aura is applied under; one item per ID |
| `lasts_s` | The debuff's normal length in seconds, `no_fixed_length`, or a map of either by difficulty |
| `dispellable` | Whether a dispel can take it off. Left out, it can when the mechanic is `kind: dispel` |
| `then.effect` | `drop`, `spread`, `stack`, `explode`, `scream`, `wave`, `launch` or `control` |
| `then.when` | `expiry`, `dispel` or both. It is not called `on`, which YAML reads as true |
| `then.label` | What happens, named while the debuff runs ("Drops cyst") |
| `then.mark` | What a `drop` leaves on the floor ("Cyst") |
| `radius` | `yd`: the circle around the carrier |
| `stack_limit` | `stacks`: the count a player can't hold, so 9 when a hit at 8 brings the outcome. `outcome`: `kills`, or `bursts` when it takes the stacks and hits the player, with that hit's ID, which any mechanic may list, as `burst_id`. One limit, or a map by difficulty |
| `merge` | A debuff two players clear by meeting: `total`, the exact sum they must make; `starts`, the counts a player can begin with; `tick_id`, its damage's ID, needed when there is more than one start. Needs `lasts_s` in seconds |
| `worsens` | Ability IDs, of any mechanic, whose hits do more to a player who has the debuff |
| `tank_stacks` | Marks stacks to count on tanks; `label` defaults to the mechanic's name |
| `was` | What a hotfix replaced: a list of `before` (a day) with the `lasts_s`, `radius` or `stack_limit` of pulls from before it |
| `frontal.ability_id` | The cast of a frontal |
| `frontal.aim` | What tells its direction: `facing`, `cast_target`, `melee_target` or `marked_by: <debuff ID>`. Without one the replay gives it none |
| `frontal.turns` | `locks` (fixed when the cast starts) or `follows` (turns with its target until the finish). Left out while nobody has measured it |
| `frontal.cone` | `angle_deg` and `range_yd`. Without it only the aim line is drawn |
| `soak.ability_id` | The row each soaker gets: the hit, or with `taken_as: debuff` the debuff an orb leaves on them |
| `soak.shared` | One landing hits everyone in it. Always so with a `soak_count_lt` rule; otherwise each row is one player's own orb |
| `soak.missed` | The mechanic whose raid-wide hit follows each orb or landing nobody soaked |
| `soak.max_players` | The most players one shared landing should hit |
| `enemy_buffs[]` | A buff on an enemy to show: `ability_id`, `kind` (`shield`, `enrage` or `immunity`) and an optional `label` |

- **`max_players` is only for a landing that hits each extra player in full, and only when landings can be told apart.**
  Leave it out when orbs can land together, since two orbs taken in one moment look like one taken twice. A soak the raid
  splits has no maximum.
- **`worsens` names direct hits, not the debuff's own ticks**, and only when taking them with the debuff is a mistake.
  Leave it out on a difficulty where the raid takes them that way by plan, or where the debuff adds no damage. Hits that
  build stacks by plan need a `debuff_stacks_gt` rule to say how many are fine; without one, every hit
  after the first counts.
- **`aim` and `turns` are measured**, never taken from a description: [replay-aims.md](replay-aims.md) says how, and
  `scripts/data/measure_aims.py --frontal` tries a value before it is written.
- **Length not set and length not fixed are different.** No `lasts_s` (or a difficulty the map leaves out) means not
  authored. `no_fixed_length` means the debuff runs until something ends it.
- **Sources.** `radius`, `stack_limit` and `cone` require a one-line `source`, and are `verified: false` until a person has
  checked them. A size with no source is left out.
- **Per difficulty**, use separate entries, as everywhere in the file. `lasts_s` and `stack_limit` also take a map, for an
  entry that differs between difficulties in nothing else.
- **Numbers a failure rule already holds are not written again.** A soak's head count is the `value` of
  `soak_count_lt`, and a tank stack limit (or the stacks `worsens` allows) the `value` of `debuff_stacks_gt`. A soak or
  stack with no such rule has no count or limit. Who belongs in a frontal comes from the rule too: `hits_on_non_target`
  and `hits_on_non_tank` mean the target, `soak_count_lt` the soakers, anything else nothing.
- **Dispellable** is the mechanic's `kind: dispel`, for every debuff it lists. Set `dispellable: false` on one a dispel
  doesn't take off, such as the pull before the damage over time, or the replay asks for a dispel nobody can give and
  then says it wasn't dispelled. `scripts/data/measure_debuffs.py` prints how many of each were dispelled.
- **Every `ability_id` of a debuff or frontal, and a `marked_by`, must be in the mechanic's `ability_ids`.** Never add an ID there just
  for the replay: it changes `encfile_hash`, which makes reviews stale, and can change the enemy casts ingest fetches.
  A debuff no mechanic lists has no replay fields.
- **An enemy buff's ID needn't be listed**, so a buff no rule judges can be shown without that cost: ingest fetches
  every enemy buff, the block is in no hash, and analysis tags rows by `ability_ids` alone. It can't be an ability
  another mechanic lists, and one mechanic per difficulty shows it.
- **Which enemy buffs are shown:** every ability of an `enemy_aura_applied` mechanic, and every `enemy_buffs` item. A
  judged one gets a `kind` only from an item naming it.
- `label` and `mark` are one line, at most 24 characters, and start with a capital.
- A bad value fails at load, naming the file and the mechanic.

## Values a hotfix changed

```yaml
- ability_id: <debuff ID>
  lasts_s: 12                                 # now
  was:                                        # earliest first
    - {before: 2026-09-01, lasts_s: 16}
```

- **The other fields hold what the game does now**, and `was` what it did on pulls from before a day, so an old pull is
  shown as it was played. With several items the earliest that is still ahead of the pull wins, field by field.
- **A field an item leaves out was the same then**, as is a difficulty a map leaves out. `null` means the
  older value isn't known, and shows nothing.
- **The day is the one official notes use** ([Midnight Season 2's](midnight-season-2.md#hotfixes)), read on
  California's clock (`pull_day`). A
  region patched a day later is a day out.
- The scene route takes the day from the report's start, in its cached metadata or else the read models. With neither,
  the pull gets the values of now. Nothing stored changes, and the ETag covers the values served.
- The `lasts_s` of a `merge` can't have an older value: that section reads the file itself.

## Hashes and reading

The scene's soaks, merges and vulnerable hits read `soak`, `merge` and `worsens` from the encounter file itself
([replay-scene.md](replay-scene.md)).

`encfile_hash` leaves `replay` out, as it does `fix` and `verified`, so editing it rebuilds no annotation, digest or
finding, and no digest or model prompt carries it. Records stay cached across such an edit, so read the fields from
`load_replay_view(encounter_id, difficulty, day=...)`, never from a pull's records. It returns one difficulty's `debuffs` and
`enemy_buffs` (by aura ability ID), `soaks` (by ability ID) and `frontals` (by cast ID), empty when no file covers the
difficulty. A
response that serves them keys its ETag on `replay_hash(view)`.
