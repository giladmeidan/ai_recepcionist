"""User routes are served only through `user_session_scope` (T007, criteria 2, 15, 16).

`violations` walks the dependency tree of every route. The probe routes prove the walk
can fail: one has no user dependency, one takes the plain `SessionDep`.
"""

import re
from collections.abc import Callable
from pathlib import Path

from aibos_api.core.db import SessionDep, get_session
from aibos_api.modules.identity.service import get_user_session
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts

# The one route that may take no user: it checks the database itself, for anyone.
# T315: and the WhatsApp webhook, which no user calls: Meta does, and every request is
# checked by its signature or its verify token instead (`channels/router.py`).
# T381: and `/health/service`, which an outside monitor asks; it takes a key of its own
# and answers 404 without it (`test_health_service.py`).
OPEN_ROUTES = {
    ("GET", "/health"),
    ("GET", "/health/service"),
    *(
        (method, "/health/service")
        for method in (
            "CONNECT",
            "DELETE",
            "HEAD",
            "OPTIONS",
            "PATCH",
            "POST",
            "PUT",
            "TRACE",
        )
    ),
    ("GET", "/v1/webhooks/whatsapp"),
    ("POST", "/v1/webhooks/whatsapp"),
}
SRC = Path(__file__).resolve().parents[1] / "src"
WORKERS_SRC = Path(__file__).resolve().parents[2] / "workers" / "src"


def _calls(dependant: Dependant) -> set[object]:
    found: set[object] = {dependant.call}
    for sub in dependant.dependencies:
        found |= _calls(sub)
    return found


def violations(app: FastAPI) -> list[str]:
    found: list[str] = []
    # FastAPI 0.165 keeps an included router lazy; `iter_route_contexts` resolves each
    # route with the dependencies it gets from the routers it was included through.
    for route in iter_route_contexts(app.routes):
        dependant: Dependant | None = getattr(route, "dependant", None)
        if not isinstance(route.original_route, APIRoute) or dependant is None:
            found.append(f"{route.path}: not an API route, so it is not checked")
            continue
        calls = _calls(dependant)
        for method in sorted(route.methods or ()):
            where = f"{method} {route.path}"
            if (method, route.path) in OPEN_ROUTES:
                continue
            if get_user_session not in calls:
                found.append(f"{where}: no get_user_session")
            if get_session in calls:
                found.append(f"{where}: takes the plain session (SessionDep)")
    return found


def test_user_routes_every_route_but_the_open_ones_is_served_through_the_user_scope(
    app: FastAPI,
) -> None:
    paths = {r.path for r in iter_route_contexts(app.routes)}
    assert {"/health", "/v1/me"} <= paths  # there is something to check
    assert violations(app) == []


def test_user_routes_health_alone_may_skip_the_user_scope(app: FastAPI) -> None:
    assert "GET /health: no get_user_session" not in violations(
        app
    )  # exempt on purpose


def test_user_routes_the_walk_fails_on_a_route_with_no_user_dependency(
    app: FastAPI,
) -> None:
    @app.get("/v1/_probe/open")
    async def probe_open() -> dict[str, bool]:
        return {"ok": True}

    assert "GET /v1/_probe/open: no get_user_session" in violations(app)


def test_user_routes_the_walk_fails_on_a_route_using_the_plain_session(
    app: FastAPI,
) -> None:
    @app.get("/v1/_probe/plain")
    async def probe_plain(session: SessionDep) -> dict[str, bool]:
        return {"ok": True}

    found = violations(app)
    assert "GET /v1/_probe/plain: no get_user_session" in found
    assert "GET /v1/_probe/plain: takes the plain session (SessionDep)" in found


def test_user_routes_the_walk_finds_a_session_taken_two_levels_down(
    make_app: Callable[..., FastAPI],
) -> None:
    from fastapi import Depends

    app = make_app()

    async def helper(session: SessionDep) -> None:
        return None

    @app.get("/v1/_probe/nested")
    async def probe_nested(_: None = Depends(helper)) -> dict[str, bool]:
        return {"ok": True}

    assert "GET /v1/_probe/nested: takes the plain session (SessionDep)" in violations(
        app
    )


# --- criterion 2: the API declares no Supabase secret ------------------------------


def test_user_routes_the_api_source_names_no_supabase_secret() -> None:
    pattern = re.compile(r"SUPABASE_SECRET_KEY|secret_key|SERVICE_ROLE")
    hits = [
        str(path.relative_to(SRC))
        for path in SRC.rglob("*.py")
        if pattern.search(path.read_text())
    ]
    assert hits == []


# --- criterion 16: one construction site for `UserContext` --------------------------


def test_user_routes_user_context_is_built_in_one_place_in_the_source() -> None:
    # `class UserContext(` is the definition; anything else that matches is a build.
    # The worker's handler modules are source too: a job must not build a user.
    build = re.compile(r"(?<!class )\bUserContext\(")
    assert WORKERS_SRC.is_dir()
    sites = [
        f"{path.relative_to(root)}:{number}"
        for root in (SRC, WORKERS_SRC)
        for path in root.rglob("*.py")
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if build.search(line) and not line.lstrip().startswith(("#", '"""'))
    ]
    assert len(sites) == 1, sites
    assert sites[0].startswith("aibos_api/modules/identity/service.py:")


# --- the dependency walk cannot see a session opened inside a route body -------------

# Only these files may open a session or reach the engine directly, and why:
# core/db.py defines the scopes and the factory; core/health.py is the one open route
# (`/health`); app.py builds the engine in its lifespan; identity/service.py holds
# `user_session_scope`, the only way user data is read; core/jobs/business.py holds
# `business_scope`, the worker's scope (no route; the handler's session has no privilege
# on a tenant table, T033).
SESSION_OWNERS = {
    "aibos_api/core/db.py",
    "aibos_api/core/health.py",
    "aibos_api/app.py",
    "aibos_api/modules/identity/service.py",
    "aibos_api/core/jobs/business.py",
    # T315: the webhook's two doors (the API login's one lookup, the job principal's
    # transaction), built on the app's engine; its router never names the engine.
    "aibos_api/modules/channels/door.py",
    # T323: the platform cap's one read, `private.platform_llm_spend` on the API login,
    # a short session on an engine of its own; no route reaches it.
    "aibos_api/modules/llm/platform_cap.py",
}
_DIRECT_SESSION = re.compile(
    r"session_scope\(|session_factory|state\.engine|business_scope\("
)


def direct_session_users(root: Path) -> list[str]:
    """Files under `root` that open a session or touch the engine, owners excepted."""
    return sorted(
        rel
        for path in root.rglob("*.py")
        if (rel := path.relative_to(root).as_posix()) not in SESSION_OWNERS
        and _DIRECT_SESSION.search(path.read_text())
    )


def test_user_routes_only_the_owner_files_open_a_session_or_reach_the_engine() -> None:
    assert (SRC / "aibos_api/core/db.py").is_file()  # the root is right
    assert direct_session_users(SRC) == []


def test_user_routes_the_session_scan_fails_on_a_planted_file(tmp_path: Path) -> None:
    probe = tmp_path / "aibos_api/modules/brain/router.py"
    probe.parent.mkdir(parents=True)
    probe.write_text(
        "async def route(request):\n"
        "    async with session_scope(request.app.state.session_factory) as s: ...\n"
    )
    assert direct_session_users(tmp_path) == ["aibos_api/modules/brain/router.py"]


def test_user_routes_the_session_scan_fails_on_a_planted_business_scope(
    tmp_path: Path,
) -> None:
    """A module could open the worker's scope in a request path: that is a side door."""
    probe = tmp_path / "aibos_api/modules/brain/router.py"
    probe.parent.mkdir(parents=True)
    probe.write_text(
        "async def route(engine, business_id):\n"
        "    scope = business_scope(engine)\n"
        "    async with scope(business_id) as s: ...\n"
    )
    assert direct_session_users(tmp_path) == ["aibos_api/modules/brain/router.py"]
