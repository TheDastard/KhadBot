# Replay auras

Two event requests that only the replay reads: crowd-control debuffs on enemies and movement buffs on players. Their
rows never enter the events frame, so no hash, record, digest or analyst tool sees them (ENC-94).

## Requests

| Spec key | Request | Filter: the IDs in `config/registries/replay_auras.yaml` |
|---|---|---|
| `Debuffs-Enemies:control` | Debuffs, `hostilityType: Enemies` | `control` |
| `Buffs:movement` | Buffs, friendly | `movement`: each spell's `cast_ids` and `aura_ids` |

Both are batched across pulls like the other small specs: several pulls cost one stream each, one pull costs one
request each (measured: `../wcl/costs.md`, "Crowd control on enemies and ally movement buffs"). An empty ID list makes
no request.

## When they are fetched

| What loads the pull | The two requests |
|---|---|
| CLI ingest, or the dashboard loading a report or a pull | made with the rest, for each pull not loaded before |
| A live watch's ingests | left out; made once, batched, when the watch stops (ENC-95) |
| Nothing: the pull is already loaded | never made again by ingest, a watch or a process job |

A pull loads without a request that fails or is cut short: the manifest doesn't name it and the pull has no table.
Offline ingest, a metadata refresh and WCL replay (which has no recording of them) leave them out the same way. A
changed ID list reaches pulls loaded after the change; a pull with a manifest keeps the filter it was fetched with.

## At the end of a watch

A watch's ingest marks each pull it loads (`raw/<report>/<fight>/replay_pending`). When the watch stops because the
user stopped it, it went quiet, it reached its maximum length or its polls kept failing, it queues one ingest of
these requests alone (`IngestReport.replay_auras="only"`) for the fights it handed over, on the user's token and under
the point budget. That job tries each marked pull once and removes the mark, so a pull that keeps failing is not
retried. Until it runs, those pulls have no tables.

The pulls stay without tables when:

- the watch stops because the sign-in or the report is gone (WCL can't be asked as the user);
- the watch's polls stop running, so it never reaches a stop;
- the watch's ingest is still waiting for points when the watch stops, and runs after the job that adds the tables;
- the user stops the watch while a poll is handing a fight over;
- the job's requests fail.

## Adding them to loaded pulls

```
uv run python scripts/data/add_replay_auras.py --report <report code> --dry-run
uv run python scripts/data/add_replay_auras.py --report <report code> [--fights 3,4]
```

It lists the loaded pulls (stored, or fetched and waiting to be processed) that lack a table, prints a point estimate
and asks for a typed `yes`. It asks for the missing kinds only, whether or not a watch marked the pull, on the app's
token, outside the hosted point budget. It writes the tables and adds the requests to a pull's fetch manifest when it
has one. It does not normalize, so stored events, hashes and reviews stay as they are.

## Stored tables

`events/<report>/replay_auras/<kind>/<fight>.parquet`, `<kind>` `control` or `movement`, read with
`EventStore.replay_auras(pull_key, kind)`.

| Column | Meaning |
|---|---|
| `t_ms` | fight-relative milliseconds |
| `type` | WCL's event type (`applybuff`, `removedebuff`, ...) |
| `ability_id` | the aura's spell ID |
| `source_id`, `source_instance` | who applied it; a totem has its own actor, its instance telling two apart |
| `target_id`, `target_instance` | who it is on: players and pets in `movement`, enemies in `control` |

No table (`None`) means the pull was not asked for that kind: not recorded. A table with no rows means it was asked and
nothing happened.

## What the replay shows

Both are in the scene ([replay-scene.md](replay-scene.md)). The rows have no place in the events frame, so nothing from
them has an evidence ref.

- **`enemy_control`** is one span per enemy unit and aura, from its first row until nobody's is left on it: two players
  with the same aura on one add are one span, by the first. The unit's death ends it; one still on at the end has no
  `end_ms`. `effect` comes from the cooldown files and the replay's list, by ID and then by name. A pull without the
  table reports `not_recorded`.
- **`placed[].reached`** adds the movement buffs a `placed` entry names (`aura_ids`): Stampeding Roar and Wind Rush
  Totem. A pull without the table has null there, not an empty list.
- **A totem's buff names the totem**, and can come long after the cast (17.8 s in the recorded pull), so it belongs to
  its owner's latest cast before it. A player's own buff must come with the cast.
