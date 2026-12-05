---
paths:
  - "src/khadbot/db/**"
  - "src/khadbot/jobs/**"
  - "src/khadbot/auth/**"
  - "src/khadbot/storage/**"
  - "src/khadbot/wcl/**"
  - "src/khadbot/wiring.py"
  - "src/khadbot/logging_setup.py"
  - "src/khadbot/error_reporting.py"
  - "deploy/**"
---

# Hosted mode

Hosted mode (`KHADBOT_MODE=hosted`) runs the same engine behind Postgres, an S3-compatible bucket and a job queue. Local mode must keep working with none of them.

## Secrets

- Secrets (WCL client secret, user and refresh tokens, database URLs, bucket credentials, encryption keys) never appear in code, logs, job payloads, LLM context, findings, test fixtures or error messages. Payloads carry a user ID, never a token. Tests use obviously fake values.
- Don't log request headers, token responses or connection strings. Log IDs.

## Logging

- Log an event with `extra=` using names from `logging_setup.EVENT_FIELDS`; the formatter drops any other name. A new field goes into the contract in the same change: `EVENT_FIELDS`, the table in `docs/hosting/operations.md` ("Logs") and `docs/hosting/observability.md`.
- IDs (`request_id`, `job_id`, `user_id`, `report_code`, `pull_key`) belong in `log_context()`, never in Loki labels: only `service`, `level` and `env` are labels (HOST-23), so the number of streams stays small.
- Never log GraphQL query variables, request or response headers, tokens or bodies; redaction is a backstop, not permission.

## Database

- Schema changes are new numbered SQL files in `src/khadbot/db/migrations/`, applied by `python main.py migrate`. Never edit an applied file: its checksum is recorded.
- SQL is plain, parameterised SQL through `psycopg`; no string-built queries and no ORM.
- Write operations that a job may repeat are idempotent.

## API

Route, access and contract rules are in `api.md`.

## Dependencies and layers

- Hosted libraries (`psycopg`, `psycopg_pool`, `boto3`, the queue and crypto libraries) live in the `hosted` group and are imported only on the hosted path that needs them. A missing group raises an error that names it (`errors.missing_group_message`).
- Only `khadbot/wiring.py` and the entry points read the mode. Code below them takes a store as an argument. The layer contract in `pyproject.toml` enforces the imports.
- Unit tests use no Postgres, S3 or Docker. Tests that need them live in `tests/integration/hosted/` under the `hosted` marker.
- Production code has one implementation per store, the Postgres one. Unit tests use the in-memory stand-ins in `tests/helpers/jobs/memory_backends.py` and `tests/helpers/auth/memory_store.py`; a store's rules are one contract class in `tests/helpers/` (`*_contract.py`) that the unit suite runs on the stand-in and `tests/integration/hosted/` on Postgres. A new store rule gets a contract test; where the two disagree, Postgres is right.

## Containers (`deploy/`)

- The image is built from the repository root with `deploy/Dockerfile`. `.dockerignore` excludes everything by default, so a new file reaches the image only through a `COPY` line and an allow entry; never add `.env`, `.khadbot_data*` or `.git`.
- No secret is baked into an image or written in a compose file. `deploy/stack.env` holds throwaway local values only (the local S3 store is SeaweedFS; production uses Cloudflare R2); real deployments set the same variable names on the platform.
- The stack never mounts `.khadbot_data`; hosted mode keeps its data in Postgres and the bucket. The image runs as a non-root user.
- `deploy/dev.env.example` is the native dev loop's counterpart of `stack.env` (`127.0.0.1` instead of container host names); the copy `deploy/dev.env` is gitignored and holds throwaway values and nothing else. Real WCL credentials stay in `.env`.
- The dev loop's `--reload` (`main.py api|worker --reload`) is for development only; never put it in the image or a compose command.
- A new environment variable goes in `.env.example`, in `docs/hosting/configuration.md` under its component, and in `stack.env` when the local stack needs it. `tests/unit/test_config_env.py` fails while `config.py` reads a name `.env.example` doesn't list, or an example lists one nothing reads; after a pull, the post-merge hook and `mise run env:check` name what your own `.env` lacks.
