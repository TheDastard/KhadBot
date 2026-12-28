# Cooldown registries

The player cooldowns encounter review tracks, and the generated data on what changes them. The models and loaders
are in `src/khadbot/encounter/config_files.py`.

| File | Written by | Holds |
|---|---|---|
| `config/registries/defensive_cooldowns.yaml`, `offensive_cooldowns.yaml`, `utility_cooldowns.yaml` | A person, from the review files of `scripts/data/build_registries.py` | Which spells are cooldowns, their target, base cooldown and duration; each file's header gives its rules |
| `config/registries/cooldown_builds.yaml` | `scripts/data/build_cooldown_builds.py`; never edited | For every spell in the three cooldown files: base cooldown and charges, who has it, and every talent, set bonus and class or spec spell that changes it |
| `config/registries/cooldown_specs.yaml` | The same script and data; never edited | For every raid and external defensive, the specs that can have it |
| `config/registries/spell_reach.yaml` | The same script and data; never edited | For the replay's spells and every raid and external defensive: radius, range and duration, and every talent, set bonus and class or spec spell that changes them |

Both scripts read SimulationCraft's generated game data tables, pinned to a SimC commit (DATA-2, DATA-11 in
[game-data.md](../decisions/game-data.md)); `src/khadbot/simc/fetch.py` downloads them into
`$KHADBOT_DATA_DIR/simc/<commit>/`.

`build_registries.py` proposes defensives from 60 s up; pass `--min-cooldown 15` to see the shorter ones.

## Short cooldowns

A defensive with a base `cooldown_s` under 60 (`CooldownEntry.short`: the mage barriers, Feint, Crimson Vial, Spell
Reflection, Frenzied Regeneration, Demoralizing Shout) is ready most of the time, so being ready says little. It is
kept apart wherever cooldowns are listed:

- a death lists it in `short_personals_ready`, not `personals_ready`;
- the digest leaves it out of its defensive section, its availability lines and its `cooldown_unverified` anomalies,
  and `cooldown_timeline` leaves out its casts;
- `PullRecords.cooldowns`, the dashboard's timeline and a death's active defensives treat it like any other.

The defensive file's header lists the spells left out and why.

## Cooldown builds

Regenerate after a cooldown file changes or to move to a newer SimC commit:

```
uv run python scripts/data/build_cooldown_builds.py --fetch <simc commit>
uv run python scripts/data/build_cooldown_builds.py --simc-dir $KHADBOT_DATA_DIR/simc/<commit>
```

Pass a commit, not a branch: the file's header and `simc_commit` name it. The script first checks every code in
`src/khadbot/simc/codes.py` against that commit's `engine/dbc/data_enums.hh` and stops on a mismatch. The loader
(`load_cooldown_builds`) fails fast when a spell is in no cooldown file or under another category.

### Format

```yaml
simc_commit: 920d7abf0b8f3ad9374e6cdcf6dcee674df866f0
wow_build: 12.1.7.71401
spells:                         # sorted by spell_id
- spell_id: 871
  name: Shield Wall             # the cooldown file's name
  category: defensive           # the cooldown file holding it
  class: Warrior
  cooldown_ms: 8000             # the spell's own cooldown
  charge_cooldown_ms: 180000    # 0 without a charge category
  charges: 1
  hasted: false                 # a class or spec spell makes the cooldown scale with haste; null: not in the data
  talents: [112156]             # node entries (CombatantInfo talentTree IDs) whose talent teaches the spell
  replaced_by: []               # node entries whose talent replaces it with another spell
  baseline_spec_ids: null       # specs with the spell without a talent; [] every spec; null none
  modifiers:
  - spell_id: 397103            # the source spell
    name: Defender's Aegis
    source: talent              # talent (node_entry, ranks when > 1), set (set_id, pieces) or baseline
    node_entry: 112174
    spec_ids: [73]              # specs the source is limited to; absent for every spec
    via: category               # family, label, category or description
    kind: charges
    value: 1
    proc: false
```

Values are before modifiers. A spell's time to get a use back is its charge cooldown when it has more than one
charge, else the longer of the two (`CooldownBuild.base_recovery_ms`). `cooldown_*` modifiers change
`cooldown_ms`; `charge_*` ones change `charge_cooldown_ms` and `charges`. Some talents carry both (Time
Manipulation), so each applies to its own field, never both to one. A few lengthen a cooldown (Retribution's Divine
Protection, +30 s), so `cooldown_ms` is not the longest every build has; cooldown availability reads the file with
that in mind ([analysis-rules.md](analysis-rules.md#cooldown-availability)).

| kind | value | From |
|---|---|---|
| `cooldown_flat_ms`, `cooldown_pct` | ms or percent, negative shortens | `A_ADD_FLAT_MODIFIER`, `A_ADD_PCT_MODIFIER` and their label forms on `P_COOLDOWN`; `A_MODIFY_CATEGORY_COOLDOWN` |
| `charges` | added charges | `A_MOD_MAX_CHARGES` |
| `charge_cooldown_flat_ms`, `charge_cooldown_pct` | ms or percent | `A_MOD_RECHARGE_TIME_CATEGORY`, `A_MOD_RECHARGE_TIME_PCT_CATEGORY` |
| `hasted` | none | `A_HASTED_COOLDOWN`, `A_MOD_COOLDOWN_BY_HASTE`, `A_HASTED_CATEGORY`, `A_HASTED_CATEGORY_REGEN` |
| `other` | none | dummy, script, trigger and cooldown-reset effects, recharge-rate auras, or a description match |

### How a modifier is found

`src/khadbot/simc/modifiers.py` takes, for the spell and each of its `cast_spell_ids`, every talent, set bonus and
class or spec spell of its class, and the spells each triggers (two levels deep). An effect touches the spell the
way SimC's `dbc_t` decides it (`engine/dbc/sc_const_data.cpp`):

- `family`: the effect's class flags share a bit with the spell's, within one class family;
- `label`: a label modifier's `misc_value_2` (or a label aura's `misc_value`) is one of the spell's labels;
- `category`: a category aura's or effect's `misc_value` is the spell's category.

Effects that touch the spell without changing its cooldown (a damage or duration modifier) are left out. Scripted
reductions touch nothing (Anger Management, Guardian Angel, Cold Snap), so a source with a dummy, script or
trigger effect that touches nothing, whose description (`spelltext_data.inc`) names the spell or holds a `$`
variable of its ID, adds one `other` modifier `via: description`. That match is wide on purpose: it only ever
makes a cooldown a prompt.

`proc: true` means the value can't be applied exactly: every `hasted` and `other` modifier, one from a spell the
source triggers, one from a source with a duration (a temporary buff), and one from a talent with more than one
rank, since the data gives one value whatever the rank.

At commit `920d7abf`: 173 spells, 704 modifiers, 181 static and 523 proc (495 by description); 44 spells have no
proc modifier.

## Cooldown specs

The dashboard's timeline reads `cooldown_specs.yaml` to tell which cooldown casts are healers' when a pull has no
stored builds (`api/caster_roles.py`, DATA-19). No record is built from it, so it is in no hash and regenerating it
leaves reviews current.

`spec_ids` lists the specs that have the spell or can take a talent for it: `[]` is every spec of the class, `null`
means the data doesn't say. Personal cooldowns are left out. The client data gives Celestial Conduit's logged ID to
Mistweavers alone, but logs show Windwalkers casting it too.

## Spell reach

The replay reads `spell_reach.yaml` for how big a placed spell was and how long it stood
([replay-placed.md](replay-placed.md#size-time-and-range)). Only the scene's ETag hashes it, so regenerating it leaves
reviews current. `load_spell_reach` fails when a `placed` entry of `replay_utility.yaml` is missing from it, or lists
other sizes (`radii_yd`) or times (`stands_s`) than the data and its talents give.

- `range_yd`, `duration_ms` and `radius_yd` are the base values, null when the data has none. A radius is the larger of
  the client's two, from the spell the description reads it from (`area_spell_id`), else the spell itself, else one it
  triggers; null when those state several.
- `modifiers` have the format above, with the kinds `radius_flat_yd`, `radius_pct`, `range_*`, and `duration_flat_ms`,
  `duration_pct`: spell modifiers on `P_RADIUS`, `P_RANGE` and `P_DURATION`. The radius ones are those that touch
  `area_spell_id`. `*_other` has no value: a modifier of 0, which the client fills in elsewhere, or a scripted source
  with a sentence that names the spell and the property.
- Flat changes apply before percentages. Two talents that no one spec can have are never combined.
- `spec_spells` lists the spells only some specs of a class have, for the classes with a placed spell that a spec's
  talent changes.

## Open questions

- A ranked talent's value at each rank: SimC's tables give one value and its class modules scale it case by case.
- `A_MOD_RECHARGE_TIME_CATEGORY_MASK` and its percent form pick spells by category type mask; how is not read, so
  they are not matched (one player source uses it: Swift Justice).
- `hasted` reads haste auras only; SimC's spell attributes have no hasted-cooldown flag.
