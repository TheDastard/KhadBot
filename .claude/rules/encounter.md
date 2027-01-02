---
paths:
  - "src/khadbot/encounter/**"
  - "config/encounters/**"
  - "config/registries/**"
  - "tests/**/encounter/**"
  - "tests/golden/**"
  - "tests/eval/**"
  - "scripts/data/record_wcl_fixture.py"
  - "docs/decisions/encounter.md"
---

# Encounter review

Contracts (models, file formats, refs, verify rules) are defined in section 6 of the design plan: https://claude.ai/artifact/Q45H17JuH5EXK8oz17CzQE. If you change a contract, update `docs/decisions/` in the same change and say so, so the plan can be updated too.

## Design

- No LLM router: the slash commands `/ingest`, `/digest`, `/pulls` and `/review` (`cli/commands/encounter.py`) run encounter review, and a plain CLI message is answered as `/review <question>` (`ask_command`).
- Event store: polars + parquet, one file per pull, behind the `EventStore` protocol. Analysis code depends on the protocol, never on polars I/O directly.
- Stores are arguments: the engine takes a `BlobStore`, an `EventStore` and a `FindingsStore` and never picks one or reads `KHADBOT_MODE`. `khadbot/wiring.py` builds them for the mode.
- Local mode keeps all runtime data under `KHADBOT_DATA_DIR`: blobs as files, findings in SQLite via stdlib `sqlite3`. Hosted mode keeps the blobs in an S3-compatible bucket and findings and read models in Postgres (`.claude/rules/hosted.md`).
- LLMs come from `llm_factory.get_llm(role="analyst")`, called through the module attribute. The `conversation` role is configurable, but no agent uses it.
- The analyst ends by calling a `submit_report` tool. Don't use `with_structured_output`.
- `prompt_version` hashes prompts, tool docstrings and argument schemas, and `VERIFY_RULES_VERSION`. `GRAPH_VERSION` is bumped by hand when analyst logic changes. Both feed the findings cache key.

## Invariants

- Counting, timing, tagging and arithmetic are deterministic Python. The LLM picks which queries to run and writes claims; it never computes numbers.
- Every finding carries evidence refs that resolve. Every number in a claim must match a resolved record.
- Analyst tools read only from the store. No agent gets a tool that calls WCL directly; ingest is a separate, explicit step.
- Times inside a pull are fight-relative milliseconds (`t_ms`). Report-absolute times appear only on `Pull.start_ms` / `end_ms`.
- Ingest is idempotent (`events_hash`) and resumable (raw page cache). Changing a filter refetches only that data type.
- Query tools return the capped `ToolResult` envelope; nothing returns unbounded rows.
- API keys never enter graph state, messages, checkpoints or traces.
- Unit tests make no network calls. Use the raw page cache fixtures and `respx`.

## Game data

- Spell IDs, mechanic tagging and cooldown values come from recorded fixtures or a human. Player spell IDs, cooldowns and durations may also come from game client data (`scripts/data/build_registries.py`), entered with `verified: false`. Unknown values are `null` with `verified: false`.
- Boss ability IDs and journal structure may be read from published client data (Wowhead, SimC's tables, a journal add-on's dump), entered with `verified: false` until logs confirm them. Full journal text may be kept under `KHADBOT_DATA_DIR` (`journal/` and the cached tables in `client/`) while drafting, never in git, and is deleted once the raid's files are drafted (DATA-9 in `docs/decisions/game-data.md`).
- Client data may also be read from the maintainer's own install (DATA-8), as the data scripts do through `scripts/data/client_data.py` (DATA-20).
- A new raid's files are drafted from PTR logs with the `draft-encounters` skill; the facts it relies on are in `docs/encounter/ptr-drafting.md`.
- The synthetic fixture uses fake spell IDs from 900001 upward and says so in its README.
- Don't copy curated tagging from Wipefest (AGPL-3.0) or WoWAnalyzer into encounter files.
- If a task needs data only a person can provide (real WCL fixtures, an authored encounter file, cooldown durations, golden-question labels, eval thresholds), stop and say what is missing. Don't fabricate it.

## Plan IDs

The plan's IDs (milestones, human tasks, spikes, decisions) are for conversation only. Keep them out of code, comments, docstrings and commit messages.
