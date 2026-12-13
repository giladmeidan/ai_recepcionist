"""What the owner sets aside, on a throwaway database (T234, design 4.3).

Step 1: `sessions.pass_requirement`, the writer a decline of an optional question had
none of. In ONE statement it adds the id to `passed` and takes it out of `skipped` (the
table refuses an id in both), writes `onboarding.passed` only when it changed, and is
for the owner and the administrator only. A critical requirement, and one the setup
never asks, are a 422 and write nothing: those are put off with `skip`."""

from collections.abc import Iterator
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.core.errors import AppError
from aibos_api.modules.onboarding import sessions as onboarding_sessions
from aibos_api.modules.onboarding.sessions import Skip

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t234s_"
EMAIL = "location.email"
FRIDAY = "hours.friday"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def lists(salon: Salon) -> list[str]:
    return salon.target.sql(
        "select skipped::text || '|' || passed::text "
        f"from public.onboarding_sessions where business_id = '{salon.id}'"
    )


def passed_events(salon: Salon) -> list[Any]:
    return [e for e in salon.events() if e[0] == "onboarding.passed"]


async def pass_it(
    salon: Salon, sessions: SessionFactory, requirement: str, user: Any = None
) -> Any:
    async with scope(sessions, user or salon.user.id) as session:
        return await onboarding_sessions.pass_requirement(
            session, salon.id, Skip(requirement=requirement)
        )


async def test_passing_an_optional_question_keeps_it_once_with_one_event(
    salon: Salon, sessions: SessionFactory
) -> None:
    first = await pass_it(salon, sessions, EMAIL)
    assert (first.passed, first.skipped) == ([EMAIL], [])
    assert passed_events(salon) == [("onboarding.passed", {"requirement": EMAIL})]
    before = (salon.rows("onboarding_sessions"), salon.events())
    again = await pass_it(salon, sessions, EMAIL)
    assert again.passed == [EMAIL]
    assert (salon.rows("onboarding_sessions"), salon.events()) == before


async def test_passing_what_was_put_off_moves_it_in_one_statement(
    salon: Salon, sessions: SessionFactory
) -> None:
    """In `skipped` first: after the pass it is only in `passed` (the table's check
    `passed && skipped` would have refused a plain append), the other put-off stays."""
    await salon.call("POST", "/onboarding/session", ok=200)
    salon.target.sql(
        "update public.onboarding_sessions set "
        f"skipped = array['{EMAIL}', '{FRIDAY}'] where business_id = '{salon.id}'"
    )
    done = await pass_it(salon, sessions, EMAIL)
    assert (done.skipped, done.passed) == ([FRIDAY], [EMAIL])
    assert len(passed_events(salon)) == 1


@pytest.mark.parametrize("requirement", [FRIDAY, "preferences.tone"])
async def test_a_critical_or_a_never_asked_requirement_is_refused_and_writes_nothing(
    salon: Salon, sessions: SessionFactory, requirement: str
) -> None:
    await salon.call("POST", "/onboarding/session", ok=200)
    before = (salon.rows("onboarding_sessions"), salon.events())
    with pytest.raises(AppError) as refused:
        await pass_it(salon, sessions, requirement)
    assert refused.value.status_code == 422
    assert (salon.rows("onboarding_sessions"), salon.events()) == before


async def test_pass_requirement_as_a_viewer_is_refused_and_writes_nothing(
    http: Any, throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    reader = Salon(http, throwaway, auth_users[0], "viewer")
    reader.target.sql(
        "insert into public.onboarding_sessions (business_id, state, chapter) "
        f"values ('{reader.id}', 'discovery', 'business')"
    )
    before = (reader.rows("onboarding_sessions"), reader.events())
    with pytest.raises(AppError) as refused:
        await pass_it(reader, sessions, EMAIL)
    assert refused.value.status_code == 403
    assert (reader.rows("onboarding_sessions"), reader.events()) == before
