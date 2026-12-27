---
paths:
  - "tests/**"
---

# Tests

- Layout: `tests/unit/` (no network, no LLM), `tests/integration/` (real LLM backend: Ollama by default, Groq via `LLM_PROVIDER=groq`), `tests/eval/` (golden questions, Anthropic, run deliberately). Mirror the source path: `src/khadbot/encounter/digest.py` → `tests/unit/encounter/test_digest.py`.
- `asyncio_mode = "auto"`: write `async def test_...` without the asyncio marker.
- Shared fixtures go in `tests/conftest.py`; payload data in `tests/fixtures/`; reusable helpers in `tests/helpers/`.
- A store with several implementations is tested by one contract class in `tests/helpers/` (`tests/unit/storage/test_blob_contract.py` is the model); each implementation's test module supplies the fixtures. Hosted stores' in-memory stand-ins live in `tests/helpers/`, never in `src/`.
- HTTP: mock with `respx`. Never hit Raider.IO, WCL, or LLM APIs from a unit test.
- LLMs: patch `khadbot.llm_factory.get_llm` with a callable that accepts `(provider=None, *, role=None)`, so one test can script the analyst and conversation roles separately. Script `llm_fake.FakeChatModel` (the stack's fake provider) with `tests/helpers/fake_scripts.py`: `fake_model` records each call, `replay` plays one conversation turn by turn, and a script that answers from the prompt (`helpers/encounter/review_fakes.py`) serves parallel analyses.
- Config: call `reset_config()` after `monkeypatch.setenv` so `get_config()` re-reads the environment.
- Golden snapshots: compare against files under `tests/golden/`. Regenerate only with the explicit update option, and review the diff before committing it.
- Perf tests are marked `@pytest.mark.perf` and are skipped by default.
- Don't weaken or delete an assertion to make a test pass. If the expected behaviour changed, say so and update the test deliberately.
- New code ships with tests for the success path, each documented failure path, and the edge cases its design calls out.
- The gate runs unit tests in parallel (`-n auto`, pytest-xdist), so every test must be safe beside any other: write files under `tmp_path`, never a fixed path in the repo or data dir; bind no fixed port; keep timing assertions generous. Session-scoped fixtures run once per worker; for an expensive build every worker shares (the recorded fixtures' ingest, `real_events`), use `helpers.shared.shared_build` and copy out of its read-only result before writing. `--update-goldens` forces a serial run.
- Tests that need SYNTH01 ingested take `synth_ingested` (a copy of one shared ingest); use `synth_ingest_kwargs` only when the ingest itself is under test.
- While working, `mise run test:changed` runs the tests your changes affect. It finds data files through `scripts/dev/changed_tests.yaml`: a test that starts reading a data file is added to that file's rule. Before a commit, `mise run check` runs everything; the recorded-fixture tests skip in CI, so that local run is their only gate.
