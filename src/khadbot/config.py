"""
config.py

Application settings read from the environment: one frozen dataclass per area (LLM, WCL, Blizzard, encounter
review, hosted database, storage, queue, budget, sign-in, API, logging and the development switches), each field
reading its variable when the dataclass is built. ``get_config()`` builds the ``AppConfig`` singleton on first call,
so importing this module reads nothing; ``reset_config()`` makes the next call re-read the environment.
``.env.example`` documents the variables.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar


class LLMProvider(StrEnum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    GROQ = "groq"
    OLLAMA = "ollama"
    FAKE = "fake"  # scripted model for development and CI: no network, no key (llm_fake.py)


class DeploymentMode(StrEnum):
    LOCAL = "local"  # filesystem blobs, SQLite findings, no auth: today's CLI
    HOSTED = "hosted"  # Postgres (and object storage), chosen by KHADBOT_MODE=hosted


class StorageBackend(StrEnum):
    LOCAL = "local"  # blobs are files under KHADBOT_DATA_DIR
    S3 = "s3"  # blobs are objects in an S3-compatible bucket (Cloudflare R2, SeaweedFS)


def _require(key: str) -> str:
    val = os.getenv(key)
    if not val:
        raise OSError(f"Required environment variable '{key}' is not set.")
    return val


def _optional(key: str, default: str = "") -> str:
    return os.getenv(key, default)


LLM_ROLES = ("analyst", "conversation")


def _role_env(name: str, *, suffix: bool = False) -> dict[str, str]:
    """Collect ``<name>_<ROLE>`` (or ``<ROLE>_<name>`` when suffix) env vars that are set."""
    out: dict[str, str] = {}
    for role in LLM_ROLES:
        key = f"{role.upper()}_{name}" if suffix else f"{name}_{role.upper()}"
        if val := os.getenv(key):
            out[role] = val
    return out


@dataclass(frozen=True)
class LLMConfig:
    provider: LLMProvider = field(default_factory=lambda: LLMProvider(_optional("LLM_PROVIDER", LLMProvider.OLLAMA)))
    anthropic_api_key: str = field(default_factory=lambda: _optional("ANTHROPIC_API_KEY"))
    anthropic_model: str = field(default_factory=lambda: _optional("ANTHROPIC_MODEL", "claude-sonnet-5-5"))
    openai_api_key: str = field(default_factory=lambda: _optional("OPENAI_API_KEY"))
    openai_model: str = field(default_factory=lambda: _optional("OPENAI_MODEL", "gpt-4o"))
    groq_api_key: str = field(default_factory=lambda: _optional("GROQ_API_KEY"))
    groq_model: str = field(default_factory=lambda: _optional("GROQ_MODEL", "llama-3.3-70b-versatile"))
    ollama_model: str = field(default_factory=lambda: _optional("OLLAMA_MODEL", "qwen3:8b"))
    ollama_base_url: str = field(default_factory=lambda: _optional("OLLAMA_BASE_URL", "http://localhost:11434"))
    temperature: float = field(default_factory=lambda: float(_optional("LLM_TEMPERATURE", "0")))
    # Per-role overrides for encounter review ("analyst" | "conversation"); absent roles use the global settings.
    role_providers: dict[str, str] = field(default_factory=lambda: _role_env("LLM_PROVIDER"))
    role_models: dict[str, str] = field(default_factory=lambda: _role_env("MODEL", suffix=True))
    # The fake provider (development only): which script it plays and how long each reply takes.
    fake_script: str = field(default_factory=lambda: _optional("FAKE_LLM_SCRIPT", "default"))
    fake_delay_seconds: float = field(default_factory=lambda: float(_optional("FAKE_LLM_DELAY_SECONDS", "0")))


# The regions Blizzard's API serves from ``{region}.api.blizzard.com``; China has its own host and is not supported.
BLIZZARD_REGIONS = ("us", "eu", "kr", "tw")


@dataclass(frozen=True)
class BlizzardConfig:
    """
    Blizzard Game Data API credentials, used for boss thumbnails (``docs/game-art.md``). Both are optional: with
    either empty KhadBot serves no Blizzard art and the web app shows its fallbacks. That is never an error at start.
    """

    client_id: str = field(default_factory=lambda: _optional("BLIZZARD_CLIENT_ID"))
    client_secret: str = field(default_factory=lambda: _optional("BLIZZARD_CLIENT_SECRET"), repr=False)
    region: str = field(default_factory=lambda: _optional("BLIZZARD_REGION", "us").strip().lower())

    def __post_init__(self) -> None:
        if self.region not in BLIZZARD_REGIONS:
            raise ValueError(f"BLIZZARD_REGION must be one of {', '.join(BLIZZARD_REGIONS)}, not {self.region!r}.")

    @property
    def enabled(self) -> bool:
        """True when both the client ID and the secret are set."""
        return bool(self.client_id and self.client_secret)


@dataclass(frozen=True)
class WarcraftLogsConfig:
    client_id: str = field(default_factory=lambda: _require("WARCRAFTLOGS_CLIENT_ID"))
    client_secret: str = field(default_factory=lambda: _require("WARCRAFTLOGS_CLIENT_SECRET"))
    api_url: str = "https://www.warcraftlogs.com/api/v2/client"
    oauth_url: str = "https://www.warcraftlogs.com/oauth/token"


@dataclass(frozen=True)
class EncounterConfig:
    data_dir: str = field(default_factory=lambda: _optional("KHADBOT_DATA_DIR", ".khadbot_data"))
    wcl_max_concurrency: int = 2
    wcl_max_retries: int = 3
    wcl_page_limit: int = 10000
    # Most fights one batched request covers; one 25-fight request has outlasted the 30 s client timeout once,
    # so lower it if timeouts recur.
    wcl_batch_max_fights: int = 25
    # Pulls one ingest fetches at once. Requests still wait for the process-wide wcl_max_concurrency permits; this
    # only keeps those permits busy while one pull's long specs (Healing, DamageTaken, Casts) page on.
    wcl_pull_concurrency: int = 3
    cutoff_fraction: float = 0.5
    analyst_max_concurrency: int = 3


@dataclass(frozen=True)
class DatabaseConfig:
    """Hosted-mode Postgres settings. Local mode ignores all of them."""

    mode: DeploymentMode = field(
        default_factory=lambda: DeploymentMode(_optional("KHADBOT_MODE", DeploymentMode.LOCAL))
    )
    database_url: str = field(default_factory=lambda: _optional("DATABASE_URL"))
    pool_min_size: int = field(default_factory=lambda: int(_optional("KHADBOT_DB_POOL_MIN", "1")))
    pool_max_size: int = field(default_factory=lambda: int(_optional("KHADBOT_DB_POOL_MAX", "10")))

    @property
    def hosted(self) -> bool:
        return self.mode is DeploymentMode.HOSTED


@dataclass(frozen=True)
class StorageConfig:
    """
    Where the encounter pipeline's blobs live (``KHADBOT_STORAGE``). S3 credentials are not here: boto3 reads the
    standard ``AWS_*`` environment variables. Local mode ignores every ``KHADBOT_S3_*`` setting.
    """

    backend: StorageBackend = field(default_factory=lambda: StorageBackend(_optional("KHADBOT_STORAGE", "local")))
    s3_bucket: str = field(default_factory=lambda: _optional("KHADBOT_S3_BUCKET"))
    s3_prefix: str = field(default_factory=lambda: _optional("KHADBOT_S3_PREFIX"))
    s3_endpoint: str = field(default_factory=lambda: _optional("KHADBOT_S3_ENDPOINT"))
    s3_region: str = field(default_factory=lambda: _optional("KHADBOT_S3_REGION"))


def _csv(key: str, default: str = "") -> tuple[str, ...]:
    return tuple(part.strip() for part in _optional(key, default).split(",") if part.strip())


@dataclass(frozen=True)
class QueueConfig:
    """
    The hosted job queue's worker settings. ``queues`` are the queues a worker takes jobs from, so one deployment can
    run an ingest worker and a review worker apart. Local mode has no queue and ignores these.
    """

    queues: tuple[str, ...] = field(
        default_factory=lambda: _csv("KHADBOT_WORKER_QUEUES", "ingest,process,review,watch")
    )
    concurrency: int = field(default_factory=lambda: int(_optional("KHADBOT_WORKER_CONCURRENCY", "2")))
    # A job that fails on a WCL rate limit or a network error runs again up to ``max_retries`` times, waiting
    # ``retry_backoff_s ** attempt`` seconds before each (3, 9, 27, ... with the default).
    max_retries: int = field(default_factory=lambda: int(_optional("KHADBOT_JOB_MAX_RETRIES", "5")))
    retry_backoff_s: int = field(default_factory=lambda: int(_optional("KHADBOT_JOB_RETRY_BACKOFF_S", "3")))
    # How often a running job writes its progress and checks whether it was cancelled.
    progress_interval_s: float = field(
        default_factory=lambda: float(_optional("KHADBOT_JOB_PROGRESS_INTERVAL_S", "0.5"))
    )
    # How long a stopping worker waits for running jobs before interrupting them, in seconds.
    shutdown_timeout_s: float = field(
        default_factory=lambda: float(_optional("KHADBOT_WORKER_SHUTDOWN_TIMEOUT_S", "60"))
    )
    # A worker that has sent procrastinate no heartbeat (every 10 s) for this long is dead: its running jobs are queued
    # again, or failed as interrupted once out of retries. Generous, since a busy event loop delays heartbeats too.
    stalled_after_s: float = field(default_factory=lambda: float(_optional("KHADBOT_WORKER_STALLED_S", "120")))


class WclLimitScheme(StrEnum):
    CURRENT = "current"  # one pool of application points; every request spends it, whoever's token sends it
    NEW = "new"  # application points, a capped share of them as database points, and each signed-in user's pool


def _flag(key: str, default: bool) -> bool:
    return _optional(key, "true" if default else "false").strip().lower() in {"1", "true", "yes", "on"}


def _optional_float(key: str) -> float | None:
    raw = _optional(key).strip()
    return float(raw) if raw else None


@dataclass(frozen=True)
class BudgetConfig:
    """
    The hosted WCL budget manager (``jobs/budget.py``): how WCL charges the client's account, the allowances that
    share its hourly points, and the cost estimate a job reserves before it runs. Local mode has no budget. The
    numbers come from ``docs/wcl/``; the allowances are defaults until the free tier is decided.
    """

    # How WCL charges the account that owns the client ("Rate limits and point types"). "new" once it opts in.
    scheme: WclLimitScheme = field(
        default_factory=lambda: WclLimitScheme(_optional("KHADBOT_WCL_LIMIT_SCHEME", WclLimitScheme.CURRENT))
    )
    # Whether a job on a signed-in user's token counts in full against the app's points. True is what the budget
    # probe measured (one shared pool). False only means something on the new scheme, with a known user pool size.
    user_tokens_spend_app_budget: bool = field(
        default_factory=lambda: _flag("KHADBOT_BUDGET_USER_TOKENS_SPEND_APP", True)
    )
    # Shares of the hourly points: what one WCL guild and one user may use per window, and what only live raid
    # ingest may use.
    guild_share: float = field(default_factory=lambda: float(_optional("KHADBOT_BUDGET_GUILD_SHARE", "0.25")))
    user_share: float = field(default_factory=lambda: float(_optional("KHADBOT_BUDGET_USER_SHARE", "0.10")))
    # What every signed-out visitor together may use per window. Their opens share one allowance, since nothing
    # tells two visitors apart.
    visitor_share: float = field(default_factory=lambda: float(_optional("KHADBOT_BUDGET_VISITOR_SHARE", "0.10")))
    headroom_share: float = field(default_factory=lambda: float(_optional("KHADBOT_BUDGET_HEADROOM_SHARE", "0.20")))
    # The estimate: a batched pull costs about 7.2 points (a 25-pull night is about 180 after cross-fight batching),
    # a pull fetched alone about 14, and a job adds its report metadata and rate-limit reads (about 1 point each).
    points_per_pull: float = field(default_factory=lambda: float(_optional("KHADBOT_BUDGET_POINTS_PER_PULL", "7.2")))
    points_per_single_pull: float = field(
        default_factory=lambda: float(_optional("KHADBOT_BUDGET_POINTS_PER_SINGLE_PULL", "14"))
    )
    points_per_job: float = field(default_factory=lambda: float(_optional("KHADBOT_BUDGET_POINTS_PER_JOB", "4")))
    # Pulls assumed for a whole-report ingest whose fights are not known yet (no cached metadata): a raid night.
    default_pulls: int = field(default_factory=lambda: int(_optional("KHADBOT_BUDGET_DEFAULT_PULLS", "25")))
    # The new scheme's database points per hour; the current scheme does not track them.
    database_points_per_hour: float = field(
        default_factory=lambda: float(_optional("KHADBOT_BUDGET_DATABASE_POINTS_PER_HOUR", "250"))
    )
    # A signed-in user's own points per hour on the new scheme. Unknown until it is measured, so unset.
    user_points_per_hour: float | None = field(
        default_factory=lambda: _optional_float("KHADBOT_BUDGET_USER_POINTS_PER_HOUR")
    )
    # A reservation whose job never settled it (a worker died) is dropped after this long.
    reservation_ttl_s: int = field(default_factory=lambda: int(_optional("KHADBOT_BUDGET_RESERVATION_TTL_S", "7200")))

    def __post_init__(self) -> None:
        for name in ("guild_share", "user_share", "visitor_share", "headroom_share"):
            if not 0.0 <= getattr(self, name) <= 1.0:
                raise ValueError(f"BudgetConfig.{name} must be between 0 and 1.")
        if self.headroom_share >= 1.0:
            raise ValueError("BudgetConfig.headroom_share must leave some points for ordinary jobs.")
        if not self.user_tokens_spend_app_budget and self.scheme is WclLimitScheme.CURRENT:
            raise ValueError(
                "KHADBOT_BUDGET_USER_TOKENS_SPEND_APP=false needs KHADBOT_WCL_LIMIT_SCHEME=new: on the current "
                "limits every request spends the app's points."
            )
        if min(self.points_per_pull, self.points_per_single_pull, self.points_per_job) < 0 or self.default_pulls < 1:
            raise ValueError("BudgetConfig's cost estimate must be positive.")

    @property
    def documented_limit_per_hour(self) -> float:
        """The scheme's application points per hour before a subscription, used until the first ``rateLimitData``."""
        return 3600.0 if self.scheme is WclLimitScheme.CURRENT else 1000.0


@dataclass(frozen=True)
class WatchConfig:
    """
    Live report watches (``jobs/watch.py``): how often a watch reads the report's metadata, when it gives up and what
    one read is assumed to cost the WCL budget. Local mode has no watches.
    """

    # Seconds between metadata reads of a watched report.
    poll_interval_s: float = field(default_factory=lambda: float(_optional("KHADBOT_WATCH_POLL_INTERVAL_S", "180")))
    # A watch stops after this long with no new boss fight, and after this long in all.
    quiet_period_s: float = field(default_factory=lambda: float(_optional("KHADBOT_WATCH_QUIET_PERIOD_S", "2700")))
    max_length_s: float = field(default_factory=lambda: float(_optional("KHADBOT_WATCH_MAX_LENGTH_S", "21600")))
    # Points one metadata read reserves from the budget. The query costs 2.01 points for a finished raid night
    # (docs/wcl/costs.md, "Live watch polls").
    poll_points: float = field(default_factory=lambda: float(_optional("KHADBOT_WATCH_POLL_POINTS", "2")))
    # A watch stops after this many failed reads in a row.
    max_failures: int = field(default_factory=lambda: int(_optional("KHADBOT_WATCH_MAX_FAILURES", "5")))
    # Active watches one user may hold at once. Each polls on their token and spends the app's budget headroom, so
    # a few cover a raid night or two while one user cannot hold every log they can read.
    max_per_user: int = field(default_factory=lambda: int(_optional("KHADBOT_WATCH_MAX_PER_USER", "3")))

    def __post_init__(self) -> None:
        if min(self.poll_interval_s, self.quiet_period_s, self.max_length_s) <= 0 or self.max_failures < 1:
            raise ValueError("WatchConfig's intervals and failure limit must be positive.")
        if self.max_per_user < 1:
            raise ValueError("WatchConfig.max_per_user must be at least 1.")
        if self.poll_points < 1:
            raise ValueError("WatchConfig.poll_points must be at least 1: WCL charges every request at least 1 point.")


@dataclass(frozen=True)
class LookupConfig:
    """
    Report lookup (``api/raids/lookup.py``): how long a cached report-metadata answer stands while the log may still
    be live, when a log counts as finished, and what one lookup reserves from the WCL budget. Local mode has no lookup.
    """

    # A cached answer younger than this is served as is; older, while the log may still be live, it is fetched again.
    # Two minutes: a player who pastes a log link mid-raid sees the pull that was just logged within a couple of
    # minutes, and a burst of lookups of one popular log still costs one request.
    meta_max_age_s: float = field(default_factory=lambda: float(_optional("KHADBOT_LOOKUP_META_MAX_AGE_S", "120")))
    # A log whose last fight ended this long ago is finished: its cached metadata stands whatever its age, so a
    # night looked up the next day never costs a second request. Six hours is a watch's maximum length.
    settled_after_s: float = field(default_factory=lambda: float(_optional("KHADBOT_LOOKUP_SETTLED_AFTER_S", "21600")))
    # Points one lookup reserves from the budget: one metadata request, measured at 2.01 points for raid nights
    # (``docs/wcl/report-data.md``, "Report metadata").
    points: float = field(default_factory=lambda: float(_optional("KHADBOT_LOOKUP_POINTS", "2")))

    def __post_init__(self) -> None:
        if self.meta_max_age_s < 0 or self.settled_after_s <= 0:
            raise ValueError("LookupConfig's ages must not be negative, and settled_after_s must be positive.")
        if self.points < 1:
            raise ValueError("LookupConfig.points must be at least 1: WCL charges every request at least 1 point.")


@dataclass(frozen=True)
class SearchConfig:
    """
    Guild and character search and the server list (``api/raids/``): how far back a guild search looks, how many
    reports one search lists, how long answers are cached and what each WCL request reserves from the budget. Local
    mode has no search.
    """

    # A guild search lists the guild's reports that started in the last this many days (the canvas's "last 30 days").
    guild_window_days: int = field(default_factory=lambda: int(_optional("KHADBOT_SEARCH_GUILD_WINDOW_DAYS", "30")))
    # The most reports one search lists, newest first. Every listed night costs one metadata request (2.01 points for a
    # raid night) the first time it is seen, so this caps a search's spend: 15 covers a guild raiding three nights a
    # week for 30 days with room for an extra night or two, about 30 points when nothing is cached.
    max_reports: int = field(default_factory=lambda: int(_optional("KHADBOT_SEARCH_MAX_REPORTS", "15")))
    # How long a report listing is reused (seconds): one made on the app token by every caller, one made on a user's
    # own token by that user. 15 minutes: a guild's log uploaded mid-raid shows up within the quarter hour, and a
    # guild searched by its whole roster after a raid costs one listing (1 database point) a quarter hour.
    listing_max_age_s: float = field(
        default_factory=lambda: float(_optional("KHADBOT_SEARCH_LISTING_MAX_AGE_S", "900"))
    )
    # How long a "no such guild or character" answer stands (seconds). An hour: a mistyped name searched again costs
    # nothing, while a guild WCL only creates with its first uploaded log shows up within the hour.
    not_found_max_age_s: float = field(
        default_factory=lambda: float(_optional("KHADBOT_SEARCH_NOT_FOUND_MAX_AGE_S", "3600"))
    )
    # Points one search request reserves: a guild or character lookup or a report listing. Measured
    # (``docs/wcl/search.md``, "Queries and cost"): 1 for each, 1.11 for a guild listing of 15 reports.
    points: float = field(default_factory=lambda: float(_optional("KHADBOT_SEARCH_POINTS", "1.2")))
    # Database points a report listing reserves (``reportData.reports`` and ``Character.recentReports`` are
    # ``[Database Points]`` fields): measured at 1 for each, 15 reports listed.
    database_points: float = field(default_factory=lambda: float(_optional("KHADBOT_SEARCH_DATABASE_POINTS", "1")))

    def __post_init__(self) -> None:
        if self.guild_window_days < 1 or self.max_reports < 1 or self.max_reports > 100:
            raise ValueError("SearchConfig needs a window of at least a day and 1 to 100 reports per search.")
        if self.listing_max_age_s < 0 or self.not_found_max_age_s < 0:
            raise ValueError("SearchConfig's cache ages must not be negative.")
        if self.points < 1 or self.database_points < 0:
            raise ValueError("SearchConfig.points must be at least 1 and database_points not negative.")


_LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")


@dataclass(frozen=True)
class AuthConfig:
    """
    Hosted-mode sign-in with Warcraft Logs, sessions and report access. Local mode has no sign-in and ignores these.
    The WCL client ID and secret are ``WarcraftLogsConfig``'s; the WCL client must list ``redirect_uri`` exactly.
    """

    # Where WCL sends the browser back: this API's /v1/auth/callback, as registered on the WCL client.
    redirect_uri: str = field(
        default_factory=lambda: _optional("KHADBOT_WCL_REDIRECT_URI", "http://localhost:8000/v1/auth/callback")
    )
    # Where a signed-in browser lands: the web app's URL (or a path on this host). A login's ``next`` path is appended.
    post_login_url: str = field(default_factory=lambda: _optional("KHADBOT_POST_LOGIN_URL", "/"))
    # Browser origins allowed to make state-changing requests (the web app). The API's own origin is always allowed.
    web_origins: tuple[str, ...] = field(
        default_factory=lambda: _csv("KHADBOT_WEB_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    )
    # Fernet keys for the stored WCL tokens, newest first; older keys only decrypt (rotation). Secret.
    token_keys: tuple[str, ...] = field(default_factory=lambda: _csv("KHADBOT_TOKEN_KEYS"), repr=False)
    # OAuth scopes sent to WCL's authorize page; empty sends none, as the recorded sign-in did.
    wcl_scope: str = field(default_factory=lambda: _optional("KHADBOT_WCL_SCOPE"))
    session_idle_hours: float = field(default_factory=lambda: float(_optional("KHADBOT_SESSION_IDLE_HOURS", "336")))
    session_max_days: float = field(default_factory=lambda: float(_optional("KHADBOT_SESSION_MAX_DAYS", "30")))
    login_timeout_s: int = 600  # how long a started sign-in may take before its state expires
    # How long a cached report-access answer stands before WCL is asked again: readable on the user's own token, then
    # not readable.
    access_recheck_s: int = field(default_factory=lambda: int(_optional("KHADBOT_ACCESS_RECHECK_S", "3600")))
    access_denied_recheck_s: int = field(
        default_factory=lambda: int(_optional("KHADBOT_ACCESS_DENIED_RECHECK_S", "300"))
    )
    # How long a cached "public" answer stands (the app's token read the report). Six hours, longer than a user-token
    # answer: anyone may read a public report, so the only risk is a log its owner makes private later, which then
    # stays readable here for up to this long; a private report is never served on a public answer. A guild search
    # checks each listed report once per caller, so this keeps an evening of searches from re-checking every night.
    access_public_recheck_s: int = field(
        default_factory=lambda: int(_optional("KHADBOT_ACCESS_PUBLIC_RECHECK_S", "21600"))
    )

    @property
    def cookie_secure(self) -> bool:
        """Cookies are ``Secure`` unless the API itself is served on plain-HTTP localhost."""
        return not is_local_http(self.redirect_uri)

    @property
    def api_origin(self) -> str:
        """The scheme and host of ``redirect_uri``: this API's own origin."""
        scheme, _, rest = self.redirect_uri.partition("://")
        return f"{scheme}://{rest.split('/', 1)[0]}"


def is_local_http(url: str) -> bool:
    """Whether ``url`` is plain HTTP on this machine (localhost, 127.0.0.1 or [::1]): the only place Secure cookies may be off."""
    if not url.startswith("http://"):
        return False
    host = url[len("http://") :].split("/", 1)[0]
    host = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]", 1)[0] + "]"
    return host in _LOCAL_HOSTS


# ---------------------------------------------------------------------------
# Test sessions (development switch)
# ---------------------------------------------------------------------------

_TRUE = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class DevSessionsConfig:
    """
    The gate on test sessions (``auth.dev_sessions``): signed-in users without a Warcraft Logs login, for development
    and tests. Off unless ``KHADBOT_TEST_SESSIONS`` is ``1``, ``true``, ``yes`` or ``on``. Only the local stack's and
    CI's environment files set it; staging sets it only for the load test; production never does.
    """

    enabled: bool = field(default_factory=lambda: _optional("KHADBOT_TEST_SESSIONS").strip().lower() in _TRUE)


@dataclass(frozen=True)
class ReviewConfig:
    """
    Pull reviews on the hosted queue (``jobs/reviews.py``). A review calls a paid model, so each user gets a rolling
    allowance. Findings already cached cost no quota, and reviews that fail or are cancelled are not counted.
    """

    # Reviews one user may start in any rolling 24 hours; 0 allows none (cached findings stay readable).
    per_day: int = field(default_factory=lambda: max(0, int(_optional("KHADBOT_REVIEWS_PER_DAY", "10"))))


@dataclass(frozen=True)
class ApiConfig:
    """Hosted API settings that are not sign-in (``AuthConfig``) or queue (``QueueConfig``) settings."""

    # How often an idle job event stream sends a comment line, and re-reads the job in case a notification was lost.
    sse_keepalive_s: float = field(default_factory=lambda: float(_optional("KHADBOT_SSE_KEEPALIVE_S", "15")))
    # Job event streams one API process keeps open at once; the next one is refused (503 too_many_streams).
    sse_max_streams: int = field(default_factory=lambda: int(_optional("KHADBOT_SSE_MAX_STREAMS", "500")))
    # Ingests opened by signed-out visitors that may be queued, running or waiting for points at once, all visitors
    # together. The visitor allowance limits their points; this limits how many rows and budget entries they hold.
    visitor_max_jobs: int = field(default_factory=lambda: int(_optional("KHADBOT_VISITOR_MAX_JOBS", "20")))
    # The largest request body the API reads (the biggest real one, an ingest request, is a few kilobytes); 0: any.
    max_body_bytes: int = field(default_factory=lambda: int(_optional("KHADBOT_MAX_BODY_BYTES", "65536")))
    # Requests one client address may make per minute; 0 turns the limit off. Unset, it is DEFAULT_RATE_LIMIT_PER_MIN
    # on a real deployment and off on plain-HTTP localhost, where the dev loop and the end-to-end tests run.
    rate_limit_per_min: int | None = field(
        default_factory=lambda: int(v) if (v := _optional("KHADBOT_RATE_LIMIT_PER_MIN").strip()) else None
    )

    DEFAULT_RATE_LIMIT_PER_MIN: ClassVar[int] = 300

    def rate_limit(self, *, local: bool) -> int:
        """The per-minute request limit in force: the setting, else the default off localhost and none on it."""
        if self.rate_limit_per_min is not None:
            return max(0, self.rate_limit_per_min)
        return 0 if local else self.DEFAULT_RATE_LIMIT_PER_MIN


@dataclass(frozen=True)
class AppConfig:
    llm: LLMConfig = field(default_factory=LLMConfig)
    warcraftlogs: WarcraftLogsConfig = field(default_factory=WarcraftLogsConfig)
    blizzard: BlizzardConfig = field(default_factory=BlizzardConfig)
    encounter: EncounterConfig = field(default_factory=EncounterConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    auth: AuthConfig = field(default_factory=AuthConfig)
    dev_sessions: DevSessionsConfig = field(default_factory=DevSessionsConfig)
    queue: QueueConfig = field(default_factory=QueueConfig)
    budget: BudgetConfig = field(default_factory=BudgetConfig)


@dataclass(frozen=True)
class RetentionConfig:
    """
    How long hosted mode keeps what it stores. The bucket's lifecycle rules (``scripts/data/apply_bucket_lifecycle.py``)
    expire ``raw/`` and ``annotated/`` objects; ``events/`` and ``records/`` are not expired. The worker's cleanup job
    deletes records no read-model row references once they are older than ``records_min_age_days``. The worker's row
    prune (``jobs/prune.py``) deletes finished ``jobs`` rows after ``jobs_days``, procrastinate's finished queue jobs
    after ``queue_jobs_days``, expired sessions and sign-in states, the heartbeat rows of workers unseen for
    ``workers_days``, and the rows of reports WCL said are gone ``gone_reports_days`` ago. Local mode keeps everything
    and ignores these.
    """

    raw_days: int = field(default_factory=lambda: int(_optional("KHADBOT_RETENTION_RAW_DAYS", "14")))
    annotated_days: int = field(default_factory=lambda: int(_optional("KHADBOT_RETENTION_ANNOTATED_DAYS", "90")))
    records_min_age_days: int = field(default_factory=lambda: int(_optional("KHADBOT_RECORDS_MIN_AGE_DAYS", "30")))
    # When a worker queues the cleanup (cron, UTC, five fields). Empty turns the schedule off.
    cleanup_cron: str = field(default_factory=lambda: _optional("KHADBOT_RECORDS_CLEANUP_CRON", "17 3 * * *").strip())
    # Days a finished job's ``jobs`` row is kept (at least 1: the review quota counts a day of review jobs).
    jobs_days: int = field(default_factory=lambda: int(_optional("KHADBOT_RETENTION_JOBS_DAYS", "30")))
    # Days a finished procrastinate job (``procrastinate_jobs`` and its events) is kept.
    queue_jobs_days: int = field(default_factory=lambda: int(_optional("KHADBOT_RETENTION_QUEUE_JOBS_DAYS", "30")))
    # Days a dead worker's heartbeat row is kept after it was last seen (at least 1).
    workers_days: int = field(default_factory=lambda: int(_optional("KHADBOT_RETENTION_WORKERS_DAYS", "7")))
    # Days a report WCL said does not exist stays (hidden from lists) before its rows are deleted (at least 1).
    gone_reports_days: int = field(default_factory=lambda: int(_optional("KHADBOT_RETENTION_GONE_REPORTS_DAYS", "30")))
    # When a worker queues the row prune (cron, UTC, five fields). Empty turns the schedule off.
    prune_cron: str = field(default_factory=lambda: _optional("KHADBOT_PRUNE_CRON", "47 3 * * *").strip())

    def __post_init__(self) -> None:
        if self.jobs_days < 1 or self.queue_jobs_days < 1 or self.workers_days < 1 or self.gone_reports_days < 1:
            raise ValueError(
                "RetentionConfig's jobs, queue jobs, workers and gone reports retention must be at least one day."
            )


# ---------------------------------------------------------------------------
# WCL replay (development only)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WclReplayConfig:
    """
    WCL replay, a development switch: with ``directory`` set (``KHADBOT_WCL_REPLAY``, a directory laid out like the
    raw page cache: ``<code>/report.json`` and ``<code>/<fight>/...``), every WCL data request is answered from the
    recorded reports there or refused, and none reaches the network; sign-in still goes to real WCL. Off unless set.

    ``rateLimitData`` comes from a simulated counter of ``limit_per_hour`` points per window of ``reset_s`` seconds.
    ``live_report`` names a recorded report whose recorded fights appear one at a time: one more per metadata request
    when ``live_interval_s`` is 0, else one more every ``live_interval_s`` seconds. ``docs/hosting/configuration.md``, "WCL replay".
    """

    directory: str = field(default_factory=lambda: _optional("KHADBOT_WCL_REPLAY").strip())
    limit_per_hour: float = field(default_factory=lambda: float(_optional("KHADBOT_WCL_REPLAY_LIMIT", "3600")))
    reset_s: float = field(default_factory=lambda: float(_optional("KHADBOT_WCL_REPLAY_RESET_S", "3600")))
    live_report: str = field(default_factory=lambda: _optional("KHADBOT_WCL_REPLAY_LIVE").strip())
    live_interval_s: float = field(default_factory=lambda: float(_optional("KHADBOT_WCL_REPLAY_LIVE_INTERVAL_S", "0")))

    @property
    def enabled(self) -> bool:
        return bool(self.directory)


@dataclass(frozen=True)
class DevEncountersConfig:
    """
    A second encounter root for development (``KHADBOT_DEV_ENCOUNTERS``, laid out like ``config/encounters``), read only
    for the encounters it has a file for, with the cooldown files of a ``registries`` folder beside it for those encounters
    alone. The dev loop points it at the synthetic boss's file. Off unless set; a real
    deployment refuses it (``wiring.dev_encounters``).
    """

    directory: str = field(default_factory=lambda: _optional("KHADBOT_DEV_ENCOUNTERS").strip())


# ---------------------------------------------------------------------------
# Module-level singleton — import this everywhere else in the codebase.
# Instantiation is deferred: importing config.py does NOT read env vars.
# Call get_config() to trigger validation.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LoggingConfig:
    """
    Logging and worker liveness for hosted deployments. Logs are one JSON object per line on stdout; ``text`` gives
    plain lines for a terminal. Each JSON line names the build (``version``, the git SHA the image sets) and the
    deployment (``env``: ``dev``, ``stack``, ``staging``, ``prod``) when they are set. A worker touches
    ``worker_health_file`` and its row in ``worker_heartbeats`` every ``worker_heartbeat_s`` seconds; ``main.py worker
    --check`` (the container health check) fails when the file is older than ``worker_stale_s``, and ``main.py worker
    --list`` shows a row that old as stale.
    """

    log_format: str = field(default_factory=lambda: _optional("KHADBOT_LOG_FORMAT", "json").strip().lower())
    log_level: str = field(default_factory=lambda: _optional("KHADBOT_LOG_LEVEL", "INFO").strip().upper())
    version: str = field(default_factory=lambda: _optional("KHADBOT_VERSION").strip())
    env: str = field(default_factory=lambda: _optional("KHADBOT_ENV").strip())
    worker_health_file: str = field(
        default_factory=lambda: (
            _optional("KHADBOT_WORKER_HEALTH_FILE") or os.path.join(tempfile.gettempdir(), "khadbot-worker.alive")
        )
    )
    worker_heartbeat_s: float = field(default_factory=lambda: float(_optional("KHADBOT_WORKER_HEARTBEAT_S", "10")))
    worker_stale_s: float = field(default_factory=lambda: float(_optional("KHADBOT_WORKER_STALE_S", "60")))


@dataclass(frozen=True)
class ErrorReportingConfig:
    """
    Error reporting for the API and the worker through the Sentry SDK, which Sentry and GlitchTip both accept. Off
    unless ``SENTRY_DSN`` is set. ``SENTRY_TRACES_SAMPLE_RATE`` (0 to 1, default 0) is the share of requests and jobs
    sent as performance traces; 0 sends errors only.
    """

    dsn: str = field(default_factory=lambda: _optional("SENTRY_DSN").strip(), repr=False)
    traces_sample_rate: float = field(default_factory=lambda: float(_optional("SENTRY_TRACES_SAMPLE_RATE") or "0"))

    def __post_init__(self) -> None:
        if not 0 <= self.traces_sample_rate <= 1:
            raise ValueError(f"SENTRY_TRACES_SAMPLE_RATE must be between 0 and 1, not {self.traces_sample_rate}.")

    @property
    def enabled(self) -> bool:
        """True when a DSN is set."""
        return bool(self.dsn)


_config: AppConfig | None = None


def get_config() -> AppConfig:
    global _config
    if _config is None:
        _config = AppConfig()
    return _config


def reset_config() -> None:
    """Force re-read from environment. Used in tests only."""
    global _config
    _config = None
