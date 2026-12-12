"""Booking in Google Calendar (T303): what the database itself refuses.

Step 2 (this part): the booking claim of ADR-030's residual, and the bounds of the
connection tables. THROWAWAY ONLY: a fresh database `t303g_*` with every migration
applied. Every statement runs as `postgres`, which no policy constrains, so a refusal is
a constraint's. Who may read and write these tables is the tenant-isolation suite's.

A claim collides with another only while both are LIVE: their slots overlap, their
leases `[created_at, lease_ends_at)` overlap, and their booking keys differ. A lease is
at most `BOOKING_SECONDS`, the bound of `create_booking`'s calendar call, so a claim
older than that blocks nobody (criterion 8, "a stale claim does not block").
"""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from aibos_api.modules.tools.booking import BOOKING_SECONDS

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

DB_PREFIX = "t303g_"
CHECK, EXCLUSION, FOREIGN_KEY = "23514", "23P01", "23503"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
def businesses(throwaway: Target, auth_users: AuthUsers) -> tuple[str, str]:
    user_a, user_b = auth_users
    a, b = seed(throwaway, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    return str(a), str(b)


def claim(
    business: str,
    key: str,
    starts: str = "08:00",
    ends: str = "08:30",
    *,
    age: str = "0 seconds",
    lease: str | None = None,
) -> str:
    """A claim on 2 March 2027 (UTC), made `age` ago, its lease running `lease` from
    then (the column default when None)."""
    created = f"now() - interval '{age}'"
    columns = "business_id, booking_key, starts_at, ends_at, created_at"
    values = (
        f"'{business}', '{key}', '2027-03-02 {starts}+00', '2027-03-02 {ends}+00', "
        f"{created}"
    )
    if lease is not None:
        columns += ", lease_ends_at"
        values += f", {created} + interval '{lease}'"
    return f"insert into public.booking_claims ({columns}) values ({values})"


def test_a_live_claim_refuses_an_overlapping_one_of_the_same_business(
    throwaway: Target, businesses: tuple[str, str]
) -> None:
    a, b = businesses
    assert throwaway.sqlstates({"first": claim(a, "create_booking:k1")}) == {
        "first": None
    }
    cases = {
        # Another customer, an overlapping slot, while the first is live: refused.
        "overlap": claim(a, "create_booking:k2", "08:15", "08:45"),
        "inside": claim(a, "create_booking:k3", "08:10", "08:20"),
        # The slot right after it: they only touch.
        "next_slot": claim(a, "create_booking:k4", "08:30", "09:00"),
        # A retry of the same booking (its key): never refused by its own claim.
        "same_key": claim(a, "create_booking:k1"),
        # Another business, the same slot.
        "other_business": claim(b, "create_booking:k5"),
    }
    assert throwaway.sqlstates(cases) == {
        "overlap": EXCLUSION,
        "inside": EXCLUSION,
        "next_slot": None,
        "same_key": None,
        "other_business": None,
    }


def test_a_stale_claim_blocks_nobody(
    throwaway: Target, businesses: tuple[str, str]
) -> None:
    a, _ = businesses
    # Made 61 seconds ago with the full lease: it ran out a second ago.
    stale = claim(a, "create_booking:old", age="61 seconds", lease="60 seconds")
    # Made 30 seconds ago: still live for another 30.
    live = claim(
        a, "create_booking:live", "10:00", "10:30", age="30 seconds", lease="60 seconds"
    )
    assert throwaway.sqlstates({"stale": stale, "live": live}) == {
        "stale": None,
        "live": None,
    }
    assert throwaway.sqlstates(
        {
            "over_the_stale": claim(a, "create_booking:new1"),
            "over_the_live": claim(a, "create_booking:new2", "10:00", "10:30"),
        }
    ) == {"over_the_stale": None, "over_the_live": EXCLUSION}


def test_a_released_claim_frees_its_slot_at_once_and_a_kept_one_holds_its_lease(
    throwaway: Target, businesses: tuple[str, str]
) -> None:
    a, _ = businesses
    assert throwaway.sqlstates(
        {
            "released": claim(a, "create_booking:r"),
            "kept": claim(a, "create_booking:k", "11:00", "11:30"),
        }
    ) == {"released": None, "kept": None}
    # Settling is an UPDATE: `released` ends the lease (an empty range), `kept` leaves
    # it to run out.
    throwaway.sql(
        "update public.booking_claims set outcome = 'released', settled_at = now(), "
        "lease_ends_at = created_at where booking_key = 'create_booking:r'; "
        "update public.booking_claims set outcome = 'kept', settled_at = now() "
        "where booking_key = 'create_booking:k'"
    )
    assert throwaway.sqlstates(
        {
            "after_released": claim(a, "create_booking:x"),
            "after_kept": claim(a, "create_booking:y", "11:00", "11:30"),
        }
    ) == {"after_released": None, "after_kept": EXCLUSION}


def test_the_lease_is_the_booking_bound_and_never_longer(
    throwaway: Target, businesses: tuple[str, str]
) -> None:
    a, _ = businesses
    (lease,) = throwaway.sql(
        claim(a, "create_booking:d")
        + " returning extract(epoch from lease_ends_at - created_at)"
    )
    assert timedelta(seconds=float(lease)) == timedelta(seconds=BOOKING_SECONDS)
    cases = {
        "too_long": claim(a, "create_booking:l", "12:00", "12:30", lease="61 seconds"),
        "before_it_starts": claim(
            a, "create_booking:n", "12:00", "12:30", lease="-1 second"
        ),
        "no_length": claim(a, "create_booking:z", "12:00", "12:00"),
        "longer_than_a_day": (
            "insert into public.booking_claims (business_id, booking_key, starts_at, "
            f"ends_at) values ('{a}', 'create_booking:w', '2027-03-02 12:00+00', "
            "'2027-03-03 12:01+00')"
        ),
        "outcome_without_time": (
            "insert into public.booking_claims (business_id, booking_key, starts_at, "
            f"ends_at, outcome) values ('{a}', 'create_booking:o', "
            "'2027-03-02 13:00+00', '2027-03-02 13:30+00', 'kept')"
        ),
    }
    assert throwaway.sqlstates(cases) == dict.fromkeys(cases, CHECK)


def test_the_connection_tables_bound_what_they_store(
    throwaway: Target, businesses: tuple[str, str], auth_users: AuthUsers
) -> None:
    a, b = businesses
    owner = auth_users[0].id
    nonce, sealed = "decode(repeat('00', 12), 'hex')", "decode(repeat('ab', 32), 'hex')"
    throwaway.sql(
        "insert into public.integrations (id, business_id, provider, scopes, "
        f"connected_by) values ('{a}', '{a}', 'google_calendar', array['openid'], "
        f"'{owner}')"
    )

    def connection(**changes: str) -> str:
        row = {
            "business_id": f"'{a}'",
            "provider": "'google_calendar'",
            "scopes": "array['openid']",
            "connected_by": f"'{owner}'",
            **changes,
        }
        return (
            f"insert into public.integrations ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    def credential(**changes: str) -> str:
        row = {
            "business_id": f"'{a}'",
            "integration_id": f"'{a}'",
            "purpose": "'google_calendar.refresh_token'",
            "key_id": "'k1'",
            "nonce": nonce,
            "ciphertext": sealed,
            **changes,
        }
        return (
            f"insert into public.integration_credentials ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    def attempt(**changes: str) -> str:
        row = {
            "business_id": f"'{a}'",
            "provider": "'google_calendar'",
            "user_id": f"'{owner}'",
            "state_hash": "decode(md5('s') || md5('t'), 'hex')",
            "verifier_key_id": "'k1'",
            "verifier_nonce": nonce,
            "verifier_ciphertext": sealed,
            "return_locale": "'he'",
            "expires_at": "now() + interval '10 minutes'",
            **changes,
        }
        return (
            f"insert into public.integration_connect_attempts ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    cases = {
        # One connection per provider per business.
        "second_google": (connection(), "23505"),
        "status_unknown": (connection(provider="'x1'", status="'broken'"), CHECK),
        "capability_unknown": (
            connection(provider="'x2'", capabilities="array['cancel_booking']"),
            CHECK,
        ),
        "check_without_code": (
            connection(provider="'x3'", last_checked_at="now()"),
            CHECK,
        ),
        "no_scope": (connection(provider="'x4'", scopes="array[]::text[]"), CHECK),
        # The secret: a 12-byte nonce, at least a tag and one byte, its own business's
        # connection (the composite key), a fixed purpose.
        "credential_ok": (credential(), None),
        "short_nonce": (
            credential(purpose="'google_calendar.x'", nonce="'\\x00'::bytea"),
            CHECK,
        ),
        "only_a_tag": (
            credential(
                purpose="'google_calendar.y'",
                ciphertext="decode(repeat('ab', 16), 'hex')",
            ),
            CHECK,
        ),
        "another_business": (
            credential(business_id=f"'{b}'", purpose="'google_calendar.z'"),
            FOREIGN_KEY,
        ),
        "free_text_purpose": (credential(purpose="'refresh token'"), CHECK),
        # The attempt: at most 10 minutes, a 32-byte hash, a known locale.
        "attempt_ok": (attempt(), None),
        "attempt_too_long": (
            attempt(provider="'p1'", expires_at="now() + interval '11 minutes'"),
            CHECK,
        ),
        "state_not_a_hash": (
            attempt(provider="'p2'", state_hash="decode('ab', 'hex')"),
            CHECK,
        ),
        "locale_unknown": (attempt(provider="'p3'", return_locale="'fr'"), CHECK),
        "second_attempt": (attempt(), "23505"),
    }
    assert throwaway.sqlstates({k: sql for k, (sql, _) in cases.items()}) == {
        k: state for k, (_, state) in cases.items()
    }
    # Removing the connection removes its secret with it.
    throwaway.sql(f"delete from public.integrations where id = '{a}'")
    assert throwaway.sql(
        f"select count(*) from public.integration_credentials where business_id = '{a}'"
    ) == ["0"]
