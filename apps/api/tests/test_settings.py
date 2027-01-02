import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pytest
from aibos_api import core
from aibos_api.app import create_app
from aibos_api.core import settings as settings_module
from aibos_api.core.health import check_database
from aibos_api.core.jobs.port import MAX_PLACES
from aibos_api.core.settings import (
    ENV_FILE,
    Settings,
    WorkerDatabaseUrlMissing,
    load_settings,
)
from aibos_api.modules.integrations.calendar_list import MAX_LIST_DAYS, MAX_LIST_EVENTS
from aibos_api.modules.tools.booking import (
    BOOKING_SECONDS,
    CALENDAR_CALL_SECONDS,
    HORIZON_DAYS,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

SUPABASE = "http://127.0.0.1:54321"
DB_LINE = (
    "DATABASE_URL=postgresql://u:pw-sentinel@127.0.0.1:1/db\n"
    "SUPABASE_URL=http://127.0.0.1:54321\n"
)


async def _database_is_fine() -> None:
    return None


def test_settings_default_env_file_is_repo_root_dotenv() -> None:
    assert ENV_FILE.name == ".env"
    assert (ENV_FILE.parent / ".env.example").is_file()
    assert (ENV_FILE.parent / "pyproject.toml").is_file()


def test_settings_defaults_without_any_file(
    monkeypatch: pytest.MonkeyPatch, database_url: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:54321")
    settings = load_settings(env_file=None)
    assert settings.app_env == "local"
    assert settings.log_level == "INFO"


def test_settings_value_is_read_from_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("APP_ENV=staging\nLOG_LEVEL=ERROR\n" + DB_LINE)
    settings = load_settings(env_file=env_file)
    assert settings.app_env == "staging"
    assert settings.log_level == "ERROR"


def test_settings_environment_overrides_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LOG_LEVEL=ERROR\n" + DB_LINE)
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    assert load_settings(env_file=env_file).log_level == "DEBUG"


def test_settings_ignore_keys_that_belong_to_other_apps(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "ANTHROPIC_API_KEY=k-sentinel\n"
        "SUPABASE_SECRET_KEY=s-sentinel\n"
        "SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_ID=g-sentinel\n"
        "LOG_LEVEL=WARNING\n" + DB_LINE
    )
    settings = load_settings(env_file=env_file)
    assert settings.log_level == "WARNING"
    assert set(settings.model_dump()) == {
        "app_env",
        "log_level",
        "database_url",
        "worker_database_url",
        "api_database_connections",
        "api_spend_gate_connections",
        "api_webhook_connections",
        "supabase_url",
        "calendar_demo",
        "whatsapp_webhook_enabled",
        "whatsapp_sim",
        "whatsapp_app_secret",
        "whatsapp_verify_token",
        "whatsapp_graph_version",
        "whatsapp_graph_send_seconds",
        "whatsapp_graph_connect_seconds",
        "whatsapp_graph_typing_seconds",
        "whatsapp_graph_fake",
        "whatsapp_daily_cap_usd",
        "whatsapp_quiet_gap_seconds",
        "whatsapp_contact_spend_share",
        "whatsapp_contact_parts_per_day",
        "whatsapp_contact_replies_per_day",
        "whatsapp_contact_turns_per_window",
        "whatsapp_contact_window_seconds",
        "whatsapp_contact_day_seconds",
        "whatsapp_reply_max_parts",
        "whatsapp_duplicate_window_seconds",
        "whatsapp_duplicate_min_chars",
        "whatsapp_duplicate_repeats",
        "whatsapp_retry_first_seconds",
        "whatsapp_retry_max_gap_seconds",
        "whatsapp_retry_for_seconds",
        "inbox_page_size",
        "inbox_detail_limit",
        "inbox_bookings_limit",
        "diary_staff_limit",
        "diary_time_off_limit",
        "diary_range_days",
        "diary_free_days",
        "diary_waitlist_limit",
        "diary_days_back",
        "diary_days_ahead",
        "diary_switch_days",
        "diary_switch_events",
        "diary_switch_read_seconds",
        "diary_switch_wait_seconds",
        "diary_switch_list_minutes",
        "diary_switch_batch",
        "diary_switch_copy_seconds",
        "diary_switch_item_seconds",
        "diary_switch_call_seconds",
        "simulation_daily_cap_usd",
        "billing_tick_seconds",
        "calendar_reconcile_tick_seconds",
        "calendar_reconcile_grace_seconds",
        "calendar_reconcile_claims_per_run",
        "calendar_reconcile_businesses_per_tick",
        "calendar_claims_keep_days",
        "calendar_reconcile_delete_margin_seconds",
        "calendar_reconcile_touch_tolerance_seconds",
        "calendar_reconcile_run_seconds",
        "payments_demo",
        "billing_card_return_url",
        "billing_enforcement",
        "llm_platform_daily_cap_usd",
        "llm_spend_window_seconds",
        "llm_platform_per_business_ceiling_usd",
        "llm_spend_read_deadline_seconds",
        "setup_daily_cap_usd",
        "playground_daily_cap_usd",
        "sources_daily_cap_usd",
        "preferences_daily_cap_usd",
        "diary_draft_daily_cap_usd",
        "diary_gift_daily_cap_usd",
        "setup_agent_v2",
        "receptionist_v2",
        "receptionist_v2_effort",
        "receptionist_v2_max_calls",
        "receptionist_v2_max_output_tokens",
        "receptionist_v2_reserve_seconds",
        "connection_credentials_key",
        "google_oauth_client_id",
        "google_oauth_client_secret",
        "google_calendar_redirect_uri",
        "google_calendar_fake",
        "request_body_max_bytes",
        "error_details_max_items",
        "error_details_max_chars",
        "brain_write_rate_limit",
        "brain_write_rate_window_seconds",
        "publish_rate_limit",
        "publish_rate_window_seconds",
        "draft_start_rate_limit",
        "draft_start_rate_window_seconds",
        "max_businesses_per_account",
        "worker_customer_jobs",
        "worker_background_jobs",
        "worker_turns_per_business",
        # T381: the alert mail, the watch and the health address.
        "alert_smtp_host",
        "alert_smtp_port",
        "alert_smtp_user",
        "alert_smtp_password",
        "alert_mail_from",
        "alert_mail_to",
        "alert_smtp_tls",
        "alert_smtp_timeout_seconds",
        "watch_beat_seconds",
        "watch_interval_seconds",
        "watch_lane_silent_seconds",
        "watch_look_stale_seconds",
        "watch_unanswered_seconds",
        "watch_model_window_seconds",
        "watch_model_min_failures",
        "watch_model_failure_share",
        "watch_model_quiet_seconds",
        "watch_spend_near_share",
        "watch_job_failed_window_seconds",
        "watch_reminder_seconds",
        "watch_pickup_max",
        "watch_pickup_limit_per_tick",
        "health_service_key",
        "health_service_cache_seconds",
    }
    assert "sentinel" not in repr(settings)


# T320 (owner, 2026-12-16): every per-contact limit is a setting, each bounded; the
# default, the two edges that load and the first value past each edge that does not.
_CONTACT_LIMITS = [
    ("whatsapp_contact_spend_share", 0.25, 0.01, 1.0, 0.0, 1.01),
    # Its lower edge is 1, but not below one reply's parts (tested apart).
    ("whatsapp_contact_parts_per_day", 60, 4, 1000, 0, 1001),
    ("whatsapp_contact_replies_per_day", 40, 1, 1000, 0, 1001),
    ("whatsapp_contact_turns_per_window", 12, 1, 100, 0, 101),
    ("whatsapp_contact_window_seconds", 600, 10, 3600, 9, 3601),
    ("whatsapp_contact_day_seconds", 86400, 3600, 604800, 3599, 604801),
    ("whatsapp_reply_max_parts", 4, 1, 20, 0, 21),
    ("whatsapp_duplicate_window_seconds", 600, 0, 3600, -1, 3601),
    ("whatsapp_duplicate_min_chars", 20, 1, 1000, 0, 1001),
    ("whatsapp_duplicate_repeats", 2, 1, 10, 0, 11),
]


@pytest.mark.parametrize(
    ("name", "default", "low", "high", "below", "above"), _CONTACT_LIMITS
)
def test_settings_contact_limits_have_their_default_and_are_bounded(
    make_settings: Callable[..., Settings],
    name: str,
    default: float,
    low: float,
    high: float,
    below: float,
    above: float,
) -> None:
    assert getattr(make_settings(), name) == default
    assert getattr(make_settings(**{name: low}), name) == low
    assert getattr(make_settings(**{name: high}), name) == high
    for bad in (below, above):
        with pytest.raises(ValidationError, match=name):
            make_settings(**{name: bad})


def test_settings_contact_limits_are_read_from_the_environment(
    make_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WHATSAPP_CONTACT_TURNS_PER_WINDOW", "5")
    monkeypatch.setenv("WHATSAPP_CONTACT_SPEND_SHARE", "0.5")
    settings = make_settings()
    assert settings.whatsapp_contact_turns_per_window == 5
    assert settings.whatsapp_contact_spend_share == 0.5


def test_settings_refuse_a_parts_limit_below_one_reply(
    make_settings: Callable[..., Settings],
) -> None:
    """With fewer parts a day than one reply may need, no turn could ever start."""
    make_settings(whatsapp_contact_parts_per_day=6, whatsapp_reply_max_parts=6)
    with pytest.raises(ValidationError, match="WHATSAPP_CONTACT_PARTS_PER_DAY"):
        make_settings(whatsapp_contact_parts_per_day=5, whatsapp_reply_max_parts=6)


def test_a_business_s_places_stay_inside_the_database_s_list(
    make_settings: Callable[..., Settings],
) -> None:
    """T379: the setting's top is the last place the enqueue functions accept."""
    assert make_settings().worker_turns_per_business == 3
    for good in (1, MAX_PLACES):
        made = make_settings(worker_turns_per_business=good, worker_customer_jobs=32)
        assert made.worker_turns_per_business == good
    for bad in (0, MAX_PLACES + 1):
        with pytest.raises(ValidationError):
            make_settings(worker_turns_per_business=bad, worker_customer_jobs=32)
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    assert "# WORKER_TURNS_PER_BUSINESS=3" in example


def test_the_worker_s_jobs_at_once_are_bounded_settings(
    make_settings: Callable[..., Settings],
) -> None:
    """T379 (design point 9): 8 customers and 2 background jobs, inside their bounds."""
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    for name, default, low, high in (
        ("worker_customer_jobs", 8, 2, 32),
        ("worker_background_jobs", 2, 1, 16),
    ):
        assert getattr(make_settings(), name) == default
        for good in (low, high):
            made = make_settings(**{name: good, "worker_turns_per_business": 1})
            assert getattr(made, name) == good
        for bad in (low - 1, high + 1):
            with pytest.raises(ValidationError, match=name):
                make_settings(**{name: bad, "worker_turns_per_business": 1})
        assert f"# {name.upper()}={default}" in example


def test_the_api_s_pools_are_bounded_settings(
    make_settings: Callable[..., Settings],
) -> None:
    """T383 (design 9): 12, 2 and 4 connections for one copy, inside their bounds."""
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    for name, default, low, high in (
        ("api_database_connections", 12, 2, 100),
        ("api_spend_gate_connections", 2, 1, 20),
        ("api_webhook_connections", 3, 1, 50),
    ):
        assert getattr(make_settings(), name) == default
        for good in (low, high):
            assert getattr(make_settings(**{name: good}), name) == good
        for bad in (low - 1, high + 1):
            with pytest.raises(ValidationError, match=name):
                make_settings(**{name: bad})
        assert f"# {name.upper()}={default}" in example


def test_one_business_may_never_hold_all_the_customers_jobs(
    make_settings: Callable[..., Settings],
) -> None:
    make_settings(worker_turns_per_business=3, worker_customer_jobs=4)
    with pytest.raises(ValidationError, match="WORKER_TURNS_PER_BUSINESS is not below"):
        make_settings(worker_turns_per_business=3, worker_customer_jobs=3)


def test_the_retry_of_a_failed_turn_is_bounded_settings(
    make_settings: Callable[..., Settings],
) -> None:
    """T381: 30 seconds, up to 8 minutes, for one hour."""
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    for name, default, low, high in (
        ("whatsapp_retry_first_seconds", 30, 5, 300),
        ("whatsapp_retry_max_gap_seconds", 480, 30, 1800),
        ("whatsapp_retry_for_seconds", 3600, 0, 14400),
    ):
        assert getattr(make_settings(), name) == default
        for good in (low, high):
            assert getattr(make_settings(**{name: good}), name) == good
        for bad in (low - 1, high + 1):
            with pytest.raises(ValidationError, match=name):
                make_settings(**{name: bad})
        assert f"# {name.upper()}={default}" in example


def test_env_example_lists_every_contact_limit() -> None:
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    for name, *_ in _CONTACT_LIMITS:
        assert f"# {name.upper()}=" in example, name


def test_settings_setup_daily_cap_defaults_to_half_a_dollar_and_is_bounded(
    make_settings: Callable[..., Settings],
) -> None:
    """T230: the setup interview's daily cap. 0 is allowed (refuses every turn)."""
    assert make_settings().setup_daily_cap_usd == 0.5
    assert make_settings(setup_daily_cap_usd=0).setup_daily_cap_usd == 0
    assert make_settings(setup_daily_cap_usd=100).setup_daily_cap_usd == 100
    for bad in (-0.01, 100.01):
        with pytest.raises(ValidationError, match="setup_daily_cap_usd"):
            make_settings(setup_daily_cap_usd=bad)


def test_the_three_new_per_business_caps_are_bounded_settings(
    make_settings: Callable[..., Settings],
) -> None:
    """T323 (Q3): playground 0.50, sources 0.50 and preferences 0.10, each 0 to 100 (0
    refuses every call); a non-default value is honoured, one past an edge does not
    load, and each is in `.env.example`."""
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    for name, default in (
        ("playground_daily_cap_usd", 0.5),
        ("sources_daily_cap_usd", 0.5),
        ("preferences_daily_cap_usd", 0.1),
        ("diary_draft_daily_cap_usd", 0.1),
        ("diary_gift_daily_cap_usd", 0.01),
    ):
        assert getattr(make_settings(), name) == default
        for good in (0, 100, 0.37):
            assert getattr(make_settings(**{name: good}), name) == good
        for bad in (-0.01, 100.01):
            with pytest.raises(ValidationError, match=name):
                make_settings(**{name: bad})
        assert f"# {name.upper()}=" in example, name


def test_the_platform_cap_and_the_spend_window_are_bounded_settings(
    make_settings: Callable[..., Settings],
) -> None:
    """T323 (ADR-039): the platform's cap is 0 to 100 and the window one hour to a
    week; a non-default value is honoured, a value past an edge does not load."""
    assert make_settings().llm_spend_window_seconds == 86400
    for good in (3600, 604800, 7200):
        assert (
            make_settings(llm_spend_window_seconds=good).llm_spend_window_seconds
            == good
        )
    for bad in (3599, 604801, 0, -1):
        with pytest.raises(ValidationError, match="llm_spend_window_seconds"):
            make_settings(llm_spend_window_seconds=bad)
    for cap in (0, 100, 18.5):
        made = make_settings(llm_platform_daily_cap_usd=cap)
        assert made.platform_cap_usd() == Decimal(str(float(cap)))
    for too_much in (-0.01, 100.01):
        with pytest.raises(ValidationError, match="llm_platform_daily_cap_usd"):
            make_settings(llm_platform_daily_cap_usd=too_much)
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    for name in (
        "LLM_PLATFORM_DAILY_CAP_USD",
        "LLM_SPEND_WINDOW_SECONDS",
        "LLM_PLATFORM_PER_BUSINESS_CEILING_USD",
        "LLM_SPEND_READ_DEADLINE_SECONDS",
    ):
        assert f"# {name}=" in example, name


def test_the_per_business_ceiling_and_the_read_deadline_are_bounded_settings(
    make_settings: Callable[..., Settings],
) -> None:
    """T323 review S1, R2: no number of these lives in code; a ceiling above the
    platform cap is refused at start, naming it."""
    assert make_settings().llm_platform_per_business_ceiling_usd == 5.0
    assert make_settings().llm_spend_read_deadline_seconds == 3.0
    for good in (0, 100, 1.25):
        made = make_settings(llm_platform_per_business_ceiling_usd=good)
        assert made.llm_platform_per_business_ceiling_usd == good
    for bad in (-0.01, 100.01):
        with pytest.raises(ValidationError, match="per_business_ceiling"):
            make_settings(llm_platform_per_business_ceiling_usd=bad)
    for good in (0.5, 30):
        made = make_settings(llm_spend_read_deadline_seconds=good)
        assert made.llm_spend_read_deadline_seconds == good
    for bad in (0, -1, 30.01):
        with pytest.raises(ValidationError, match="read_deadline"):
            make_settings(llm_spend_read_deadline_seconds=bad)
    ok = make_settings(
        llm_platform_daily_cap_usd=4, llm_platform_per_business_ceiling_usd=4
    )
    assert ok.platform_per_business_ceiling_usd() == Decimal("4.0")
    above = make_settings(
        llm_platform_daily_cap_usd=3, llm_platform_per_business_ceiling_usd=3.01
    )
    with pytest.raises(ValueError, match="LLM_PLATFORM_PER_BUSINESS_CEILING_USD"):
        above.platform_per_business_ceiling_usd()
    # the local default cap (5.00) holds the default ceiling (5.00)
    local = make_settings(app_env="local")
    assert local.platform_per_business_ceiling_usd() == Decimal("5.0")


def test_the_platform_cap_has_a_default_only_under_an_explicit_local_env(
    make_settings: Callable[..., Settings],
) -> None:
    """Q1: the real API and worker refuse to start (`platform_cap_usd` raises, naming
    the variable) outside an explicit `APP_ENV=local` with no cap."""
    assert make_settings(app_env="local").platform_cap_usd() == Decimal("5.00")
    for env in ("staging", "production"):
        with pytest.raises(ValueError, match="LLM_PLATFORM_DAILY_CAP_USD"):
            make_settings(app_env=env).platform_cap_usd()
    # `app_env` is "local" by default, but nobody said so: not enough.
    with pytest.raises(ValueError, match="LLM_PLATFORM_DAILY_CAP_USD"):
        make_settings().platform_cap_usd()
    assert make_settings(
        app_env="production", llm_platform_daily_cap_usd=25
    ).platform_cap_usd() == Decimal("25.0")


def test_settings_setup_agent_v2_is_off_by_default_and_read_from_the_environment(
    make_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """T233: the v2 setup agent is opt-in, `SETUP_AGENT_V2=1`."""
    assert make_settings().setup_agent_v2 is False
    assert make_settings(setup_agent_v2=True).setup_agent_v2 is True
    monkeypatch.setenv("SETUP_AGENT_V2", "1")
    assert make_settings().setup_agent_v2 is True


# T344 (ADR-045): the second receptionist. Off by default, local only, every limit a
# bounded setting.
def test_settings_receptionist_v2_is_off_by_default_and_its_limits_are_bounded(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings()
    assert settings.receptionist_v2 is False
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    assert "# RECEPTIONIST_V2=" in example
    for name, default in (
        ("receptionist_v2_effort", "high"),
        ("receptionist_v2_max_calls", 6),
        ("receptionist_v2_max_output_tokens", 8000),
        ("receptionist_v2_reserve_seconds", 5.0),
    ):
        assert getattr(settings, name) == default
        assert f"# {name.upper()}=" in example, name
    for name, inside, outside in (
        ("receptionist_v2_effort", ("low", "medium", "high"), ("xhigh", "max", "")),
        ("receptionist_v2_max_calls", (2, 8), (1, 9)),
        ("receptionist_v2_max_output_tokens", (2000, 16000), (1999, 16001)),
        ("receptionist_v2_reserve_seconds", (1, 15), (0.9, 16)),
    ):
        for good in inside:
            assert getattr(make_settings(**{name: good}), name) == good
        for bad in outside:
            with pytest.raises(ValidationError, match=name):
                make_settings(**{name: bad})


def test_settings_receptionist_v2_needs_an_explicit_local_app_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    base = (
        "DATABASE_URL=postgresql://u:pw@127.0.0.1:1/db\n"
        "SUPABASE_URL=http://127.0.0.1:54321\n"
    )
    for var in ("APP_ENV", "RECEPTIONIST_V2", "DATABASE_URL", "SUPABASE_URL"):
        monkeypatch.delenv(var, raising=False)

    def load(extra: str) -> Settings:
        env = tmp_path / ".env"
        env.write_text(base + extra)
        return load_settings(env_file=env)

    assert load("RECEPTIONIST_V2=1\nAPP_ENV=local\n").receptionist_v2 is True
    for extra in (
        "RECEPTIONIST_V2=1\n",  # APP_ENV left at its default: hosted stacks
        "RECEPTIONIST_V2=1\nAPP_ENV=staging\n",
        "RECEPTIONIST_V2=1\nAPP_ENV=production\n",
    ):
        with pytest.raises(ValidationError) as caught:
            load(extra)
        assert "RECEPTIONIST_V2" in str(caught.value)
        assert "APP_ENV=local" in str(caught.value)


def test_settings_reject_an_unknown_log_level(
    make_settings: Callable[..., Settings],
) -> None:
    with pytest.raises(ValidationError, match="log_level"):
        make_settings(log_level="CHATTY")


def test_settings_log_level_warning_suppresses_info_access_lines(
    make_app: Callable[..., FastAPI],
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    client = TestClient(make_app(log_level="WARNING"))
    assert client.get("/health").status_code == 200
    assert logged() == []


def test_settings_log_level_info_writes_one_json_access_line(
    make_app: Callable[..., FastAPI],
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    client = TestClient(make_app(log_level="INFO"))
    client.get("/health")
    assert [x["logger"] for x in logged()] == ["aibos_api.access"]


def test_settings_create_app_reads_the_root_env_file_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    # Fails if `load_settings()` stops defaulting to ENV_FILE, or if `create_app()`
    # builds `Settings()` itself instead of calling `load_settings()`.
    env_file = tmp_path / ".env"
    env_file.write_text(
        "LOG_LEVEL=WARNING\nAPP_ENV=from-root-file\nLLM_PLATFORM_DAILY_CAP_USD=5\n"
        + DB_LINE
    )
    monkeypatch.setattr(settings_module, "ENV_FILE", env_file)
    app = create_app()
    assert app.state.settings.app_env == "from-root-file"
    app.dependency_overrides[check_database] = _database_is_fine
    TestClient(app).get("/health")
    assert logged() == []


def test_settings_log_level_env_var_reaches_the_access_log_filter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    database_url: str,
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    monkeypatch.setattr(settings_module, "ENV_FILE", tmp_path / "missing.env")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:54321")
    monkeypatch.setenv("LLM_PLATFORM_DAILY_CAP_USD", "5")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    quiet = create_app()
    quiet.dependency_overrides[check_database] = _database_is_fine
    TestClient(quiet).get("/health")
    assert logged() == []
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    loud = create_app()
    loud.dependency_overrides[check_database] = _database_is_fine
    TestClient(loud).get("/health")
    assert [x["logger"] for x in logged()] == ["aibos_api.access"]


def test_settings_a_rejected_value_is_not_printed_in_the_error(
    tmp_path: Path,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LOG_LEVEL=pw-SENTINEL\n" + DB_LINE)
    with pytest.raises(ValidationError) as excinfo:
        load_settings(env_file=env_file)
    assert "log_level" in str(excinfo.value).lower()
    assert "pw-SENTINEL" not in str(excinfo.value)
    assert "pw-SENTINEL" not in repr(excinfo.value)


# T104 changes this test on purpose: the word "anthropic" may appear in exactly these
# three files and nowhere else. `modules/llm/settings.py` declares `ANTHROPIC_API_KEY`
# (a SecretStr with no value of its own, checked in `apps/api/tests/llm`);
# `modules/llm/_claude.py` is the only file that imports the SDK; `core/logs.py` names
# the SDK's logger so that it can cap it (it logs whole prompts at DEBUG). Every other
# file is still held to the old rule, and these three to it for every other word.
_ANTHROPIC_ALLOWED = frozenset(
    {"modules/llm/settings.py", "modules/llm/_claude.py", "core/logs.py"}
)


def test_settings_source_declares_no_secret_key_fields() -> None:
    # The API has no use for these yet (invariant 3), except the files above.
    forbidden = re.compile(
        r"secret_key|publishable|anthropic|service_role", re.IGNORECASE
    )
    source_root = Path(core.__file__).resolve().parents[1]
    offenders = [
        relative
        for path in source_root.rglob("*.py")
        if (relative := path.relative_to(source_root).as_posix())
        and forbidden.search(path.read_text())
        and relative not in _ANTHROPIC_ALLOWED
    ]
    assert offenders == []
    # The exemption is only for that one word: these files hold none of the others.
    other = re.compile(r"secret_key|publishable|service_role", re.IGNORECASE)
    assert [
        relative
        for relative in sorted(_ANTHROPIC_ALLOWED)
        if (source_root / relative).exists()
        and other.search((source_root / relative).read_text())
    ] == []


# --- WORKER_DATABASE_URL (T043): optional, secret, checked when set ------------------


def test_settings_worker_database_url_is_not_required_and_says_so_when_asked_for() -> (
    None
):
    settings = Settings(
        database_url=SecretStr("postgresql://u:pw@h:5/db"), supabase_url=SUPABASE
    )
    assert settings.worker_database_url.get_secret_value() == ""
    with pytest.raises(WorkerDatabaseUrlMissing) as excinfo:
        settings.worker_engine_url  # noqa: B018 - the property raises
    assert "WORKER_DATABASE_URL" in str(excinfo.value)
    assert "make up" in str(excinfo.value)


def test_settings_worker_database_url_is_read_normalised_and_never_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw-api@h:5/db")
    monkeypatch.setenv("SUPABASE_URL", SUPABASE)
    monkeypatch.setenv("WORKER_DATABASE_URL", "postgresql://w:pw-sentinel@h:5/db")
    settings = load_settings(env_file=None)
    assert settings.worker_engine_url.drivername == "postgresql+psycopg"
    assert settings.worker_engine_url.username == "w"
    assert "pw-sentinel" not in repr(settings) + str(settings.model_dump())
    assert "pw-sentinel" not in repr(settings.worker_engine_url)
    assert "pw-sentinel" not in settings.model_dump_json()


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("mysql://u:pw-sentinel@h/db", "only postgresql://"),
        ("postgresql://u:pw-sentinel@x@h/db", "not a valid postgresql://"),
    ],
)
def test_settings_worker_database_url_a_bad_value_names_the_variable_and_hides_it(
    monkeypatch: pytest.MonkeyPatch, value: str, text: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw@h:5/db")
    monkeypatch.setenv("WORKER_DATABASE_URL", value)
    with pytest.raises(ValidationError) as excinfo:
        load_settings(env_file=None)
    shown = str(excinfo.value)
    assert "WORKER_DATABASE_URL" in shown
    assert text in shown
    assert "pw-sentinel" not in shown


# --- DATABASE_URL: required, secret, normalised -------------------------------------


def test_settings_database_url_missing_names_the_variable_and_make_up() -> None:
    with pytest.raises(ValidationError) as excinfo:
        Settings()
    text = str(excinfo.value)
    assert "DATABASE_URL" in text
    assert "make up" in text


@pytest.mark.parametrize("value", ["", "   "])
def test_settings_database_url_empty_names_the_variable_and_make_up(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", value)
    with pytest.raises(ValidationError) as excinfo:
        load_settings(env_file=None)
    text = str(excinfo.value)
    assert "DATABASE_URL" in text
    assert "make up" in text


@pytest.mark.parametrize(
    "value",
    [
        "mysql://u:pw-sentinel@h/db",
        "postgresql+asyncpg://u:pw-sentinel@h/db",
        "sqlite:///pw-sentinel.db",
    ],
)
def test_settings_database_url_wrong_scheme_says_only_postgresql_and_hides_value(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    # Through the environment, so the input is a plain string (a `SecretStr` input
    # would hide itself and this test would pass even with the input shown).
    monkeypatch.setenv("DATABASE_URL", value)
    with pytest.raises(ValidationError) as excinfo:
        load_settings(env_file=None)
    text = str(excinfo.value)
    assert "only postgresql://" in text
    assert "pw-sentinel" not in text
    assert "pw-sentinel" not in repr(excinfo.value)


@pytest.mark.parametrize(
    "value",
    [
        "pw-sentinel",  # no scheme at all
        "postgresql://u:pw-sentinel@h:not-a-port/db",
        "postgresql://u:pw-sentinel@[::1/db",
    ],
)
def test_settings_database_url_malformed_does_not_print_the_value(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    # S1 follow-through: Pydantic echoes `input_value` unless it is hidden.
    monkeypatch.setenv("DATABASE_URL", value)
    with pytest.raises(ValidationError) as excinfo:
        load_settings(env_file=None)
    assert "DATABASE_URL" in str(excinfo.value)
    assert "pw-sentinel" not in str(excinfo.value)
    assert "pw-sentinel" not in repr(excinfo.value)


@pytest.mark.parametrize("scheme", ["postgresql://", "postgresql+psycopg://"])
def test_settings_database_url_both_schemes_use_the_psycopg_driver(
    scheme: str,
) -> None:
    settings = Settings(
        database_url=SecretStr(f"{scheme}u:pw%40x@db.local:5432/app"),
        supabase_url=SUPABASE,
    )
    url = settings.engine_url
    assert url.drivername == "postgresql+psycopg"
    assert (url.username, url.password) == ("u", "pw@x")
    assert (url.host, url.port, url.database) == ("db.local", 5432, "app")


def test_settings_database_url_password_is_absent_from_every_text_form() -> None:
    settings = Settings(
        database_url=SecretStr("postgresql://u:pw-sentinel@h:5/db"),
        supabase_url=SUPABASE,
    )
    forms = [
        repr(settings),
        str(settings),
        str(settings.model_dump()),
        str(settings.model_dump(mode="json")),
        settings.model_dump_json(),
        repr(settings.database_url),
    ]
    for text in forms:
        assert "pw-sentinel" not in text
    assert "pw-sentinel" in settings.database_url.get_secret_value()


def test_settings_database_url_is_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw-sentinel@h:5/db")
    monkeypatch.setenv("SUPABASE_URL", SUPABASE)
    settings = load_settings(env_file=None)
    assert settings.engine_url.host == "h"


def test_settings_database_url_the_app_does_not_start_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings_module, "ENV_FILE", tmp_path / "missing.env")
    with pytest.raises(ValidationError, match="make up"):
        create_app()


@pytest.mark.parametrize(
    "value",
    [
        "postgresql://u:pwhead@pw-tail-sentinel@127.0.0.1:1/db",  # unencoded "@"
        "postgresql://u:pw@bad host/db",
        "postgresql://u:pw@h1,pw-tail-sentinel/db",
    ],
)
def test_settings_database_url_a_password_tail_in_the_host_is_refused_unprinted(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", value)
    with pytest.raises(ValidationError) as excinfo:
        load_settings(env_file=None)
    text = str(excinfo.value)
    assert "not a valid postgresql:// URL" in text
    assert "pw-tail-sentinel" not in text
    assert "pw-tail-sentinel" not in repr(excinfo.value)


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "[::1]", "localhost", "db", "my_db-1", "host.docker.internal"]
)
def test_settings_database_url_ordinary_hosts_are_accepted(host: str) -> None:
    settings = Settings(
        database_url=SecretStr(f"postgresql://u:pw@{host}:5432/db"),
        supabase_url=SUPABASE,
    )
    assert settings.engine_url.host == host.strip("[]")


# --- SUPABASE_URL: required, a bare http(s) origin, the issuer and JWKS URL derive --


def _load_with_supabase_url(monkeypatch: pytest.MonkeyPatch, value: str) -> Settings:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw-sentinel@h:5/db")
    monkeypatch.setenv("SUPABASE_URL", value)
    return load_settings(env_file=None)


def test_settings_supabase_url_missing_names_the_variable_and_make_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw-sentinel@h:5/db")
    with pytest.raises(ValidationError) as excinfo:
        load_settings(env_file=None)
    text = str(excinfo.value)
    assert "SUPABASE_URL" in text
    assert "make up" in text


@pytest.mark.parametrize("value", ["", "   "])
def test_settings_supabase_url_empty_names_the_variable_and_make_up(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    with pytest.raises(ValidationError) as excinfo:
        _load_with_supabase_url(monkeypatch, value)
    text = str(excinfo.value)
    assert "SUPABASE_URL" in text
    assert "make up" in text


@pytest.mark.parametrize(
    "value",
    [
        "ftp://host-sentinel:21",  # a scheme that is not http or https
        "file:///host-sentinel/etc",
        "host-sentinel:54321",  # no scheme
        "http://user-sentinel:pw-sentinel@host-sentinel:54321",  # userinfo
        "http://user-sentinel@host-sentinel:54321",
        "http://host-sentinel:54321?k=q-sentinel",  # a query
        "http://host-sentinel:54321/?k=q-sentinel",
        "http://host-sentinel:54321?",
        "http://host-sentinel:54321#f-sentinel",  # a fragment
        "http://host-sentinel:54321/#",
        "http://host-sentinel:54321/auth/v1",  # a path
        "http://host-sentinel:54321//",
        "http://host-sentinel:notaport",
        "http:///path-sentinel",  # no host
    ],
)
def test_settings_supabase_url_bad_values_are_refused_and_never_printed(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    with pytest.raises(ValidationError) as excinfo:
        _load_with_supabase_url(monkeypatch, value)
    for text in (str(excinfo.value), repr(excinfo.value)):
        assert "SUPABASE_URL" in text
        assert "sentinel" not in text


@pytest.mark.parametrize(
    ("value", "origin"),
    [
        ("http://127.0.0.1:54321", "http://127.0.0.1:54321"),
        ("http://127.0.0.1:54321/", "http://127.0.0.1:54321"),
        ("https://abc.supabase.co", "https://abc.supabase.co"),
        ("  http://localhost:54321/  ", "http://localhost:54321"),
    ],
)
def test_settings_supabase_url_derives_the_issuer_and_jwks_url_without_a_doubled_slash(
    monkeypatch: pytest.MonkeyPatch, value: str, origin: str
) -> None:
    settings = _load_with_supabase_url(monkeypatch, value)
    assert settings.supabase_issuer == f"{origin}/auth/v1"
    assert settings.supabase_jwks_url == f"{origin}/auth/v1/.well-known/jwks.json"


def test_settings_billing_tick_defaults_to_five_minutes_and_is_bounded(
    make_settings: Callable[..., Settings],
) -> None:
    """T455: how often the worker looks for a period to close (seconds, 1 to 86400)."""
    assert make_settings().billing_tick_seconds == 300
    assert make_settings(billing_tick_seconds=1).billing_tick_seconds == 1
    assert make_settings(billing_tick_seconds=86400).billing_tick_seconds == 86400
    for bad in (0, 0.5, 86401):
        with pytest.raises(ValidationError, match="billing_tick_seconds"):
            make_settings(billing_tick_seconds=bad)


# T331: the calendar reconciler's limits are settings, each bounded: the default,
# the two edges that load and the first value past each edge that does not.
_RECONCILE_LIMITS = [
    ("calendar_reconcile_tick_seconds", 300, 30, 86400, 29, 86401),
    ("calendar_reconcile_grace_seconds", 600, 120, 86400, 119, 86401),
    ("calendar_reconcile_claims_per_run", 20, 1, 200, 0, 201),
    ("calendar_reconcile_businesses_per_tick", 100, 1, 1000, 0, 1001),
    ("calendar_claims_keep_days", 30, 16, 365, 15, 366),
    ("calendar_reconcile_delete_margin_seconds", 30, 15, 45, 14, 46),
    ("calendar_reconcile_touch_tolerance_seconds", 10, 1, 60, 0, 61),
    ("calendar_reconcile_run_seconds", 60, 10, 600, 9, 601),
]
# T354: the same for a move between Google and our own diary.
_SWITCH_LIMITS = [
    ("diary_switch_days", 180, 30, MAX_LIST_DAYS, 29, MAX_LIST_DAYS + 1),
    ("diary_switch_events", 500, 10, MAX_LIST_EVENTS, 9, MAX_LIST_EVENTS + 1),
    ("diary_switch_read_seconds", 20, 5, 20, 4, 21),
    ("diary_switch_wait_seconds", 10, 1, 10, 0, 11),
    ("diary_switch_list_minutes", 60, 5, 240, 4, 241),
    ("diary_switch_batch", 5, 1, 20, 0, 21),
    ("diary_switch_copy_seconds", 15, 1, 30, 0, 31),
    ("diary_switch_item_seconds", 20, 10, 30, 9, 31),
    ("diary_switch_call_seconds", 10, 3, 10, 2, 11),
]


@pytest.mark.parametrize(
    ("name", "default", "low", "high", "below", "above"),
    [*_RECONCILE_LIMITS, *_SWITCH_LIMITS],
)
def test_settings_reconcile_and_switch_limits_have_their_default_and_are_bounded(
    make_settings: Callable[..., Settings],
    name: str,
    default: float,
    low: float,
    high: float,
    below: float,
    above: float,
) -> None:
    assert getattr(make_settings(), name) == default
    assert getattr(make_settings(**{name: low}), name) == low
    assert getattr(make_settings(**{name: high}), name) == high
    for bad in (below, above):
        with pytest.raises(ValidationError, match=name):
            make_settings(**{name: bad})


def test_env_example_lists_every_reconcile_and_switch_limit() -> None:
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    for name, default, *_ in [*_RECONCILE_LIMITS, *_SWITCH_LIMITS]:
        assert f"# {name.upper()}={default}\n" in example, name


def test_the_longest_switch_request_ends_before_the_page_stops_waiting() -> None:
    """At the tops of the settings too: a press waits for a booking and then reads
    Google at most three times, and a batch may begin its last appointment at its end.
    An appointment has room for a call."""
    top = {name: high for name, _, _, high, *_ in _SWITCH_LIMITS}
    low = {name: low for name, _, low, *_ in _SWITCH_LIMITS}
    page = (ENV_FILE.parent / "apps/web/src/api/diary-switch.ts").read_text("utf-8")
    waits = re.search(r"SWITCH_TIMEOUT_MS = ([\d_]+);", page)
    assert waits is not None
    seconds = int(waits[1].replace("_", "")) / 1000
    press = top["diary_switch_wait_seconds"] + 3 * top["diary_switch_read_seconds"]
    batch = top["diary_switch_copy_seconds"] + top["diary_switch_item_seconds"]
    assert max(press, batch) <= seconds - 5
    assert low["diary_switch_item_seconds"] >= top["diary_switch_call_seconds"]


def test_the_reconcile_bounds_sit_inside_what_the_code_and_the_sql_accept() -> None:
    """A legal set of settings can never crash the job: every bound is inside what
    `ReconcilePolicy` accepts and what `private.calendar_claims_due` accepts (its bounds
    are copied here from the migration: grace 61 to 86400, keep age above the grace and
    at most 31536000, max 1 to 1000)."""
    fields = Settings.model_fields

    def edges(name: str) -> tuple[float, float]:
        meta = fields[name].metadata
        low = next(m.ge for m in meta if hasattr(m, "ge"))
        high = next(m.le for m in meta if hasattr(m, "le"))
        return low, high

    grace_low, grace_high = edges("calendar_reconcile_grace_seconds")
    assert grace_low > BOOKING_SECONDS and grace_low >= 61 and grace_high <= 86400
    keep_low, keep_high = edges("calendar_claims_keep_days")
    # Its slot has ended: the booking horizon and a margin; always above the grace.
    assert keep_low == HORIZON_DAYS + 2 and keep_high * 86400 <= 31536000
    assert keep_low * 86400 > grace_high
    margin_low, margin_high = edges("calendar_reconcile_delete_margin_seconds")
    assert CALENDAR_CALL_SECONDS <= margin_low and margin_high < BOOKING_SECONDS
    tolerance_low, tolerance_high = edges("calendar_reconcile_touch_tolerance_seconds")
    assert tolerance_low > 0 and tolerance_high < 120  # far below the grace
    run_low, _ = edges("calendar_reconcile_run_seconds")
    assert run_low >= CALENDAR_CALL_SECONDS  # at least one calendar call
    _, per_tick_high = edges("calendar_reconcile_businesses_per_tick")
    assert per_tick_high <= 1000
    _, per_run_high = edges("calendar_reconcile_claims_per_run")
    assert per_run_high <= 1000


def test_settings_billing_enforcement_is_off_unless_shadow_and_never_enforce(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T458: `off` (unset) or `shadow`; anything else, `enforce` included, is refused at
    load and the message names the variable."""
    base = (
        "DATABASE_URL=postgresql://u:pw@127.0.0.1:1/db\n"
        "SUPABASE_URL=http://127.0.0.1:54321\n"
    )
    for var in ("BILLING_ENFORCEMENT", "DATABASE_URL", "SUPABASE_URL"):
        monkeypatch.delenv(var, raising=False)

    def load(extra: str) -> Settings:
        env = tmp_path / ".env"
        env.write_text(base + extra)
        return load_settings(env_file=env)

    assert load("").billing_enforcement == "off"
    assert load("BILLING_ENFORCEMENT=off\n").billing_enforcement == "off"
    assert load("BILLING_ENFORCEMENT=shadow\n").billing_enforcement == "shadow"
    for bad in ("enforce", "on", "SHADOW", "Shadow", ""):
        with pytest.raises(ValidationError, match="billing_enforcement"):
            load(f"BILLING_ENFORCEMENT={bad}\n")


def test_settings_payments_demo_needs_an_explicit_local_app_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T457: the demo payment gateway needs an explicit local stack (CALENDAR_DEMO)."""
    base = (
        "DATABASE_URL=postgresql://u:pw@127.0.0.1:1/db\n"
        "SUPABASE_URL=http://127.0.0.1:54321\n"
    )
    for var in ("APP_ENV", "PAYMENTS_DEMO", "DATABASE_URL", "SUPABASE_URL"):
        monkeypatch.delenv(var, raising=False)

    def load(extra: str) -> Settings:
        env = tmp_path / ".env"
        env.write_text(base + extra)
        return load_settings(env_file=env)

    assert load("").payments_demo is False
    assert load("PAYMENTS_DEMO=1\nAPP_ENV=local\n").payments_demo is True
    for extra in (
        "PAYMENTS_DEMO=1\n",  # APP_ENV left at its default: hosted stacks never set it
        "PAYMENTS_DEMO=1\nAPP_ENV=staging\n",
        "PAYMENTS_DEMO=1\nAPP_ENV=production\n",
    ):
        with pytest.raises(ValidationError) as caught:
            load(extra)
        assert "APP_ENV=local" in str(caught.value)
    monkeypatch.setenv("PAYMENTS_DEMO", "1")
    with pytest.raises(ValidationError):
        load("")


# T318 (owner rule: no limit as a code constant): Meta's Graph API, its version and its
# timeouts are bounded settings.
_GRAPH_LIMITS = [
    ("whatsapp_graph_send_seconds", 10.0, 1, 15, 0.99, 15.01),
    ("whatsapp_graph_connect_seconds", 3.0, 0.5, 10, 0.49, 10.01),
    # T326: the typing indicator's own short deadline (best effort).
    ("whatsapp_graph_typing_seconds", 3.0, 0.5, 10, 0.49, 10.01),
]


@pytest.mark.parametrize(
    ("name", "default", "low", "high", "below", "above"), _GRAPH_LIMITS
)
def test_settings_graph_timeouts_have_their_default_and_are_bounded(
    make_settings: Callable[..., Settings],
    name: str,
    default: float,
    low: float,
    high: float,
    below: float,
    above: float,
) -> None:
    assert getattr(make_settings(), name) == default
    # the connect part may not pass the whole send's deadline (tested apart): the
    # lowest connect time lets the send's own edge be tried
    keep = {"whatsapp_graph_connect_seconds": 0.5} if "send" in name else {}
    assert getattr(make_settings(**{**keep, name: low}), name) == low
    assert getattr(make_settings(**{**keep, name: high}), name) == high
    for bad in (below, above):
        with pytest.raises(ValidationError, match=name):
            make_settings(**{**keep, name: bad})


def test_the_graph_send_deadline_stays_under_the_time_a_turn_waits_to_recover() -> None:
    """A send still in flight must have given up before `RECOVER_AFTER_SECONDS`, when
    another job may recover the turn (ADR-031 decision 4). The setting's top edge is
    the bound."""
    from aibos_api.modules.channels.jobs import RECOVER_AFTER_SECONDS

    top = Settings.model_fields["whatsapp_graph_send_seconds"]
    assert max(m.le for m in top.metadata if hasattr(m, "le")) < RECOVER_AFTER_SECONDS


def test_settings_refuse_a_connect_time_above_the_whole_send(
    make_settings: Callable[..., Settings],
) -> None:
    make_settings(whatsapp_graph_send_seconds=2, whatsapp_graph_connect_seconds=2)
    with pytest.raises(ValidationError, match="WHATSAPP_GRAPH_CONNECT_SECONDS"):
        make_settings(whatsapp_graph_send_seconds=2, whatsapp_graph_connect_seconds=3)


def test_the_graph_version_is_a_setting_and_only_a_version(
    make_settings: Callable[..., Settings],
) -> None:
    assert make_settings().whatsapp_graph_version == "v25.0"
    assert make_settings(whatsapp_graph_version="v26.0").whatsapp_graph_version == (
        "v26.0"
    )
    for bad in ("25.0", "v25", "v25.0/../x", "v25.0?x=1", "", "v2.55"):
        with pytest.raises(ValidationError, match="whatsapp_graph_version"):
            make_settings(whatsapp_graph_version=bad)


def test_the_fake_graph_loads_only_on_a_stack_that_says_it_is_local(
    make_settings: Callable[..., Settings],
) -> None:
    assert make_settings(app_env="local", whatsapp_graph_fake=True)
    with pytest.raises(ValidationError, match="WHATSAPP_GRAPH_FAKE"):
        make_settings(app_env="production", whatsapp_graph_fake=True)
    with pytest.raises(ValidationError, match="WHATSAPP_GRAPH_FAKE"):
        make_settings(whatsapp_graph_fake=True)  # app_env was not given: not "says so"


@pytest.mark.anyio
async def test_the_apps_graph_client_is_the_permissive_fake_only_when_the_flag_is_on(
    make_settings: Callable[..., Settings],
) -> None:
    """T318 step 4: `WHATSAPP_GRAPH_FAKE` is what e2e reaches each outcome through; off,
    the app holds a real client that never reads the proxy variables."""
    from aibos_api.app import create_app

    on = create_app(make_settings(app_env="local", whatsapp_graph_fake=True))
    answer = await on.state.graph_http.get(
        "https://graph.facebook.com/v25.0/104000012345678",
        headers={"Authorization": "Bearer fake-token"},
    )
    assert answer.status_code == 200 and answer.json()["verified_name"] == "Fake Salon"
    off = create_app(make_settings())
    assert off.state.graph_http.trust_env is False


def test_env_example_lists_the_graph_settings() -> None:
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    for name in (
        "WHATSAPP_GRAPH_VERSION",
        "WHATSAPP_GRAPH_SEND_SECONDS",
        "WHATSAPP_GRAPH_CONNECT_SECONDS",
        "WHATSAPP_GRAPH_TYPING_SECONDS",
        "WHATSAPP_GRAPH_FAKE",
    ):
        assert f"# {name}=" in example, name
