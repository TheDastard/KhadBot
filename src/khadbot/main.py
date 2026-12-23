"""
main.py

Entry point for KhadBot. Dispatches to a subcommand; ``cli`` (the interactive
REPL) is the default.

Run: python main.py [cli | ingest <code> | digest <code> <fight> | api [--host H --port P] [--reload] | migrate | worker [--check | --list] [--reload] | backfill --encounter ID | usage --since DATE [--by user|guild|kind] | test-session [--user NAME]]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

from khadbot.errors import ConfigurationError, missing_group_message

API_HOST = "0.0.0.0"  # the container binds every interface; the published port decides who can reach it
PACKAGE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = PACKAGE_DIR.parents[1] / "config"  # the authored encounter files and registries, next to src/
RELOAD_DEBOUNCE_MS = 500
LOCAL_COMMANDS = {"cli", "ingest", "digest", "test-session"}  # every command the hosted logging skips
LOCAL_LOG_LEVEL = "WARNING"
TEST_SESSION_MAX_HOURS = 168  # auth.dev_sessions.MAX_TTL, which this module can't import before the hosted group loads

# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------


def _run_cli() -> None:
    from khadbot.cli import run_cli
    from khadbot.cli.commands.encounter import COMMANDS, ask_command

    asyncio.run(run_cli(COMMANDS, ask=ask_command))


def _run_ingest(code: str, fights: str | None, offline: bool, refresh_meta: bool = False) -> None:
    from rich.console import Console
    from rich.markdown import Markdown

    from khadbot.cli.commands.encounter import format_ingest_result, ingest_and_process, parse_fights
    from khadbot.jobs import IngestReport, JobContext, LineProgress

    console = Console()
    spec = IngestReport(code=code, fights=parse_fights(fights), offline=offline, refresh_meta=refresh_meta)
    result = asyncio.run(
        ingest_and_process(spec, JobContext(), LineProgress(lambda line: console.print(f"[dim]{line}[/dim]")))
    )
    console.print(Markdown(format_ingest_result(result)))
    if result.failed:
        sys.exit(1)


def _run_digest(code: str, fight: int, as_json: bool, unregistered: bool) -> None:
    from rich.console import Console
    from rich.markdown import Markdown

    from khadbot.cli.commands.encounter import format_unregistered, pull_digest
    from khadbot.encounter.digest import render_digest

    pull_key = f"{code}:{fight}"
    try:
        d = asyncio.run(pull_digest(pull_key, unregistered=unregistered))
    except KeyError as exc:
        sys.exit(str(exc.args[0]))
    if unregistered:
        Console().print(Markdown(format_unregistered(pull_key, d.unregistered, d.friendly_damage.unclassified)))
    elif as_json:
        print(d.model_dump_json(indent=2))
    else:
        print(render_digest(d))


def _run_api(host: str, port: int) -> None:
    try:
        import uvicorn

        from khadbot import wiring
        from khadbot.api import create_app
        from khadbot.config import DatabaseConfig
    except ImportError as exc:
        sys.exit(missing_group_message("api", "api") + f"\n({exc})")

    # The API is the hosted stack's: sign-in, report access checks, the ingest routes on the job queue, and findings
    # and read models from Postgres, all from the composition root. Local mode is the CLI only.
    if not DatabaseConfig().hosted:
        sys.exit("The API serves the hosted stack: set KHADBOT_MODE=hosted and DATABASE_URL (and the S3 settings).")
    try:
        from khadbot.api.deps import SqlReportDirectory
        from khadbot.api.night import SqlSource
        from khadbot.db import get_pool
        from khadbot.jobs.budget_store import build_budget_manager
        from khadbot.jobs.queue import build_queue
    except ImportError as exc:
        sys.exit(missing_group_message("hosted", "api") + f"\n({exc})")
    try:
        pool = get_pool()
        auth = wiring.auth_service()
        if auth is None:  # hosted mode always builds one; this tells mypy
            sys.exit("The API needs the sign-in service, which hosted mode builds.")
        # Lookups, searches and uncached access checks reserve from the budget; a cancelled waiting ingest leaves
        # its line through the queue.
        budget = build_budget_manager(pool)
        app = create_app(
            findings=wiring.findings_store(),
            read_source=SqlSource(pool),
            auth=auth,
            jobs=build_queue(pool=pool, budget=budget),  # the API only queues and cancels; workers run the jobs
            reports=SqlReportDirectory(pool, auth.access.stands),
            budget=budget,
        )
    except (ConfigurationError, OSError, ValueError) as exc:
        sys.exit(str(exc))
    if sys.platform == "win32":
        # psycopg's async connections (the job event stream, the queue) need the selector event loop, which Windows
        # does not use by default.
        server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_config=None, access_log=False))
        asyncio.run(server.serve(), loop_factory=asyncio.SelectorEventLoop)
    else:
        # uvicorn logs through the root handler (JSON, redacted); api/request_log.py writes the access line
        uvicorn.run(app, host=host, port=port, log_config=None, access_log=False)


def _run_migrate() -> None:
    try:
        from khadbot.db import migrate, open_pool
    except ImportError as exc:
        sys.exit(missing_group_message("hosted", "migrate") + f"\n({exc})")

    try:
        pool = open_pool()
    except OSError as exc:
        sys.exit(str(exc))
    try:
        applied = migrate(pool)
    finally:
        pool.close()
    print("Applied: " + ", ".join(applied) if applied else "Database schema is up to date.")


def _run_test_session(
    user: str, reports: list[str], hours: float, storage_state: str | None, domain: str, quiet: bool
) -> None:
    """Start a session for a named test user (hosted stack, development only) and hand the cookie to the caller."""
    from khadbot.config import AuthConfig, DatabaseConfig, DevSessionsConfig

    dev = DevSessionsConfig()
    try:
        from khadbot.auth.dev_sessions import require_enabled

        require_enabled(dev)  # before anything is opened: a disabled gate must cost nothing
    except ConfigurationError as exc:
        sys.exit(str(exc))
    if not DatabaseConfig().hosted:
        sys.exit("Test sessions belong to the hosted stack: set KHADBOT_MODE=hosted and DATABASE_URL.")
    try:
        from datetime import timedelta

        from khadbot.auth.dev_sessions import issue_session
        from khadbot.auth.dev_sessions import storage_state as storage_state_document
        from khadbot.auth.pg import PostgresAuthStore
        from khadbot.auth.routes import SESSION_COOKIE
        from khadbot.db import close_pool, get_pool
    except ImportError as exc:
        sys.exit(missing_group_message("hosted", "test-session") + f"\n({exc})")
    try:
        issued = asyncio.run(
            issue_session(PostgresAuthStore(get_pool()), dev, user, reports=reports, ttl=timedelta(hours=hours)),
            loop_factory=asyncio.SelectorEventLoop,
        )
    except (ConfigurationError, OSError, ValueError) as exc:
        sys.exit(str(exc))
    finally:
        close_pool()  # an open pool's threads would otherwise fail at interpreter shutdown
    if storage_state:
        import json
        import os

        document = storage_state_document(
            issued.cookie,
            domain=domain,
            secure=AuthConfig().cookie_secure,
            expires_at=issued.expires_at,
            cookie_name=SESSION_COOKIE,
        )
        # The file holds a live session cookie: owner-only where the platform has permissions.
        fd = os.open(storage_state, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=2)
        where = f"storage state written to {storage_state}"
    else:
        print(issued.cookie)  # stdout carries the cookie value and nothing else, so `$(...)` captures it
        where = f"cookie printed on stdout (name: {SESSION_COOKIE})"
    if not quiet:
        marked = f", {len(issued.readable)} reports readable" if issued.readable else ""
        print(
            f"test user {issued.user.name!r} (id {issued.user.id}, wcl id {issued.user.wcl_user_id}){marked}; "
            f"session until {issued.expires_at:%Y-%m-%d %H:%M} UTC; {where}",
            file=sys.stderr,
        )


def _load_env_file() -> None:
    """Load ``.env`` into the environment: the one place the app does it, for every command, before anything reads a
    setting. Library modules never load it themselves; they read the environment through ``config``.

    ``find_dotenv`` walks up from this file, which from a worktree reaches the main checkout's ``.env``. Variables
    already set in the real environment win. A container has no ``.env`` (``.dockerignore``), so there it does nothing.
    """
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv())


def _configure_local_logging(command: str) -> None:
    """Logging for the commands run from a terminal: plain text, redacted like the hosted lines.

    They write to stderr at WARNING, so a library's warnings are redacted and stdout keeps only the command's own
    output (Rich, ``digest --json``, a session cookie). ``KHADBOT_LOG_FORMAT`` and ``KHADBOT_LOG_LEVEL`` override
    these defaults when set.
    """
    import dataclasses
    import os

    from khadbot.config import LoggingConfig
    from khadbot.logging_setup import configure_logging

    config = LoggingConfig()
    if not os.getenv("KHADBOT_LOG_FORMAT", "").strip():
        config = dataclasses.replace(config, log_format="text")
    if not os.getenv("KHADBOT_LOG_LEVEL", "").strip():
        config = dataclasses.replace(config, log_level=LOCAL_LOG_LEVEL)
    configure_logging(config, service=command, stream=sys.stderr)


def _log_development_switches() -> None:
    """Say in the log, at API and worker start, which development switches are on (they never are in production)."""
    import logging

    from khadbot.config import DevSessionsConfig

    if DevSessionsConfig().enabled:
        logging.getLogger("khadbot.main").warning(
            "Development switch ON: KHADBOT_TEST_SESSIONS (test sessions can be issued). Never set this in production."
        )
    from khadbot import llm_factory
    from khadbot.config import get_config

    if roles := llm_factory.fake_provider_roles():
        logging.getLogger("khadbot.main").warning(
            "Development switch ON: the fake model provider answers for %s (script %r). No real model is called. "
            "Never set this in production.",
            ", ".join(roles),
            get_config().llm.fake_script,
        )


def _warn_if_prices_stale() -> None:
    """Say in the log, at API and worker start, when the model price table is due a check against the pricing page."""
    import logging

    from khadbot.jobs.model_prices import stale_price_warning

    try:
        warning = stale_price_warning()
    except ConfigurationError as exc:
        logging.getLogger("khadbot.main").warning("Could not read the model price table: %s", exc)
        return
    if warning:
        logging.getLogger("khadbot.main").warning(warning)


def _run_worker_check() -> None:
    """The container health check: needs no database, only the liveness file a running worker keeps fresh."""
    from khadbot.jobs.health import check_alive

    if not check_alive():
        sys.exit("The worker is not alive: its health file is missing or stale.")


def _run_worker_list() -> None:
    """Print every worker's heartbeat row, from every machine, with how long ago it was seen."""
    from khadbot.config import DatabaseConfig, LoggingConfig

    if not DatabaseConfig().hosted:
        sys.exit("Worker heartbeats are in the hosted database: set KHADBOT_MODE=hosted and DATABASE_URL.")
    try:
        from datetime import UTC, datetime

        from khadbot.db import PostgresWorkerStore, get_pool
        from khadbot.jobs.health import format_workers, list_workers
    except ImportError as exc:
        sys.exit(missing_group_message("hosted", "worker --list") + f"\n({exc})")
    try:
        rows = list_workers(PostgresWorkerStore(get_pool()))
    except (ConfigurationError, OSError) as exc:
        sys.exit(str(exc))
    print(format_workers(rows, datetime.now(UTC), LoggingConfig().worker_stale_s))


def _run_worker(queues: str | None, concurrency: int | None) -> None:
    from khadbot.config import DatabaseConfig

    if not DatabaseConfig().hosted:
        sys.exit("The worker runs hosted jobs: set KHADBOT_MODE=hosted and DATABASE_URL (and the S3 settings).")
    try:
        from khadbot.jobs.queue import WorkerStoppedError, serve_worker
    except ImportError as exc:
        sys.exit(missing_group_message("hosted", "worker") + f"\n({exc})")

    names = [q.strip() for q in queues.split(",") if q.strip()] if queues else None
    try:
        # psycopg's async connections need the selector event loop, which Windows does not use by default.
        asyncio.run(serve_worker(names, concurrency), loop_factory=asyncio.SelectorEventLoop)
    except (WorkerStoppedError, ConfigurationError, OSError) as exc:  # exit 1, so the stack restarts a stopped worker
        sys.exit(str(exc))


def _run_backfill(encounter: int, difficulty: int | None, since: str | None, dry_run: bool) -> None:
    from khadbot import wiring
    from khadbot.config import DatabaseConfig

    if not DatabaseConfig().hosted:
        sys.exit("Backfill queues hosted jobs: set KHADBOT_MODE=hosted and DATABASE_URL (and the S3 settings).")
    try:
        from khadbot.jobs.backfill import parse_since, run_backfill
        from khadbot.jobs.queue import build_queue
    except ImportError as exc:
        sys.exit(missing_group_message("hosted", "backfill") + f"\n({exc})")
    try:
        since_ms = parse_since(since) if since else None
    except ValueError:
        sys.exit(f"--since must be a date such as 2026-10-01, not {since!r}")

    async def run() -> None:
        index = wiring.read_model_index()
        assert index is not None  # hosted, checked above
        queue = build_queue()
        async with queue.open():
            result = await run_backfill(
                queue, index, encounter_id=encounter, difficulty=difficulty, since_ms=since_ms, dry_run=dry_run
            )
        if dry_run:
            print(f"{len(result.matched)} pulls match; nothing queued (dry run).")
        else:
            print(
                f"{len(result.matched)} pulls match: {len(result.enqueued)} queued, "
                f"{len(result.already_queued)} already queued. No WCL points are spent."
            )
            print(f"Request ID: {result.request_id}")

    try:
        # psycopg's async connections need the selector event loop, which Windows does not use by default.
        asyncio.run(run(), loop_factory=asyncio.SelectorEventLoop)
    except (ConfigurationError, OSError) as exc:
        sys.exit(str(exc))


def _run_usage(since: str, by: str) -> None:
    from khadbot.config import DatabaseConfig

    if not DatabaseConfig().hosted:
        sys.exit("The usage ledger is in the hosted database: set KHADBOT_MODE=hosted and DATABASE_URL.")
    try:
        from datetime import UTC, datetime

        from khadbot.db import get_pool
        from khadbot.jobs.usage import GroupBy, PostgresUsageLedger, format_usage_report
    except ImportError as exc:
        sys.exit(missing_group_message("hosted", "usage") + f"\n({exc})")
    try:
        start = datetime.fromisoformat(since)
    except ValueError:
        sys.exit(f"--since must be a date such as 2026-10-01, not {since!r}")
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    group: GroupBy = by  # type: ignore[assignment]  # argparse restricts it to the choices
    try:
        totals = PostgresUsageLedger(get_pool()).totals(start, group)
    except (ConfigurationError, OSError) as exc:
        sys.exit(str(exc))
    print(format_usage_report(totals, group, start))
    from khadbot.jobs.model_prices import stale_price_warning

    if warning := stale_price_warning():
        print(f"\n{warning}")


def _run_rotate_token_keys() -> None:
    """Re-encrypt every stored WCL token under the newest key in ``KHADBOT_TOKEN_KEYS``, so older keys can be removed."""
    from khadbot.config import DatabaseConfig

    if not DatabaseConfig().hosted:
        sys.exit("Stored WCL tokens are in the hosted database: set KHADBOT_MODE=hosted and DATABASE_URL.")
    try:
        from khadbot import wiring
        from khadbot.db import close_pool
    except ImportError as exc:
        sys.exit(missing_group_message("hosted", "rotate-token-keys") + f"\n({exc})")
    try:
        service = wiring.auth_service()
        if service is None:
            sys.exit("Hosted sign-in is not configured: nothing to rotate.")
        count = asyncio.run(service.tokens.rotate_keys())
    except (ConfigurationError, OSError) as exc:
        sys.exit(str(exc))
    finally:
        close_pool()  # an open pool's threads would otherwise fail at interpreter shutdown
    print(f"Re-encrypted the stored tokens of {count} user(s) under the newest key. Older keys can now be removed.")


def _reload_child(argv: list[str]) -> None:
    """The process the reloader (re)starts: the same command, without ``--reload``."""
    main(argv)


def _run_reloading(argv: list[str]) -> None:
    """Development only: run ``argv`` (an ``api`` or ``worker`` command) and restart it when a source file changes.

    Watches the package and ``config/`` for Python and YAML edits. A restart stops the process hard (on Windows a
    signal cannot ask it to finish), so a job the worker was running stays in its running state; nothing re-queues
    stalled jobs yet.
    """
    try:
        from watchfiles import Change, PythonFilter, run_process
    except ImportError as exc:
        sys.exit(missing_group_message("dev", "--reload") + f"\n({exc})")

    def announce(changes: set[tuple[Change, str]]) -> None:
        names = sorted({Path(path).name for _, path in changes})
        print(f"[reload] {', '.join(names[:3])}{' ...' if len(names) > 3 else ''} changed; restarting", flush=True)

    try:
        run_process(
            PACKAGE_DIR,
            CONFIG_DIR,
            target=_reload_child,
            args=(argv,),
            target_type="function",
            watch_filter=PythonFilter(extra_extensions=(".yaml",)),
            callback=announce,
            debounce=RELOAD_DEBOUNCE_MS,
        )
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------

RELOAD_HELP = "Development: restart when a Python or config file changes (needs the dev extra; not for containers)"


def _check_development_switches() -> None:
    """
    Stop the API or worker when a development switch is on a real deployment (the fake model provider, WCL replay,
    development encounter files) or its settings can't work; say at start-up when one is on.
    """
    from khadbot import wiring

    try:
        wiring.check_fake_provider()
        wiring.announce_wcl_replay()
        wiring.check_dev_encounters()
    except ConfigurationError as exc:
        sys.exit(str(exc))


def _start_error_reporting(service: str) -> None:
    """Report the API's or worker's errors to the error tracker when ``SENTRY_DSN`` is set; nothing otherwise."""
    from khadbot.error_reporting import init_error_reporting

    try:
        init_error_reporting(service)
    except (ImportError, ValueError) as exc:
        sys.exit(str(exc))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="khadbot", description="KhadBot — Agentic WoW Assistant")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("cli", help="Launch the interactive CLI (default)")
    ingest = sub.add_parser("ingest", help="Ingest a WarcraftLogs report into the local event store")
    ingest.add_argument("code", help="WarcraftLogs report code")
    ingest.add_argument("--fights", help="Comma-separated fight IDs (default: all encounter fights)")
    ingest.add_argument("--offline", action="store_true", help="Use only the raw page cache; never call WCL")
    ingest.add_argument(
        "--refresh-meta",
        action="store_true",
        help="Refetch only the report metadata and update stored pulls; event pages come from the raw cache",
    )
    digest = sub.add_parser("digest", help="Print the deterministic digest for one ingested pull")
    digest.add_argument("code", help="WarcraftLogs report code")
    digest.add_argument("fight", type=int, help="Fight ID")
    digest.add_argument("--json", action="store_true", help="Print the PullDigest as JSON")
    digest.add_argument(
        "--unregistered",
        action="store_true",
        help="List the top unregistered and unclassified friendly abilities (authoring)",
    )
    api = sub.add_parser(
        "api", help="Serve the dashboard API (hosted mode; the container's command; binds all interfaces)"
    )
    api.add_argument("--host", default=API_HOST, help=f"Interface to bind (default: {API_HOST})")
    api.add_argument("--port", type=int, default=8000, help="Port (default: 8000)")
    api.add_argument("--reload", action="store_true", help=RELOAD_HELP)
    sub.add_parser("migrate", help="Apply database migrations to DATABASE_URL (hosted mode)")
    worker = sub.add_parser("worker", help="Run the job queue worker (hosted mode)")
    worker.add_argument("--queues", help="Comma-separated queues to take jobs from (default: KHADBOT_WORKER_QUEUES)")
    worker.add_argument("--concurrency", type=int, help="Jobs to run at once (default: KHADBOT_WORKER_CONCURRENCY)")
    worker.add_argument("--reload", action="store_true", help=RELOAD_HELP)
    worker_only = worker.add_mutually_exclusive_group()
    worker_only.add_argument(
        "--check", action="store_true", help="Exit 0 if a worker on this machine is alive (health check); run nothing"
    )
    worker_only.add_argument(
        "--list", action="store_true", help="List the workers on every machine from their heartbeat rows; run nothing"
    )
    usage = sub.add_parser("usage", help="Print the usage ledger: WCL points and estimated LLM cost (hosted mode)")
    usage.add_argument("--since", required=True, help="Count rows on or after this date (UTC), e.g. 2026-10-01")
    usage.add_argument(
        "--by", choices=["user", "guild", "kind"], default="kind", help="Group the totals (default: kind)"
    )
    sub.add_parser(
        "rotate-token-keys",
        help="Re-encrypt stored WCL tokens under the newest KHADBOT_TOKEN_KEYS key, so older keys can be removed (hosted mode)",
    )
    backfill = sub.add_parser(
        "backfill",
        help="Queue low-priority process jobs for an encounter's stored pulls (hosted mode; never spends WCL points)",
    )
    backfill.add_argument("--encounter", type=int, required=True, help="WCL encounter ID")
    backfill.add_argument("--difficulty", type=int, help="Only this difficulty (default: all)")
    backfill.add_argument("--since", help="Only reports that started on or after this date (UTC), e.g. 2026-10-01")
    backfill.add_argument("--dry-run", action="store_true", help="Count the matching pulls; queue nothing")
    test_session = sub.add_parser(
        "test-session",
        help="Start a session for a named test user and print its cookie (hosted stack; needs KHADBOT_TEST_SESSIONS=1)",
    )
    test_session.add_argument("--user", default="dev", help="Test user's name: lowercase letters, digits, hyphens")
    test_session.add_argument(
        "--reports", nargs="+", default=[], metavar="CODE", help="Report codes this user may read (all others 404)"
    )
    test_session.add_argument(
        "--hours",
        type=_session_hours,
        default=24,
        help=f"Session lifetime in hours, above 0 and at most {TEST_SESSION_MAX_HOURS} (default: 24)",
    )
    test_session.add_argument(
        "--storage-state", metavar="FILE", help="Write a Playwright storage-state file instead of printing the cookie"
    )
    test_session.add_argument("--domain", default="localhost", help="Cookie domain in the storage state")
    test_session.add_argument("--quiet", action="store_true", help="No summary on stderr")
    return parser


def _session_hours(value: str) -> float:
    """``test-session --hours``: a number above 0 and at most ``TEST_SESSION_MAX_HOURS``."""
    try:
        hours = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a number of hours") from None
    if not 0 < hours <= TEST_SESSION_MAX_HOURS:  # also refuses nan and inf
        raise argparse.ArgumentTypeError(
            f"a test session lasts more than 0 and at most {TEST_SESSION_MAX_HOURS} hours (7 days), not {value}"
        )
    return hours


def main(argv: Sequence[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    command = args.command or "cli"
    if getattr(args, "reload", False):
        argv_list = list(sys.argv[1:] if argv is None else argv)
        _run_reloading([a for a in argv_list if a != "--reload"])
        return
    _load_env_file()  # before anything reads settings: logging, config, the model factory
    runs_nothing = getattr(args, "check", False) or getattr(args, "list", False)  # worker --check and --list
    if command in {"api", "migrate", "worker", "backfill", "usage", "rotate-token-keys"} and not runs_nothing:
        from khadbot.logging_setup import configure_logging

        configure_logging(service=command)
        if command in {"api", "worker"}:
            _start_error_reporting(command)
            _log_development_switches()
            _check_development_switches()
            _warn_if_prices_stale()
    if command in LOCAL_COMMANDS:
        _configure_local_logging(command)
    if command == "ingest" and args.refresh_meta and args.offline:
        from khadbot.cli.commands.encounter import REFRESH_OFFLINE_ERROR

        parser.error(REFRESH_OFFLINE_ERROR)

    if command == "cli":
        _run_cli()
    elif command == "ingest":
        _run_ingest(args.code, args.fights, args.offline, args.refresh_meta)
    elif command == "digest":
        _run_digest(args.code, args.fight, args.json, args.unregistered)
    elif command == "api":
        _run_api(args.host, args.port)
    elif command == "migrate":
        _run_migrate()
    elif command == "worker":
        if args.check:
            _run_worker_check()
        elif args.list:
            _run_worker_list()
        else:
            _run_worker(args.queues, args.concurrency)
    elif command == "usage":
        _run_usage(args.since, args.by)
    elif command == "rotate-token-keys":
        _run_rotate_token_keys()
    elif command == "backfill":
        _run_backfill(args.encounter, args.difficulty, args.since, args.dry_run)
    elif command == "test-session":
        _run_test_session(args.user, args.reports, args.hours, args.storage_state, args.domain, args.quiet)


if __name__ == "__main__":
    main()
