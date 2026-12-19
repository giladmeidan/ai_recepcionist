"""The SQL claim store's own decisions that need no database (T331 step 3): what counts
as the database's refusal, and the key that must fit the column. Its SQL is proved in
`tests/integration/test_google_reconcile.py`."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from aibos_api.modules.tools.booking import CREATE_BOOKING_KEY_PREFIX
from aibos_api.modules.tools.claims import DueClaim
from aibos_api.modules.tools.claims_store import SqlClaimStore, is_overlap_refusal
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.anyio


def error(sqlstate: str | None, constraint: str | None) -> IntegrityError:
    orig: Any = SimpleNamespace(
        sqlstate=sqlstate, diag=SimpleNamespace(constraint_name=constraint)
    )
    return IntegrityError("insert", {}, orig)


@pytest.mark.parametrize(
    ("sqlstate", "constraint", "refused"),
    [
        ("23P01", "booking_claims_no_overlap", True),
        # Any other exclusion, check, key, permission or connection error is no refusal.
        ("23P01", "some_other_exclusion", False),
        ("23P01", None, False),
        ("23514", "booking_claims_lease_check", False),
        ("23503", None, False),
        ("42501", None, False),
        (None, "booking_claims_no_overlap", False),
    ],
)
def test_only_the_overlap_constraint_is_a_refusal(
    sqlstate: str | None, constraint: str | None, refused: bool
) -> None:
    assert is_overlap_refusal(error(sqlstate, constraint)) is refused


def test_an_error_without_diagnostics_is_no_refusal() -> None:
    bare = IntegrityError("insert", {}, Exception("x"))
    assert is_overlap_refusal(bare) is False


async def test_a_key_that_cannot_fit_the_column_with_the_prefix_raises() -> None:
    def never() -> Any:
        raise AssertionError("no transaction may open for a key that cannot fit")

    store = SqlClaimStore(never, uuid.UUID(int=1))
    now = datetime(2027, 6, 1, tzinfo=UTC)
    long_key = CREATE_BOOKING_KEY_PREFIX + "a" * 110
    claim = DueClaim(uuid.UUID(int=2), long_key, now, now + timedelta(hours=1), now)
    with pytest.raises(ValueError):
        await store.hold(claim)
