# KhadBot decisions log

Each row is a decision still in force and the reason for it, in one table per subject. How the result works lives in
the reference docs: `docs/encounter/`, `docs/hosting/`, `docs/wcl/`, `docs/game-art.md`, the API contract
(`contracts/openapi.json`) and `.claude/rules/`. `.claude/rules/docs.md` says how to add or change a row.

| File | Covers |
|---|---|
| [repo.md](repo.md) | CLI input, runtime, tooling, CI, layers, dependency groups, model roles and tools, the fake model, WCL replay, how tests run |
| [encounter.md](encounter.md) | Ingest, the event store, annotation, cooldown registries, the digest, failure rules, phases, the analyst's output and cache keys |
| [game-data.md](game-data.md) | SimC client data, published and extracted game data, game art and the Blizzard client |
| [hosting.md](hosting.md) | Postgres, blob storage, the image, jobs and the worker, the WCL budget, sign-in and security, logs and error tracking |
| [web.md](web.md) | The API's read routes and the dashboard |

IDs are global: number a new row after the highest ID in any file (`mise run lint:docs` rejects a reused one), and put
it in the file of its subject.

Sources: the [Encounter Review Refactor plan](https://claude.ai/artifact/Q45H17JuH5EXK8oz17CzQE), the
[hosted architecture](https://claude.ai/artifact/PGYBvboaxK93jt6fo6eU3B) and its
[work plan](https://claude.ai/artifact/KaomaNz2SSroTk45DSy9zv), the
[dashboard design canvas](https://claude.ai/artifact/GJLAo3qYdKq24Ro79bN7cr) and the
[dashboard work plan](https://claude.ai/artifact/9Ns4vbDzBAjpq3Fy96LVC7). IDs missing from the tables (D37 to D50)
are recorded in the hosted work plan's section 2.
