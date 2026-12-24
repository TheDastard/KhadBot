"""
wiring.py

The composition root: builds the stores the pipeline runs on for the configured mode. Local mode (the default) keeps
everything in ``KHADBOT_DATA_DIR`` and SQLite. Hosted mode (``KHADBOT_MODE=hosted``) keeps findings and the read
models in Postgres, and the blobs in the S3-compatible bucket when ``KHADBOT_STORAGE=s3``.

Entry points (the API, the CLI, ``main``) and the services above this module (``jobs``) build their stores here.
Nothing below it reads the mode: the engine takes a store as an argument and never picks one. The hosted libraries
(psycopg, boto3) are imported only on the hosted path that needs them.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from khadbot.config import (
    AuthConfig,
    DatabaseConfig,
    DevEncountersConfig,
    EncounterConfig,
    WarcraftLogsConfig,
    WclReplayConfig,
)
from khadbot.encounter.annotate import AnnotationCache
from khadbot.encounter.config_files import CooldownCategory, load_all_encounters, load_cooldown_builds, load_cooldowns
from khadbot.encounter.evidence import EncounterData, dev_cooldowns, dev_registries
from khadbot.encounter.findings import FindingsStore, SqliteFindingsStore
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.records_store import ReadModelIndex, ReadModelProjector, RecordsStore
from khadbot.encounter.store import ParquetEventStore
from khadbot.errors import ConfigurationError, missing_group_message
from khadbot.storage import BlobStore, default_blob_store

if TYPE_CHECKING:
    from khadbot.auth.access import ReportAccess
    from khadbot.auth.service import AuthService
    from khadbot.auth.tokens import WclTokens

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Blob-backed stores
# ---------------------------------------------------------------------------


def blob_store() -> BlobStore:
    """Where the pipeline's objects live: the data directory, or with ``KHADBOT_STORAGE=s3`` the bucket."""
    return default_blob_store()


def raw_cache(blobs: BlobStore | None = None) -> RawPageCache:
    """The raw page cache (``raw/``) in ``blobs``, default the configured blob store."""
    return RawPageCache(blobs or blob_store())


def event_store(blobs: BlobStore | None = None) -> ParquetEventStore:
    """
    The event store (``events/``) in ``blobs``, default the configured blob store. In hosted mode its writes take a
    Postgres advisory lock per report, because process jobs in several workers write one report's pull list; building
    it opens no connection.
    """
    if DatabaseConfig().hosted:
        try:
            from khadbot.db import PostgresReportLock
        except ImportError as exc:
            raise ConfigurationError(missing_group_message("hosted", "Hosted mode")) from exc
        return ParquetEventStore(blobs or blob_store(), report_lock=PostgresReportLock())
    return ParquetEventStore(blobs or blob_store())


def annotation_cache(blobs: BlobStore | None = None) -> AnnotationCache:
    """The annotation cache (``annotated/``) in ``blobs``, default the configured blob store."""
    return AnnotationCache(blobs or blob_store())


def records_store(blobs: BlobStore | None = None) -> RecordsStore:
    """The persisted pull records (``records/``) in ``blobs``, default the configured blob store."""
    return RecordsStore(blobs or blob_store())


def encounter_data(blobs: BlobStore | None = None) -> EncounterData:
    """Event store, annotation cache and records store in one blob store, authored files from ``config/``."""
    blobs = blobs or blob_store()
    return EncounterData(
        event_store(blobs),
        dev_enc_root=dev_encounters(),
        cache=annotation_cache(blobs),
        records_store=records_store(blobs),
    )


# ---------------------------------------------------------------------------
# Mode-dependent stores
# ---------------------------------------------------------------------------


def findings_store() -> FindingsStore:
    """Postgres in hosted mode (``KHADBOT_MODE=hosted``), else the SQLite file under ``KHADBOT_DATA_DIR``."""
    if DatabaseConfig().hosted:
        try:
            from khadbot.db import PostgresFindingsStore, get_pool  # hosted libraries load only on this path
        except ImportError as exc:
            raise ConfigurationError(missing_group_message("hosted", "Hosted mode")) from exc
        return PostgresFindingsStore(get_pool())
    return local_findings_store()


def local_findings_store(data_dir: Path | str | None = None) -> SqliteFindingsStore:
    """
    The local SQLite findings file, ``khadbot.sqlite`` under ``data_dir`` (default ``KHADBOT_DATA_DIR``), whatever
    the mode: for a caller that serves a given data directory, such as the API built over one.
    """
    root = Path(data_dir) if data_dir is not None else Path(EncounterConfig().data_dir)
    return SqliteFindingsStore(root / "khadbot.sqlite")


def read_model_projector() -> ReadModelProjector | None:
    """
    The projector ``ProcessPull`` calls after it stores a pull's records: the Postgres one in hosted mode, else
    None (local mode has no read-model tables). Building it opens no connection and no blob store.
    """
    if not DatabaseConfig().hosted:
        return None
    try:
        from khadbot.db import PostgresReadModelProjector
    except ImportError as exc:
        raise ConfigurationError(missing_group_message("hosted", "Hosted mode")) from exc
    return PostgresReadModelProjector(raw_factory=raw_cache)


def read_model_index() -> ReadModelIndex | None:
    """
    What backfill and the records cleanup ask of the read-model tables: the Postgres index in hosted mode, else None
    (local mode has no read-model tables). Building it opens no connection.
    """
    if not DatabaseConfig().hosted:
        return None
    try:
        from khadbot.db import PostgresReadModelIndex
    except ImportError as exc:
        raise ConfigurationError(missing_group_message("hosted", "Hosted mode")) from exc
    return PostgresReadModelIndex()


# ---------------------------------------------------------------------------
# Sign-in and report access (hosted only)
# ---------------------------------------------------------------------------


def auth_service() -> AuthService | None:
    """
    Hosted mode's sign-in service over the Postgres auth tables (``AuthConfig``, the WCL client credentials and
    ``KHADBOT_TOKEN_KEYS``); None in local mode, which has no sign-in. Building it opens the pool, no WCL call.

    Raises:
        ConfigurationError: The ``hosted`` group is missing, or the sign-in settings are incomplete.
    """
    if not DatabaseConfig().hosted:
        return None
    try:
        from khadbot.auth.pg import PostgresAuthStore  # hosted libraries load only on this path
        from khadbot.auth.service import AuthService
        from khadbot.db import get_pool
    except ImportError as exc:
        raise ConfigurationError(missing_group_message("hosted", "Hosted sign-in")) from exc
    try:
        wcl = WarcraftLogsConfig()
    except OSError as exc:
        raise ConfigurationError(f"Hosted sign-in needs the WCL client credentials: {exc}") from None
    return AuthService(
        PostgresAuthStore(get_pool()), AuthConfig(), client_id=wcl.client_id, client_secret=wcl.client_secret
    )


def user_tokens() -> WclTokens | None:
    """What a job's user token resolver draws on: signed-in users' WCL tokens. None in local mode."""
    service = auth_service()
    return service.tokens if service is not None else None


def report_access() -> ReportAccess | None:
    """The access checker every report route uses in hosted mode (``can_read``); None in local mode."""
    service = auth_service()
    return service.access if service is not None else None


# ---------------------------------------------------------------------------
# Development switches
# ---------------------------------------------------------------------------


def is_real_deployment() -> bool:
    """
    Whether this is a hosted deployment that is not on plain-HTTP localhost: the one rule that refuses every
    development switch which must never reach staging or production (WCL replay, the fake model provider, development
    encounter files).
    """
    return DatabaseConfig().hosted and AuthConfig().cookie_secure


def check_fake_provider() -> None:
    """
    Refuse the fake model provider on a real deployment; nothing anywhere else.

    Raises:
        ConfigurationError: ``LLM_PROVIDER=fake``, or ``LLM_PROVIDER_<ROLE>=fake`` for any role, on a hosted deployment
            that is not on plain-HTTP localhost: the fake answers reviews from a script, so it must never run there.
    """
    from khadbot import llm_factory

    roles = llm_factory.fake_provider_roles()
    if roles and is_real_deployment():
        raise ConfigurationError(
            f"The fake model provider answers for {', '.join(roles)} on a deployment whose KHADBOT_WCL_REDIRECT_URI "
            "is not plain-HTTP localhost. LLM_PROVIDER=fake (and LLM_PROVIDER_<ROLE>=fake) is a development switch: "
            "unset it."
        )


def dev_encounters() -> Path | None:
    """
    The development encounter root (``KHADBOT_DEV_ENCOUNTERS``), or None when it isn't set. ``GET /v1/encounters`` and
    the WCL fetch filters never read it.

    Raises:
        ConfigurationError: It is set on a real deployment, whose analysis must read ``config/`` alone.
    """
    directory = DevEncountersConfig().directory
    if not directory:
        return None
    if is_real_deployment():
        raise ConfigurationError(
            "KHADBOT_DEV_ENCOUNTERS is set on a deployment whose KHADBOT_WCL_REDIRECT_URI is not plain-HTTP localhost. "
            "Development encounter files are a development switch: unset it."
        )
    return Path(directory)


def check_dev_encounters() -> None:
    """
    Load the development encounter files, and the cooldown files beside them, at start-up and log which there are;
    nothing when the switch is off.

    Raises:
        ConfigurationError: A real deployment, a missing directory, a malformed file, or a file for an encounter that
            ``config/encounters`` or a cooldown ``config/registries`` has too: a fixture must never stand in for a real
            boss or spell.
    """
    root = dev_encounters()
    if root is None:
        return
    if not root.is_dir():
        raise ConfigurationError(f"KHADBOT_DEV_ENCOUNTERS is not a directory: {root}")
    found = load_all_encounters(root)
    if clash := sorted(found.keys() & load_all_encounters().keys()):
        raise ConfigurationError(f"KHADBOT_DEV_ENCOUNTERS has files for encounters config/ already has: {clash}")
    if (folder := dev_registries(root)) is not None:
        own = dev_cooldowns(folder)
        load_cooldown_builds(folder / "cooldown_builds.yaml", own)
        ids = {i for r in own for i in r.all_ids()}
        categories: tuple[CooldownCategory, ...] = ("defensive", "offensive", "utility")
        if spells := sorted(ids & {i for c in categories for i in load_cooldowns(c).all_ids()}):
            raise ConfigurationError(f"{folder} has cooldowns config/ already has: {spells}")
    logger.warning("Development encounter files are on: %s", ", ".join(e.name for e in found.values()) or "none")


# ---------------------------------------------------------------------------
# WCL replay (development only)
# ---------------------------------------------------------------------------


def wcl_replay() -> WclReplayConfig | None:
    """The WCL replay settings when ``KHADBOT_WCL_REPLAY`` is set, else None. ``WarcraftLogsClient`` picks it up."""
    cfg = WclReplayConfig()
    return cfg if cfg.enabled else None


def announce_wcl_replay() -> None:
    """
    Log at start-up that WCL replay is on, and how it answers; nothing when it is off.

    Raises:
        ConfigurationError: Replay is on and its settings can't work, or this is a hosted deployment that is not
            on plain-HTTP localhost: replay answers access checks from the recordings, so it must never run there.
    """
    cfg = wcl_replay()
    if cfg is None:
        return
    if is_real_deployment():
        raise ConfigurationError(
            "KHADBOT_WCL_REPLAY is set on a deployment whose KHADBOT_WCL_REDIRECT_URI is not plain-HTTP localhost. "
            "WCL replay is a development switch: unset it."
        )
    from khadbot.wcl.replay import check_config, describe

    check_config(cfg)
    logger.warning(describe(cfg))


__all__ = [
    "announce_wcl_replay",
    "annotation_cache",
    "auth_service",
    "blob_store",
    "check_dev_encounters",
    "check_fake_provider",
    "dev_encounters",
    "encounter_data",
    "event_store",
    "findings_store",
    "is_real_deployment",
    "raw_cache",
    "read_model_index",
    "read_model_projector",
    "records_store",
    "report_access",
    "user_tokens",
    "wcl_replay",
]
