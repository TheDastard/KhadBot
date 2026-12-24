# KhadBot decisions log

Each row is a decision still in force and the reason for it, in one table per subject. How the result works lives in
the reference docs: `docs/encounter/`, `docs/hosting/`, `docs/wcl/`, `docs/game-art.md`, the API contract
(`contracts/openapi.json`) and `.claude/rules/`. `.claude/rules/docs.md` says how to add or change a row.

| File | ID prefix | Covers |
|---|---|---|
| [repo.md](repo.md) | `REPO-` | CLI input, runtime, tooling, CI, layers, dependency groups, model roles and tools, the fake model, WCL replay, how tests run |
| [encounter.md](encounter.md) | `ENC-` | Ingest, the event store, annotation, cooldown registries, the digest, failure rules, phases, the analyst's output and cache keys |
| [game-data.md](game-data.md) | `DATA-` | SimC client data, published and extracted game data, game art and the Blizzard client |
| [hosting.md](hosting.md) | `HOST-` | Postgres, blob storage, the image, jobs and the worker, the WCL budget, sign-in and security, logs and error tracking |
| [web.md](web.md) | `WEB-` | The API's read routes, the web workspace, sign-in, and the Raids and opening-a-pull screens |
| [web-pull.md](web-pull.md) | `WEB-` | The pull pages: the rail, header, tabs, focus and detail window, and Summary, Deaths, Mechanics and Throughput |
| [web-timeline.md](web-timeline.md) | `WEB-` | The pull timeline: channels, markers, zoom, saved layouts and slices |
| [web-replay.md](web-replay.md) | `WEB-` | Positions, the Replay tab and the pop-up replay |

Each file numbers its own rows: put a new row in the file of its subject, numbered after that file's highest ID, so
work landing in different subjects never collides. The `web` files share one prefix and one numbering: number a new row
after the highest `WEB-` ID in any of them. `mise run lint:docs` rejects a reused ID or a wrong prefix. A new
subject file adds its prefix to `DECISION_PREFIXES` in `scripts/dev/check_docs.py`.

Sources: the [Encounter Review Refactor plan](https://claude.ai/artifact/Q45H17JuH5EXK8oz17CzQE), the
[hosted architecture](https://claude.ai/artifact/PGYBvboaxK93jt6fo6eU3B) and its
[work plan](https://claude.ai/artifact/KaomaNz2SSroTk45DSy9zv), the
[dashboard design canvas](https://claude.ai/artifact/GJLAo3qYdKq24Ro79bN7cr) and the
[dashboard work plan](https://claude.ai/artifact/9Ns4vbDzBAjpq3Fy96LVC7). Earlier hosted decisions not in these tables
are recorded in the hosted work plan's section 2.
