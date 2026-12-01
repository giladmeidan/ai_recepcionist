"""The business service and its routes (T008), hermetic: a fake session, no database.

The database half (migration, policies, grants, real tokens) is `tests/integration/
test_businesses.py`. Here: the input rules (criterion 10), the role check (14), the
view, the create statements, the one-statement context with its timeout (17) and the
401 on every new route (15).
"""

import json
import uuid
import zoneinfo
from collections.abc import Iterator
from datetime import UTC, datetime
from importlib import metadata
from importlib.resources import files
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.identity import _auth_context, businesses
from aibos_api.modules.identity.businesses import (
    Category,
    CreateBusinessRequest,
    Role,
    known_time_zones,
    require_role,
)
from aibos_api.modules.identity.service import UserContext
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

USER_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
BUSINESS_ID = uuid.UUID("33333333-3333-4333-8333-333333333333")
ALL_ROLES = frozenset(Role)
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def good(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "סלון דנה",
        "time_zone": "Asia/Jerusalem",
        "category": "hair_salon",
    }
    for key, value in changes.items():
        if value is ...:
            body.pop(key)
        else:
            body[key] = value
    return body


# --- criterion 10: what the create input accepts and refuses ---------------


def test_businesses_input_a_trimmed_hebrew_name_is_accepted() -> None:
    data = CreateBusinessRequest.model_validate(good(name="  סלון דנה  "))
    assert data.name == "סלון דנה"
    assert data.time_zone == "Asia/Jerusalem"
    assert data.category is Category.HAIR_SALON


@pytest.mark.parametrize(
    "name", ["סלון 2", "L'Oréal – Salon", "Dana's  Hair", "ש" * 120]
)
def test_businesses_input_ordinary_names_are_accepted(name: str) -> None:
    assert CreateBusinessRequest.model_validate(good(name=name)).name == name


def test_businesses_input_a_120_character_hebrew_name_is_accepted() -> None:
    name = "ש" * 120
    assert CreateBusinessRequest.model_validate(good(name=name)).name == name


@pytest.mark.parametrize(
    "zone",
    [
        "UTC",
        "Etc/UTC",
        "Europe/London",
        "Asia/Jerusalem",
        "America/Argentina/Buenos_Aires",
    ],
)
def test_businesses_input_known_time_zones_are_accepted(zone: str) -> None:
    assert CreateBusinessRequest.model_validate(good(time_zone=zone)).time_zone == zone


@pytest.mark.parametrize("category", [c.value for c in Category])
def test_businesses_input_each_category_is_accepted(category: str) -> None:
    assert CreateBusinessRequest.model_validate(good(category=category)).category == (
        category
    )


BAD_BODIES: list[tuple[str, dict[str, Any]]] = [
    ("missing name", good(name=...)),
    ("empty name", good(name="")),
    ("spaces only", good(name="   ")),
    ("121 characters", good(name="x" * 121)),
    ("newline", good(name="a\nb")),
    ("trailing newline", good(name="a\n")),
    ("tab", good(name="a\tb")),
    ("NUL", good(name="a\x00b")),
    ("lone surrogate", good(name="a\ud800b")),
    ("name is a number", good(name=3)),
    ("name is null", good(name=None)),
    # Invisible and bidi characters, and a name with nothing to read (review C3, S6).
    ("zero-width space", good(name="\u200b")),
    ("byte order mark", good(name="\ufeff")),
    ("left-to-right mark", good(name="\u200ea")),
    ("bidi override", good(name="\u202eevil")),
    ("bidi isolate", good(name="a\u2066b")),
    ("line separator", good(name="a\u2028b")),
    ("paragraph separator", good(name="a\u2029b")),
    ("no letter or digit", good(name="!!!")),
    ("dashes and dots", good(name=" - . ")),
    ("name is a list", good(name=["x"])),
    ("missing time zone", good(time_zone=...)),
    ("empty zone", good(time_zone="")),
    ("misspelt zone", good(time_zone="Asia/Jeruslem")),
    ("lower-case zone", good(time_zone="asia/jerusalem")),
    ("offset", good(time_zone="+02:00")),
    ("GMT offset with space", good(time_zone="GMT+2 ")),
    ("leading space", good(time_zone=" Asia/Jerusalem")),
    ("trailing space", good(time_zone="Asia/Jerusalem ")),
    ("path", good(time_zone="../../etc/passwd")),
    ("200 characters", good(time_zone="x" * 200)),
    ("zone is null", good(time_zone=None)),
    # The zone policy (T008 review C4, Q8): UTC or Area/Location, no placeholder, no
    # region-less names, no offset zones.
    ("placeholder zone", good(time_zone="Factory")),
    ("EST", good(time_zone="EST")),
    ("GMT", good(time_zone="GMT")),
    ("Israel without area", good(time_zone="Israel")),
    ("Etc offset", good(time_zone="Etc/GMT+2")),
    ("zone is a number", good(time_zone=3)),
    ("missing category", good(category=...)),
    ("empty category", good(category="")),
    ("wrong case", good(category="Hair_Salon")),
    ("unknown category", good(category="clinic")),
    ("category is null", good(category=None)),
    ("extra id", {**good(), "id": str(BUSINESS_ID)}),
    ("extra created_by", {**good(), "created_by": str(USER_ID)}),
    ("extra role", {**good(), "role": "owner"}),
]


@pytest.mark.parametrize(
    "body", [b for _, b in BAD_BODIES], ids=[n for n, _ in BAD_BODIES]
)
def test_businesses_input_bad_bodies_are_refused(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CreateBusinessRequest.model_validate(body)


def test_businesses_input_the_zone_check_is_a_membership_not_a_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `ZoneInfo("asia/jerusalem")` can succeed on a case-insensitive disk; the check
    # must be the exact name in the catalog, whatever the disk does.
    monkeypatch.setattr(businesses, "known_time_zones", lambda: frozenset({"UTC"}))
    with pytest.raises(ValidationError):
        CreateBusinessRequest.model_validate(good(time_zone="Asia/Jerusalem"))
    assert (
        CreateBusinessRequest.model_validate(good(time_zone="UTC")).time_zone == "UTC"
    )


def test_businesses_input_errors_echo_no_input() -> None:
    secret = "sentinel-" + "x" * 130
    for body in (good(name=secret), good(time_zone=secret), good(category=secret)):
        with pytest.raises(ValidationError) as excinfo:
            CreateBusinessRequest.model_validate(body)
        for error in excinfo.value.errors():
            assert secret not in error["msg"]


# --- T050: the zone names come from the declared `tzdata` package ----------


@pytest.fixture
def tz_state() -> Iterator[None]:
    """`reset_tzpath` and the `@cache` are process-wide: always put both back."""
    saved = zoneinfo.TZPATH
    known_time_zones.cache_clear()
    try:
        yield
    finally:
        zoneinfo.reset_tzpath(to=saved)
        known_time_zones.cache_clear()


def test_businesses_zones_aibos_api_declares_tzdata() -> None:
    # tzdata is installed transitively anyway (via a database or date package), so
    # only the distribution metadata shows whether `aibos-api` itself declares it.
    declared = [
        r for r in metadata.requires("aibos-api") or [] if r.startswith("tzdata")
    ]
    assert declared, "aibos-api must list tzdata in [project].dependencies"
    rest = declared[0].removeprefix("tzdata")
    assert rest, "tzdata is declared without a version operator"
    assert rest[0] in "<>=!~", declared


@pytest.mark.usefixtures("tz_state")
def test_businesses_zones_a_zone_file_on_the_machine_does_not_widen_the_set(
    tmp_path: Path,
) -> None:
    zone = tmp_path / "Mars" / "Olympus_Mons"
    zone.parent.mkdir()
    zone.write_bytes(files("tzdata.zoneinfo").joinpath("UTC").read_bytes())
    zoneinfo.reset_tzpath(to=[str(tmp_path)])
    known_time_zones.cache_clear()
    # Control: the stdlib scan does see the machine's file (the setup is meaningful).
    assert "Mars/Olympus_Mons" in zoneinfo.available_timezones()
    assert "Mars/Olympus_Mons" not in known_time_zones()
    with pytest.raises(ValidationError):
        CreateBusinessRequest.model_validate(good(time_zone="Mars/Olympus_Mons"))
    assert "Asia/Jerusalem" in known_time_zones()


@pytest.mark.usefixtures("tz_state")
def test_businesses_zones_the_set_is_tzdatas_own_list() -> None:
    zoneinfo.reset_tzpath(to=[])  # the stdlib's tzdata-only mode
    known_time_zones.cache_clear()
    names = known_time_zones()
    assert names == frozenset(zoneinfo.available_timezones())
    assert len(names) > 400
    assert all(1 <= len(name) <= 64 for name in names)
    assert "" not in names


@pytest.mark.usefixtures("tz_state")
def test_businesses_zones_a_missing_tzdata_raises_and_never_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_tzdata(*_: Any) -> Any:
        raise ModuleNotFoundError("tzdata")

    monkeypatch.setattr(businesses, "files", no_tzdata)
    with pytest.raises(ModuleNotFoundError):
        known_time_zones()


# --- a fake session for the service ---------------


class FakeSession:
    """Records each statement and its parameters; answers with queued rows."""

    def __init__(self, *answers: list[tuple[Any, ...]]) -> None:
        self.answers = list(answers)
        self.statements: list[tuple[str, dict[str, Any]]] = []

    async def execute(
        self, statement: Any, params: dict[str, Any] | None = None
    ) -> Any:
        self.statements.append((str(statement), dict(params or {})))
        rows = self.answers.pop(0) if self.answers else []
        return SimpleNamespace(
            all=lambda: rows,
            one_or_none=lambda: rows[0] if rows else None,
            scalar_one=lambda: rows[0][0],
        )


def view_row(role: str = "owner") -> tuple[Any, ...]:
    return (BUSINESS_ID, "סלון דנה", "Asia/Jerusalem", "hair_salon", role, NOW)


# --- the view and the create statements ---------------


@pytest.mark.anyio
async def test_businesses_create_inserts_the_business_then_the_owner_membership() -> (
    None
):
    # The first statement answers with the id the database made (T052: `authenticated`
    # cannot name `businesses.id`), and the next ones use that id and no other. T010:
    # the two audit events come after the membership (the audit insert policy checks
    # it) and before the read-back.
    session = FakeSession([(BUSINESS_ID,)], [], [], [], [view_row()])
    user = UserContext(user_id=USER_ID)
    data = CreateBusinessRequest.model_validate(good())
    view = await businesses.create_business(session, user, data)  # type: ignore[arg-type]
    first, second, third, fourth, fifth = (sql.lower() for sql, _ in session.statements)
    assert len(session.statements) == 5
    assert first.startswith("insert into public.businesses")
    assert "returning id" in first
    assert "(name, time_zone, category)" in first  # `id` is not a column of the insert
    assert "id" not in session.statements[0][1]
    assert set(session.statements[0][1]) == {"name", "time_zone", "category"}
    assert second.startswith("insert into public.business_members")
    assert "returning" not in second
    assert session.statements[1][1] == {
        "business_id": BUSINESS_ID,
        "user_id": USER_ID,
        "role": "owner",
    }
    for event in (third, fourth):
        assert event.startswith("insert into public.audit_events")
    created, added = session.statements[2][1], session.statements[3][1]
    assert created == {
        "business_id": BUSINESS_ID,
        "action": "business.created",
        "target_type": "business",
        "target_id": BUSINESS_ID,
        "payload": '{"category":"hair_salon","time_zone":"Asia/Jerusalem"}',
    }
    assert added == {
        "business_id": BUSINESS_ID,
        "action": "business_member.added",
        "target_type": "user",
        "target_id": USER_ID,
        "payload": '{"role":"owner"}',
    }
    # The name is data a person typed: it is never in the event.
    assert "סלון" not in created["payload"] + added["payload"]
    assert fifth.lstrip().startswith("select")
    assert session.statements[4][1]["id"] == BUSINESS_ID
    assert view.id == BUSINESS_ID
    assert view.role is Role.OWNER


@pytest.mark.anyio
async def test_businesses_create_never_answers_when_the_read_back_is_hidden() -> None:
    # The policy hid the row that was just written: an error, never a guessed answer.
    session = FakeSession([(BUSINESS_ID,)], [], [], [], [])
    data = CreateBusinessRequest.model_validate(good())
    with pytest.raises(RuntimeError):
        await businesses.create_business(
            session,  # type: ignore[arg-type]
            UserContext(user_id=USER_ID),
            data,
        )


def test_businesses_view_never_carries_created_by() -> None:
    fields = set(businesses.BusinessView.model_fields)
    assert fields == {"id", "name", "time_zone", "category", "role", "created_at"}


# --- criterion 14: the role check ---------------


@pytest.mark.anyio
async def test_businesses_require_role_returns_the_membership_of_an_allowed_role() -> (
    None
):
    session = FakeSession([(BUSINESS_ID, USER_ID, "operator")])
    membership = await require_role(
        session,  # type: ignore[arg-type]
        BUSINESS_ID,
        frozenset({Role.OPERATOR, Role.OWNER}),
    )
    assert membership.business_id == BUSINESS_ID
    assert membership.user_id == USER_ID
    assert membership.role is Role.OPERATOR
    sql, params = session.statements[0]
    assert params == {"id": BUSINESS_ID}
    assert "auth.uid()" in sql  # who is asking comes from the database, not an argument


@pytest.mark.anyio
async def test_businesses_require_role_a_non_member_is_a_404() -> None:
    with pytest.raises(AppError) as excinfo:
        await require_role(FakeSession([]), BUSINESS_ID, ALL_ROLES)  # type: ignore[arg-type]
    assert excinfo.value.status_code == 404
    assert excinfo.value.code is ErrorCode.NOT_FOUND


@pytest.mark.anyio
async def test_businesses_require_role_a_role_not_allowed_is_a_403() -> None:
    session = FakeSession([(BUSINESS_ID, USER_ID, "viewer")])
    with pytest.raises(AppError) as excinfo:
        await require_role(session, BUSINESS_ID, frozenset({Role.OWNER}))  # type: ignore[arg-type]
    assert excinfo.value.status_code == 403
    assert excinfo.value.code is ErrorCode.FORBIDDEN
    assert str(ErrorCode.FORBIDDEN) == "forbidden"


@pytest.mark.anyio
async def test_businesses_require_role_an_empty_allowed_set_refuses_every_member() -> (
    None
):
    session = FakeSession([(BUSINESS_ID, USER_ID, "owner")])
    with pytest.raises(AppError) as excinfo:
        await require_role(session, BUSINESS_ID, frozenset())  # type: ignore[arg-type]
    assert excinfo.value.status_code == 403


@pytest.mark.anyio
async def test_businesses_get_missing_and_foreign_are_the_same_404() -> None:
    # No membership row: no such business, or someone else's. One answer.
    with pytest.raises(AppError) as excinfo:
        await businesses.get_business(FakeSession([]), BUSINESS_ID)  # type: ignore[arg-type]
    assert (excinfo.value.status_code, excinfo.value.code) == (404, ErrorCode.NOT_FOUND)


@pytest.mark.anyio
async def test_businesses_get_returns_the_view_with_the_callers_role() -> None:
    session = FakeSession([(BUSINESS_ID, USER_ID, "viewer")], [view_row("viewer")])
    view = await businesses.get_business(session, BUSINESS_ID)  # type: ignore[arg-type]
    assert view.role is Role.VIEWER
    assert view.id == BUSINESS_ID


@pytest.mark.anyio
async def test_businesses_list_is_ordered_and_bound_only() -> None:
    session = FakeSession([view_row("owner"), view_row("viewer")])
    result = await businesses.list_businesses(session)  # type: ignore[arg-type]
    assert [v.role for v in result] == [Role.OWNER, Role.VIEWER]
    sql = session.statements[0][0].lower()
    assert "order by b.created_at, b.id" in sql


def test_businesses_the_service_never_reads_email_or_phone() -> None:
    assert businesses.__file__ is not None
    text = Path(businesses.__file__).read_text(encoding="utf-8").lower()
    assert "email" not in text
    assert "phone" not in text


# --- criterion 17 (unit half): the context is one statement with a bound timeout -----


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, statement: Any, params: dict[str, Any]) -> None:
        self.calls.append((str(statement), params))


@pytest.mark.anyio
async def test_businesses_context_is_one_statement_with_a_bound_timeout() -> None:
    recorder = _Recorder()
    await _auth_context.apply_user_context(recorder, UserContext(user_id=USER_ID))  # type: ignore[arg-type]
    assert len(recorder.calls) == 1
    sql, params = recorder.calls[0]
    assert sql.count("set_config(") == 8
    assert "set_config('statement_timeout', :timeout, true)" in sql
    assert params["timeout"] == _auth_context.USER_STATEMENT_TIMEOUT == "3s"
    assert json.loads(params["claims"])["sub"] == str(USER_ID)
    # Every set_config is transaction-local.
    assert sql.count(", true)") == 8


# --- criterion 15: every new route is a user route ---------------

ROUTES = [
    ("POST", "/v1/businesses"),
    ("GET", "/v1/businesses"),
    ("GET", f"/v1/businesses/{BUSINESS_ID}"),
]


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_businesses_routes_without_a_token_are_401(
    app: FastAPI, method: str, path: str
) -> None:
    body: dict[str, Any] = {"json": good()} if method == "POST" else {}
    response = TestClient(app).request(method, path, **body)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "unauthenticated"


@pytest.mark.parametrize("body", [{}, {"name": 3}, {"name": "x", "time_zone": "Mars"}])
def test_businesses_create_with_no_token_and_a_bad_body_is_still_401(
    app: FastAPI, body: dict[str, object]
) -> None:
    # Authentication comes first: an anonymous caller is not told the input rules.
    response = TestClient(app).post("/v1/businesses", json=body)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def test_businesses_the_routes_are_in_the_spec_with_their_operation_ids(
    app: FastAPI,
) -> None:
    paths = app.openapi()["paths"]
    assert paths["/v1/businesses"]["post"]["operationId"] == "create_business"
    assert paths["/v1/businesses"]["get"]["operationId"] == "list_businesses"
    assert paths["/v1/businesses/{business_id}"]["get"]["operationId"] == "get_business"
    created = paths["/v1/businesses"]["post"]["responses"]
    assert "201" in created
    assert {"401", "422", "503"} <= set(created)
    assert {"401", "404", "422", "503"} <= set(
        paths["/v1/businesses/{business_id}"]["get"]["responses"]
    )
