# Replay fields

A mechanic's optional `replay` block says how the replay draws it: what a debuff leads to, how long it runs, the sizes
to draw and which cast is a frontal. Only the replay reads it. The models are in
`src/khadbot/encounter/config_files.py`.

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
      cone: {angle_deg: <degrees>, range_yd: <yards>, source: "<where from>"}
```

## Fields

| Field | Holds |
|---|---|
| `debuffs[].ability_id` | The ID the aura is applied under; one item per ID |
| `lasts_s` | The debuff's normal length in seconds, `no_fixed_length`, or a map of either by difficulty |
| `then.effect` | `drop`, `spread`, `stack`, `explode`, `scream`, `wave`, `launch` or `control` |
| `then.when` | `expiry`, `dispel` or both. It is not called `on`, which YAML reads as true |
| `then.label` | What happens, named while the debuff runs ("Drops cyst") |
| `then.mark` | What a `drop` leaves on the floor ("Cyst") |
| `radius` | `yd`: the circle around the carrier |
| `stack_limit` | `stacks`: the count a player can't hold, so 9 when a hit at 8 brings the outcome. `outcome`: `kills`, or `bursts` when it takes the stacks and hits the player, with that hit's ID, which any mechanic may list, as `burst_id`. One limit, or a map by difficulty |
| `tank_stacks` | Marks stacks to count on tanks; `label` defaults to the mechanic's name |
| `frontal` | `ability_id`, the cast to aim along the caster's facing, and an optional `cone` (`angle_deg`, `range_yd`). Without a `cone` only the aim line is drawn |
| `enemy_buffs[]` | A buff on an enemy to show: `ability_id`, `kind` (`shield`, `enrage` or `immunity`) and an optional `label` |

- **Length not set and length not fixed are different.** No `lasts_s` (or a difficulty the map leaves out) means not
  authored. `no_fixed_length` means the debuff runs until something ends it.
- **Sources.** `radius`, `stack_limit` and `cone` require a one-line `source`, and are `verified: false` until a person has
  checked them. A size with no source is left out.
- **Per difficulty**, use separate entries, as everywhere in the file. `lasts_s` and `stack_limit` also take a map, for an
  entry that differs between difficulties in nothing else.
- **Numbers a failure rule already holds are not written again.** A soak's head count is the `value` of
  `soak_count_lt`, and a tank stack limit the `value` of `debuff_stacks_gt`. A soak or stack with no such rule has no
  count or limit. Who belongs in a frontal comes from the rule too: `hits_on_non_target` and `hits_on_non_tank` mean
  the target, `soak_count_lt` the soakers, anything else nothing.
- **Dispellable** is the mechanic's `kind: dispel`.
- **Every `ability_id` of a debuff or frontal must be in the mechanic's `ability_ids`.** Never add an ID there just
  for the replay: it changes `encfile_hash`, which makes reviews stale, and can change the enemy casts ingest fetches.
  A debuff no mechanic lists has no replay fields.
- **An enemy buff's ID needn't be listed**, so a buff no rule judges can be shown without that cost: ingest fetches
  every enemy buff, the block is in no hash, and analysis tags rows by `ability_ids` alone. It can't be an ability
  another mechanic lists, and one mechanic per difficulty shows it.
- **Which enemy buffs are shown:** every ability of an `enemy_aura_applied` mechanic, and every `enemy_buffs` item. A
  judged one gets a `kind` only from an item naming it.
- `label` and `mark` are one line, at most 24 characters, and start with a capital.
- A bad value fails at load, naming the file and the mechanic.

## Hashes and reading

`encfile_hash` leaves `replay` out, as it does `fix` and `verified`, so editing it rebuilds no annotation, digest or
finding, and no digest or model prompt carries it. Records stay cached across such an edit, so read the fields from
`load_replay_view(encounter_id, difficulty)`, never from a pull's records. It returns one difficulty's `debuffs` and
`enemy_buffs` (by aura ability ID), `soaks` (by ability ID) and `frontals` (by cast ID), empty when no file covers the
difficulty. A
response that serves them keys its ETag on `replay_hash(view)`.
