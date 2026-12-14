"""`bookings` and `leads` (T301 step 3): what the database itself refuses.
T324 step 1: a booking's contact (`bookings.contact_id`) is its chat's own, and the
backfill that gives an earlier WhatsApp booking its contact.

THROWAWAY ONLY: a fresh database `t301b_*` with every migration applied. The isolation
matrix and the schema self-check (grants, policies, append-only) are in
`tests/tenant-isolation`; what the tools do with these tables is in
`test_booking_tools.py`.

Every case that names another business is run as `postgres`, which no policy constrains:
the refusal there is the composite foreign key, not row-level security.
"""

import shutil
import uuid
from collections.abc import Iterator

import pytest

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.integration.test_receptionist_tables import World, make_snapshot
from tests.support.throwaway_db import (
    MIGRATIONS,
    apply_migration,
    psql,
    throwaway_database,
)

__all__ = ["throwaway"]

DB_PREFIX = "t301b_"
CHECK, UNIQUE, FOREIGN_KEY = "23514", "23505", "23503"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
def world(throwaway: Target, auth_users: AuthUsers) -> World:
    return World(throwaway, auth_users)


def _insert(table: str, row: dict[str, str]) -> str:
    columns, values = ", ".join(row), ", ".join(row.values())
    return f"insert into public.{table} ({columns}) values ({values})"


def booking(world: World, **changes: str) -> str:
    row = {
        "business_id": f"'{world.a}'",
        "conversation_id": f"'{world.conv_a}'",
        "booking_key": "'create_booking:' || gen_random_uuid()",
        "event_id": "'e' || replace(gen_random_uuid()::text, '-', '')",
        "calendar_provider": "'demo'",
        "service_id": "gen_random_uuid()",
        "service_name": "'Haircut'",
        "starts_at": "'2027-03-02 08:00+00'",
        "ends_at": "'2027-03-02 08:30+00'",
        "customer_name": "'Dana'",
        "phone": "'+972501234567'",
        "simulated": "false",
        **changes,
    }
    return _insert("bookings", row)


def lead(world: World, **changes: str) -> str:
    row = {
        "business_id": f"'{world.a}'",
        "conversation_id": f"'{world.conv_a}'",
        "customer_name": "'Dana'",
        "phone": "'+972501234567'",
        "service_id": "null",
        "service_name": "null",
        "note": "'wants a colour'",
        **changes,
    }
    return _insert("leads", row)


def test_nothing_hangs_off_another_businesss_conversation(world: World) -> None:
    not_mine = {
        "booking": booking(world, conversation_id=f"'{world.conv_b}'"),
        "lead": lead(world, conversation_id=f"'{world.conv_b}'"),
    }
    assert world.target.sqlstates(not_mine) == dict.fromkeys(not_mine, FOREIGN_KEY)
    own = {
        "booking": booking(world),
        "lead": lead(world),
    }
    assert world.target.sqlstates(own) == dict.fromkeys(own)


def test_a_booking_key_and_an_event_make_one_row_per_business(world: World) -> None:
    first = booking(world, booking_key="'create_booking:k1'", event_id="'event1'")
    same_key = booking(world, booking_key="'create_booking:k1'", event_id="'event2'")
    same_event = booking(world, booking_key="'create_booking:k2'", event_id="'event1'")
    other_business = (
        booking(world, booking_key="'create_booking:k1'", event_id="'event1'")
        .replace(f"'{world.a}'", f"'{world.b}'")
        .replace(f"'{world.conv_a}'", f"'{world.conv_b}'")
    )
    assert world.target.sqlstates({"first": first}) == {"first": None}
    assert world.target.sqlstates(
        {"same_key": same_key, "same_event": same_event, "other": other_business}
    ) == {"same_key": UNIQUE, "same_event": UNIQUE, "other": None}


def test_a_booking_and_a_lead_are_bounded(world: World) -> None:
    cases = {
        "booking_ok": (booking(world), None),
        "phone_without_plus": (booking(world, phone="'0501234567'"), CHECK),
        "name_empty": (booking(world, customer_name="''"), CHECK),
        "name_too_long": (booking(world, customer_name="repeat('n', 101)"), CHECK),
        "event_id_not_google_shaped": (booking(world, event_id="'EVENT-1'"), CHECK),
        "event_id_too_short": (booking(world, event_id="'abc'"), CHECK),
        "provider_not_a_code": (booking(world, calendar_provider="'My Cal'"), CHECK),
        "no_length": (booking(world, ends_at="'2027-03-02 08:00+00'"), CHECK),
        "backwards": (booking(world, ends_at="'2027-03-02 07:00+00'"), CHECK),
        "longer_than_a_day": (booking(world, ends_at="'2027-03-03 09:00+00'"), CHECK),
        "lead_ok": (lead(world), None),
        "lead_with_service": (
            lead(world, service_id="gen_random_uuid()", service_name="'Colour'"),
            None,
        ),
        "lead_service_id_alone": (lead(world, service_id="gen_random_uuid()"), CHECK),
        "lead_service_name_alone": (lead(world, service_name="'Colour'"), CHECK),
        "lead_phone_with_letters": (lead(world, phone="'+97250abc'"), CHECK),
        "lead_note_empty": (lead(world, note="''"), CHECK),
        "lead_note_too_long": (lead(world, note="repeat('n', 501)"), CHECK),
    }
    assert world.target.sqlstates({k: sql for k, (sql, _) in cases.items()}) == {
        k: state for k, (_, state) in cases.items()
    }


# --- a simulated booking is marked by the database (T306, third migration) -----


def simulation_chat(world: World) -> str:
    """A `simulation` conversation of business A, as `postgres`."""
    made = world.target.sql(
        "insert into public.conversations (business_id, snapshot_id, channel) "
        f"values ('{world.a}', '{world.snap_a}', 'simulation') returning id"
    )
    return made[0]


def test_a_conversation_knows_whether_it_is_simulated_and_nobody_writes_it(
    world: World,
) -> None:
    chat = simulation_chat(world)
    assert world.target.sql(
        "select string_agg(simulated::text, ',' order by channel) from "
        f"public.conversations where id in ('{world.conv_a}', '{chat}')"
    ) == ["false,true"]
    written = {
        "insert": (
            "insert into public.conversations (business_id, snapshot_id, channel, "
            f"simulated) values ('{world.a}', '{world.snap_a}', 'playground', true)"
        ),
        "update": (
            "update public.conversations set simulated = true "
            f"where id = '{world.conv_a}'"
        ),
    }
    assert world.target.sqlstates(written) == dict.fromkeys(written, "428C9")


def test_a_booking_must_say_whether_it_is_simulated_and_agree_with_its_chat(
    world: World,
) -> None:
    chat = simulation_chat(world)
    row = booking(world)
    cases = {
        # No default: a writer that does not say is refused.
        "unsaid": (row.replace(", simulated)", ")").replace(", false)", ")"), "23502"),
        "real_in_a_real_chat": (booking(world), None),
        "simulated_in_a_real_chat": (booking(world, simulated="true"), FOREIGN_KEY),
        "real_in_a_simulation": (
            booking(world, conversation_id=f"'{chat}'", simulated="false"),
            FOREIGN_KEY,
        ),
        "simulated_in_a_simulation": (
            booking(world, conversation_id=f"'{chat}'", simulated="true"),
            None,
        ),
    }
    assert world.target.sqlstates({k: sql for k, (sql, _) in cases.items()}) == {
        k: state for k, (_, state) in cases.items()
    }


def test_the_flag_cannot_be_changed_afterwards(world: World) -> None:
    chat = simulation_chat(world)
    assert world.target.sqlstates(
        {"made": booking(world, conversation_id=f"'{chat}'", simulated="true")}
    ) == {"made": None}
    moves = {
        "flag": "update public.bookings set simulated = false",
        "chat": f"update public.bookings set conversation_id = '{world.conv_a}'",
    }
    assert world.target.sqlstates(moves) == dict.fromkeys(moves, FOREIGN_KEY)


# --- a booking belongs to its chat's contact (T324 step 1, ADR-037) ---------------


def whatsapp_chat(
    target: Target, business: uuid.UUID, snapshot: uuid.UUID
) -> tuple[str, str]:
    """A contact of `business` and a WhatsApp conversation of that contact, as
    `postgres`: (contact, conversation)."""
    (contact,) = target.sql(
        f"insert into public.contacts (business_id) values ('{business}') returning id"
    )
    (chat,) = target.sql(
        "insert into public.conversations (business_id, snapshot_id, channel, "
        f"contact_id) values ('{business}', '{snapshot}', 'whatsapp', '{contact}') "
        "returning id"
    )
    return contact, chat


def test_a_booking_names_only_its_own_chats_contact_for_every_role(
    world: World,
) -> None:
    """Criterion 1, as `postgres` (no policy constrains it): the foreign key to the
    chat's `(business_id, id, contact_id)` refuses any contact but the chat's own, and
    the one to `contacts` any contact of another business."""
    contact, chat = whatsapp_chat(world.target, world.a, world.snap_a)
    sibling, _ = whatsapp_chat(world.target, world.a, world.snap_a)
    of_b, _ = whatsapp_chat(world.target, world.b, world.snap_b)
    simulation = simulation_chat(world)
    in_chat = {"conversation_id": f"'{chat}'"}
    cases = {
        "its_chats_contact": (
            booking(world, **in_chat, contact_id=f"'{contact}'"),
            None,
        ),
        "no_contact_in_the_playground": (booking(world, contact_id="null"), None),
        # The database refuses a wrong contact, not a missing one: code writes the
        # chat's own in the same statement (`test_booking_tools.py`), ADR-037.
        "no_contact_in_a_whatsapp_chat": (booking(world, **in_chat), None),
        "another_contact_of_the_business": (
            booking(world, **in_chat, contact_id=f"'{sibling}'"),
            FOREIGN_KEY,
        ),
        "a_contact_of_another_business": (
            booking(world, **in_chat, contact_id=f"'{of_b}'"),
            FOREIGN_KEY,
        ),
        "a_contact_nobody_has": (
            booking(world, **in_chat, contact_id=f"'{uuid.uuid4()}'"),
            FOREIGN_KEY,
        ),
        "a_contact_in_the_playground": (
            booking(world, contact_id=f"'{contact}'"),
            FOREIGN_KEY,
        ),
        "a_contact_in_a_simulation": (
            booking(
                world,
                conversation_id=f"'{simulation}'",
                simulated="true",
                contact_id=f"'{contact}'",
            ),
            FOREIGN_KEY,
        ),
    }
    assert world.target.sqlstates({k: sql for k, (sql, _) in cases.items()}) == {
        k: state for k, (_, state) in cases.items()
    }


def test_a_bookings_contact_and_its_chats_cannot_drift_apart(world: World) -> None:
    contact, chat = whatsapp_chat(world.target, world.a, world.snap_a)
    sibling, _ = whatsapp_chat(world.target, world.a, world.snap_a)
    assert world.target.sqlstates(
        {"made": booking(world, conversation_id=f"'{chat}'", contact_id=f"'{contact}'")}
    ) == {"made": None}
    moves = {
        "the_bookings_contact": (
            f"update public.bookings set contact_id = '{sibling}'"
        ),
        "the_chats_contact": (
            f"update public.conversations set contact_id = '{sibling}' "
            f"where id = '{chat}'"
        ),
    }
    assert world.target.sqlstates(moves) == dict.fromkeys(moves, FOREIGN_KEY)


def test_a_contacts_upcoming_bookings_have_their_own_index(world: World) -> None:
    assert world.target.sql(
        "select pg_get_indexdef('public.bookings_contact_idx'::regclass)"
    ) == [
        (
            "CREATE INDEX bookings_contact_idx ON public.bookings USING btree "
            "(business_id, contact_id, starts_at)"
        )
    ]


# The backfill, on a throwaway database built up to the migration before it.

NEW = "20261214195453_bookings_contact.sql"
BACKFILL_PREFIX = "t324m_"
EVERY_COLUMN_BUT_THE_CONTACT = (
    "select md5((to_jsonb(b) - 'contact_id')::text) from public.bookings b "
    "order by b.id"
)


def _row(business: uuid.UUID, chat: str, simulated: bool) -> str:
    return (
        "insert into public.bookings (business_id, conversation_id, booking_key, "
        "event_id, calendar_provider, service_id, service_name, starts_at, ends_at, "
        "customer_name, phone, simulated) values "
        f"('{business}', '{chat}', 'create_booking:' || gen_random_uuid(), "
        "'e' || replace(gen_random_uuid()::text, '-', ''), 'demo', gen_random_uuid(), "
        "'Haircut', '2027-03-02 08:00+00', '2027-03-02 08:30+00', 'Dana', "
        f"'+972501234567', {str(simulated).lower()});"
    )


def test_the_backfill_gives_a_whatsapp_booking_its_chats_contact_and_moves_nothing_else(
    auth_users: AuthUsers, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Criterion 1: every earlier migration, one booking per kind of chat, then this
    one. A WhatsApp chat's booking gets its chat's contact; a playground and a
    simulation booking stay null; no other column of any row changes."""
    before = tmp_path_factory.mktemp("before_t324")
    for file in sorted(MIGRATIONS.glob("*.sql")):
        if file.name < NEW:
            shutil.copy(file, before / file.name)
    with throwaway_database(
        BACKFILL_PREFIX, before, [user.id for user in auth_users]
    ) as database:
        target = Target("throwaway", database, None)  # type: ignore[arg-type]
        (business,) = seed(target, Seed(auth_users[0].id, "A"))
        snapshot = make_snapshot(target, business, auth_users[0].id)
        contact, whatsapp = whatsapp_chat(target, business, snapshot)
        chats = {
            channel: psql(
                database,
                "insert into public.conversations (business_id, snapshot_id, "
                f"channel) values ('{business}', '{snapshot}', '{channel}') "
                "returning id",
            )[0]
            for channel in ("playground", "simulation")
        }
        psql(
            database,
            _row(business, whatsapp, False)
            + _row(business, whatsapp, False)
            + _row(business, chats["playground"], False)
            + _row(business, chats["simulation"], True),
        )
        rows = psql(database, EVERY_COLUMN_BUT_THE_CONTACT)
        apply_migration(database, (MIGRATIONS / NEW).read_text(encoding="utf-8"))
        assert psql(
            database,
            "select c.channel || ':' || coalesce(b.contact_id::text, 'null') "
            "from public.bookings b join public.conversations c "
            "on c.business_id = b.business_id and c.id = b.conversation_id "
            "order by 1",
        ) == sorted(
            [
                "playground:null",
                "simulation:null",
                f"whatsapp:{contact}",
                f"whatsapp:{contact}",
            ]
        )
        assert psql(database, EVERY_COLUMN_BUT_THE_CONTACT) == rows
