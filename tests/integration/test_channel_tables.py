"""The WhatsApp channel's tables, the webhook's lookup and the contacts service (T315
step 2): what the database itself refuses, what the lookup returns and to whom, and how
a contact is found by its channel identity.

THROWAWAY ONLY: a fresh database `t315_*` with every migration applied and the job role
(`throwaway_database_with_principal`). The isolation matrix, the job matrix and the
schema self-check (grants, policies, the pinned unique index and function) are in
`tests/tenant-isolation`.

Cases that name another business run as `postgres`, which no policy constrains: the
refusal there is a composite foreign key or a constraint, not row-level security.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator

import psycopg
import pytest
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.settings import Settings
from aibos_api.modules.channels import connection_for_webhook
from aibos_api.modules.receptionist import resolve_contact
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    settings_for,
    worker_engine,
)
from tests.integration.test_receptionist_tables import make_conversation, make_snapshot
from tests.support.throwaway_db import (
    MIGRATIONS,
    JobPrincipal,
    login_connection,
    throwaway_database_with_principal,
)

pytestmark = pytest.mark.anyio

DB_PREFIX = "t315_"
CHECK, UNIQUE, FOREIGN_KEY, NOT_NULL = "23514", "23505", "23503", "23502"
GENERATED = "428C9"  # a value for a generated column
PROVIDER = "whatsapp_cloud"


@pytest.fixture(scope="module")
def built(auth_users: AuthUsers) -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as (name, principal):
        assert principal is not None
        yield name, principal


@pytest.fixture
def throwaway(built: tuple[str, JobPrincipal], settings: Settings) -> Iterator[Target]:
    made = Target("throwaway", built[0], settings_for(settings, built[0]))
    try:
        yield made
    finally:
        made.sql("delete from public.businesses")


class World:
    """Two businesses, each with an active connection `acc-a` / `acc-b`, a contact, a
    snapshot and a conversation, all as `postgres`."""

    def __init__(self, target: Target, auth_users: AuthUsers) -> None:
        self.target = target
        user_a, user_b = auth_users
        self.a, self.b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
        self.connection_a = self.connection(self.a, "acc-a")
        self.connection_b = self.connection(self.b, "acc-b")
        self.contact_a = self.contact(self.a)
        self.contact_b = self.contact(self.b)
        snap_a = make_snapshot(target, self.a, user_a.id)
        snap_b = make_snapshot(target, self.b, user_b.id)
        self.conv_a = make_conversation(target, self.a, snap_a)
        self.conv_a2 = make_conversation(target, self.a, snap_a)
        self.conv_b = make_conversation(target, self.b, snap_b)

    def connection(self, business: uuid.UUID, account: str) -> uuid.UUID:
        (made,) = self.target.sql(
            "insert into public.channel_connections (business_id, channel, provider, "
            f"provider_account_id) values ('{business}', 'whatsapp', '{PROVIDER}', "
            f"'{account}') returning id"
        )
        return uuid.UUID(made)

    def contact(self, business: uuid.UUID) -> uuid.UUID:
        (made,) = self.target.sql(
            f"insert into public.contacts (business_id) values ('{business}') "
            "returning id"
        )
        return uuid.UUID(made)

    def message(self, **changes: str) -> str:
        row = {
            "business_id": f"'{self.a}'",
            "connection_id": f"'{self.connection_a}'",
            "contact_id": f"'{self.contact_a}'",
            "direction": "'inbound'",
            "provider_message_id": "'wamid.1'",
            "kind": "'text'",
            "provider_timestamp": "now()",
            **changes,
        }
        columns, values = ", ".join(row), ", ".join(row.values())
        return f"insert into public.channel_messages ({columns}) values ({values})"

    def outbound(self, **changes: str) -> str:
        row = {
            "conversation_id": f"'{self.conv_a}'",
            "direction": "'outbound'",
            "provider_message_id": "null",
            "provider_timestamp": "null",
            "turn": "1",
            "part": "1",
            "delivery_status": "'pending'",
            **changes,
        }
        return self.message(**row)


@pytest.fixture
def world(throwaway: Target, auth_users: AuthUsers) -> World:
    return World(throwaway, auth_users)


# --- the tables ---


def test_a_provider_account_belongs_to_one_business_and_is_a_plain_id(
    world: World,
) -> None:
    def connection(business: uuid.UUID, account: str, **changes: str) -> str:
        row = {
            "business_id": f"'{business}'",
            "channel": "'whatsapp'",
            "provider": f"'{PROVIDER}'",
            "provider_account_id": f"'{account}'",
            **changes,
        }
        return (
            f"insert into public.channel_connections ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    cases = {
        "taken_by_a": connection(world.b, "acc-a"),
        "taken_by_own": connection(world.a, "acc-a"),
        "other_provider": connection(
            world.b, "acc-a", provider="'whatsapp_sim'", status="'disabled'"
        ),
        "empty": connection(world.b, ""),
        "space": connection(world.b, "acc b"),
        "too_long": connection(world.b, "a" * 129),
        "not_whatsapp": connection(world.b, "acc-c", channel="'sms'"),
        "bad_status": connection(world.b, "acc-d", status="'paused'"),
        "bad_provider": connection(world.b, "acc-e", provider="'Meta Cloud'"),
        "fresh": connection(world.b, "acc-f", status="'disabled'"),
    }
    assert world.target.sqlstates(cases) == {
        "taken_by_a": UNIQUE,
        "taken_by_own": UNIQUE,
        "other_provider": None,
        "empty": CHECK,
        "space": CHECK,
        "too_long": CHECK,
        "not_whatsapp": CHECK,
        "bad_status": CHECK,
        "bad_provider": CHECK,
        "fresh": None,
    }


def test_a_connection_s_card_columns_and_last_check_have_a_shape(world: World) -> None:
    """T318: the number as Meta shows it, the verified name, and the last check, whose
    time and code come as a pair."""

    def update(**changes: str) -> str:
        sets = ", ".join(f"{column} = {value}" for column, value in changes.items())
        return (
            f"update public.channel_connections set {sets} "
            f"where id = '{world.connection_a}'"
        )

    cases = {
        "card": update(
            display_phone_number="'+1 555-555-5555'", verified_name="'Dana'"
        ),
        "digits": update(display_phone_number="'15555555555'"),
        "empty_number": update(display_phone_number="''"),
        "long_number": update(display_phone_number=f"'{'1' * 33}'"),
        "empty_name": update(verified_name="''"),
        "long_name": update(verified_name=f"'{'x' * 257}'"),
        "check": update(last_checked_at="now()", last_check_code="'token_refused'"),
        "time_alone": update(last_checked_at="now()", last_check_code="null"),
        "code_alone": update(last_checked_at="null", last_check_code="'ok'"),
        "both_cleared": update(last_checked_at="null", last_check_code="null"),
        "code_with_space": update(last_checked_at="now()", last_check_code="'not ok'"),
    }
    assert world.target.sqlstates(cases) == {
        "card": None,
        "digits": None,
        "empty_number": CHECK,
        "long_number": CHECK,
        "empty_name": CHECK,
        "long_name": CHECK,
        "check": None,
        "time_alone": CHECK,
        "code_alone": CHECK,
        "both_cleared": None,
        "code_with_space": CHECK,
    }


def test_the_simulator_s_connection_reads_simulated_and_a_number_id_does_not(
    world: World,
) -> None:
    """T318: `simulated` is generated from the account id (`sim.` is the simulator's),
    the one sign of a real connection every member and the job can read."""
    world.target.sql(
        "insert into public.channel_connections (business_id, channel, provider, "
        f"provider_account_id) values ('{world.a}', 'whatsapp', '{PROVIDER}', "
        f"'sim.{world.a}')"
    )
    rows = world.target.sql(
        "select provider_account_id || ' ' || simulated::text "
        f"from public.channel_connections where business_id = '{world.a}' "
        "order by provider_account_id"
    )
    assert rows == ["acc-a false", f"sim.{world.a} true"]
    numeric = world.target.sql(
        "insert into public.channel_connections (business_id, channel, provider, "
        f"provider_account_id, status) values ('{world.b}', 'whatsapp', '{PROVIDER}', "
        "'105954558954427', 'disabled') returning simulated"
    )
    assert numeric == ["f"]


def test_nobody_writes_a_connection_s_simulated_flag(world: World) -> None:
    def insert(**changes: str) -> str:
        row = {
            "business_id": f"'{world.b}'",
            "channel": "'whatsapp'",
            "provider": f"'{PROVIDER}'",
            "provider_account_id": "'105954558954427'",
            **changes,
        }
        return (
            f"insert into public.channel_connections ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    assert world.target.sqlstates(
        {
            "insert_true": insert(simulated="true"),
            "insert_false": insert(simulated="false"),
            "update": (
                "update public.channel_connections set simulated = true "
                f"where id = '{world.connection_a}'"
            ),
        }
    ) == {
        "insert_true": GENERATED,
        "insert_false": GENERATED,
        "update": GENERATED,
    }


def test_a_business_has_one_active_real_connection_and_the_database_says_so(
    world: World,
) -> None:
    """T318: a second active real number is refused by a partial unique index (the
    service maps it to its refusal); the simulator's connection and a disabled one do
    not count, so a disconnected number can be connected again."""

    def connection(account: str, status: str = "active") -> str:
        return (
            "insert into public.channel_connections (business_id, channel, provider, "
            "provider_account_id, status) values "
            f"('{world.a}', 'whatsapp', '{PROVIDER}', '{account}', '{status}')"
        )

    assert world.target.sqlstates(
        {
            "second_real": connection("acc-a2"),
            "simulator": connection(f"sim.{world.a}"),
            "second_simulator_like": connection(f"sim.{world.a}2"),
            "disabled_real": connection("acc-a3", "disabled"),
        }
    ) == {
        "second_real": UNIQUE,
        "simulator": None,
        "second_simulator_like": None,
        "disabled_real": None,
    }
    # Another business is not affected, and the disabled number comes back only once
    # the active one is gone.
    reactivate = (
        "update public.channel_connections set status = 'active' "
        f"where business_id = '{world.a}' and provider_account_id = 'acc-a3'"
    )
    assert world.target.sqlstates({"reactivate": reactivate}) == {"reactivate": UNIQUE}
    world.target.sql(
        "update public.channel_connections set status = 'disabled' "
        f"where id = '{world.connection_a}'"
    )
    assert world.target.sqlstates({"reactivate": reactivate}) == {"reactivate": None}


def sealed(business: uuid.UUID, connection: uuid.UUID, **changes: str) -> str:
    row = {
        "business_id": f"'{business}'",
        "connection_id": f"'{connection}'",
        "purpose": "'whatsapp.access_token'",
        "key_id": "'k1'",
        "nonce": "decode(repeat('00', 12), 'hex')",
        "ciphertext": "decode(repeat('ab', 32), 'hex')",
        **changes,
    }
    return (
        f"insert into public.channel_credentials ({', '.join(row)}) "
        f"values ({', '.join(row.values())})"
    )


def test_a_sealed_token_has_a_shape_belongs_to_its_own_business_s_connection(
    world: World,
) -> None:
    """T318 (ADR-033): a fixed purpose name, a key id, a 12-byte nonce and a ciphertext
    with its tag; one per purpose; its connection must be the same business's."""
    cases = {
        "sealed": sealed(world.a, world.connection_a),
        "again": sealed(world.a, world.connection_a),
        "other_purpose": sealed(world.a, world.connection_a, purpose="'whatsapp.x'"),
        "bad_purpose": sealed(world.a, world.connection_a, purpose="'Token'"),
        "no_dot": sealed(world.a, world.connection_a, purpose="'token'"),
        "bad_key_id": sealed(
            world.a, world.connection_a, purpose="'whatsapp.y'", key_id="'a b'"
        ),
        "short_nonce": sealed(
            world.a,
            world.connection_a,
            purpose="'whatsapp.z'",
            nonce="decode(repeat('00', 11), 'hex')",
        ),
        "empty_ciphertext": sealed(
            world.a,
            world.connection_a,
            purpose="'whatsapp.w'",
            ciphertext="decode(repeat('ab', 16), 'hex')",
        ),
        "other_business_connection": sealed(world.a, world.connection_b),
        "no_connection": sealed(world.a, uuid.uuid4()),
    }
    assert world.target.sqlstates(cases) == {
        "sealed": None,
        "again": UNIQUE,
        "other_purpose": None,
        "bad_purpose": CHECK,
        "no_dot": CHECK,
        "bad_key_id": CHECK,
        "short_nonce": CHECK,
        "empty_ciphertext": CHECK,
        "other_business_connection": FOREIGN_KEY,
        "no_connection": FOREIGN_KEY,
    }


def test_a_sealed_token_goes_with_its_connection_and_its_business(
    world: World,
) -> None:
    world.target.sql(
        sealed(world.a, world.connection_a) + "; " + sealed(world.b, world.connection_b)
    )
    count = "select count(*) from public.channel_credentials where business_id = '{}'"
    assert world.target.sql(count.format(world.a)) == ["1"]
    world.target.sql(
        f"delete from public.channel_connections where id = '{world.connection_a}'"
    )
    assert world.target.sql(count.format(world.a)) == ["0"]
    assert world.target.sql(count.format(world.b)) == ["1"]
    world.target.sql(f"delete from public.businesses where id = '{world.b}'")
    assert world.target.sql(count.format(world.b)) == ["0"]


def test_a_contact_has_an_e164_phone_and_is_verified_only_with_one(
    world: World,
) -> None:
    def contact(**changes: str) -> str:
        row = {"business_id": f"'{world.a}'", **changes}
        return (
            f"insert into public.contacts ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    cases = {
        "none": contact(),
        "phone": contact(phone="'+972501234567'"),
        "verified": contact(phone="'+972501234567'", phone_verified="true"),
        "verified_without_phone": contact(phone_verified="true"),
        "local_number": contact(phone="'0501234567'"),
        "letters": contact(phone="'+97250abc'"),
    }
    assert world.target.sqlstates(cases) == {
        "none": None,
        "phone": None,
        "verified": None,
        "verified_without_phone": CHECK,
        "local_number": CHECK,
        "letters": CHECK,
    }


def test_an_identity_is_one_contact_per_business_and_never_crosses_businesses(
    world: World,
) -> None:
    def identity(business: uuid.UUID, contact: uuid.UUID, user: str) -> str:
        return (
            "insert into public.contact_identities (business_id, channel, "
            f"provider_user_id, contact_id) values ('{business}', 'whatsapp', "
            f"'{user}', '{contact}')"
        )

    cases = {
        "first": identity(world.a, world.contact_a, "BSUID.1"),
        "again": identity(world.a, world.contact_a, "BSUID.1"),
        "other_business_same_id": identity(world.b, world.contact_b, "BSUID.1"),
        "contact_of_other_business": identity(world.a, world.contact_b, "BSUID.2"),
        "empty": identity(world.a, world.contact_a, ""),
    }
    assert world.target.sqlstates(cases) == {
        "first": None,
        "again": UNIQUE,
        "other_business_same_id": None,
        "contact_of_other_business": FOREIGN_KEY,
        "empty": CHECK,
    }


def test_a_message_is_stored_once_and_names_only_its_own_businesss_rows(
    world: World,
) -> None:
    other_business = world.message(
        business_id=f"'{world.b}'",
        connection_id=f"'{world.connection_b}'",
        contact_id=f"'{world.contact_b}'",
    )
    cases = {
        "first": world.message(),
        "again": world.message(),
        "same_id_in_other_business": other_business,
        "other_connection": world.message(
            provider_message_id="'wamid.2'", connection_id=f"'{world.connection_b}'"
        ),
        "other_contact": world.message(
            provider_message_id="'wamid.3'", contact_id=f"'{world.contact_b}'"
        ),
        "other_conversation": world.message(
            provider_message_id="'wamid.4'", conversation_id=f"'{world.conv_b}'"
        ),
        "own_conversation": world.message(
            provider_message_id="'wamid.5'", conversation_id=f"'{world.conv_a}'"
        ),
    }
    assert world.target.sqlstates(cases) == {
        "first": None,
        "again": UNIQUE,
        "same_id_in_other_business": None,
        "other_connection": FOREIGN_KEY,
        "other_contact": FOREIGN_KEY,
        "other_conversation": FOREIGN_KEY,
        "own_conversation": None,
    }


def test_an_inbound_and_an_outbound_row_each_have_their_own_shape(
    world: World,
) -> None:
    cases = {
        "inbound_ok": world.message(provider_message_id="'wamid.10'"),
        "inbound_without_id": world.message(provider_message_id="null"),
        "inbound_without_time": world.message(
            provider_message_id="'wamid.11'", provider_timestamp="null"
        ),
        "inbound_with_a_turn": world.message(
            provider_message_id="'wamid.12'", turn="1", part="1"
        ),
        "inbound_with_a_status": world.message(
            provider_message_id="'wamid.13'", delivery_status="'sent'"
        ),
        "outbound_ok": world.outbound(),
        "outbound_part_again": world.outbound(),
        "outbound_next_part": world.outbound(part="2"),
        "outbound_without_conversation": world.outbound(conversation_id="null"),
        "outbound_without_status": world.outbound(part="3", delivery_status="null"),
        "outbound_with_a_provider_time": world.outbound(
            part="4", provider_timestamp="now()"
        ),
        "outbound_status_not_known": world.outbound(part="5", delivery_status="'seen'"),
        "outbound_after_the_answer": world.outbound(
            part="6", provider_message_id="'wamid.14'", delivery_status="'sent'"
        ),
        "kind_not_a_code": world.message(
            provider_message_id="'wamid.15'", kind="'Voice Note'"
        ),
    }
    assert world.target.sqlstates(cases) == {
        "inbound_ok": None,
        "inbound_without_id": CHECK,
        "inbound_without_time": CHECK,
        "inbound_with_a_turn": CHECK,
        "inbound_with_a_status": CHECK,
        "outbound_ok": None,
        "outbound_part_again": UNIQUE,
        "outbound_next_part": None,
        "outbound_without_conversation": CHECK,
        "outbound_without_status": CHECK,
        "outbound_with_a_provider_time": CHECK,
        "outbound_status_not_known": CHECK,
        "outbound_after_the_answer": None,
        "kind_not_a_code": CHECK,
    }


def test_a_whatsapp_conversation_may_belong_to_a_contact_of_its_own_business(
    world: World,
) -> None:
    snapshot = world.target.sql(
        f"select snapshot_id from public.conversations where id = '{world.conv_a}' "
        f"and business_id = '{world.a}'"
    )[0]

    def conversation(channel: str, contact: str) -> str:
        return (
            "insert into public.conversations (business_id, snapshot_id, channel, "
            f"contact_id) values ('{world.a}', '{snapshot}', '{channel}', {contact})"
        )

    cases = {
        "whatsapp_with_contact": conversation("whatsapp", f"'{world.contact_a}'"),
        "whatsapp_without": conversation("whatsapp", "null"),
        "playground": conversation("playground", "null"),
        "playground_with_contact": conversation("playground", f"'{world.contact_a}'"),
        "other_business_contact": conversation("whatsapp", f"'{world.contact_b}'"),
        "unknown_channel": conversation("sms", "null"),
    }
    assert world.target.sqlstates(cases) == {
        "whatsapp_with_contact": None,
        "whatsapp_without": None,
        "playground": None,
        "playground_with_contact": CHECK,
        "other_business_contact": FOREIGN_KEY,
        "unknown_channel": CHECK,
    }


def test_a_conversations_started_by_default_needs_no_auth_schema(world: World) -> None:
    """A job role cannot run `auth.uid()`; the default is the same text in `pg_catalog`
    names, so a user's row still gets their id and a job's row gets none."""
    default = world.target.sql(
        "select pg_get_expr(d.adbin, d.adrelid) from pg_attrdef d "
        "join pg_attribute a on a.attrelid = d.adrelid and a.attnum = d.adnum "
        "where d.adrelid = 'public.conversations'::regclass "
        "and a.attname = 'started_by'"
    )[0]
    assert "auth." not in default and "request.jwt.claim" in default


# --- T309: staff replies, resumes, and the outbound row of a staff reply ---

AUTHOR = (
    uuid.uuid4()
)  # `author_id` has no foreign key; as `postgres` there is no auth.uid()


def staff_reply(business: uuid.UUID, conversation: uuid.UUID, **changes: str) -> str:
    row = {
        "business_id": f"'{business}'",
        "conversation_id": f"'{conversation}'",
        "author_id": f"'{AUTHOR}'",
        "body": "'hello'",
        "client_key": "'k1'",
        **changes,
    }
    return (
        f"insert into public.staff_replies ({', '.join(row)}) "
        f"values ({', '.join(row.values())})"
    )


def test_a_staff_reply_is_a_bounded_text_once_per_client_key_in_its_own_chat(
    world: World,
) -> None:
    a, chat, other_chat = world.a, world.conv_a, world.conv_a2
    cases = {
        "first": staff_reply(a, chat),
        "same_key_again": staff_reply(a, chat),
        "same_key_in_another_chat": staff_reply(a, other_chat),
        "another_key": staff_reply(a, chat, client_key="'k2'"),
        "line_break": staff_reply(a, chat, client_key="'k3'", body="E'a\\nb'"),
        "longest": staff_reply(a, chat, client_key="'k4'", body=f"'{'x' * 4096}'"),
        "too_long": staff_reply(a, chat, client_key="'k5'", body=f"'{'x' * 4097}'"),
        "empty": staff_reply(a, chat, client_key="'k6'", body="''"),
        "bell": staff_reply(a, chat, client_key="'k7'", body="E'a\\x07b'"),
        "tab_is_a_control": staff_reply(a, chat, client_key="'k8'", body="E'a\\tb'"),
        "key_empty": staff_reply(a, chat, client_key="''"),
        "key_with_a_space": staff_reply(a, chat, client_key="'a b'"),
        "key_too_long": staff_reply(a, chat, client_key=f"'{'k' * 65}'"),
        "chat_of_another_business": staff_reply(a, world.conv_b, client_key="'k9'"),
        "business_of_the_other_chat": staff_reply(world.b, chat, client_key="'k9'"),
        "no_author": staff_reply(a, chat, client_key="'k10'", author_id="null"),
    }
    assert world.target.sqlstates(cases) == {
        "first": None,
        "same_key_again": UNIQUE,
        "same_key_in_another_chat": None,
        "another_key": None,
        "line_break": None,
        "longest": None,
        "too_long": CHECK,
        "empty": CHECK,
        "bell": CHECK,
        "tab_is_a_control": CHECK,
        "key_empty": CHECK,
        "key_with_a_space": CHECK,
        "key_too_long": CHECK,
        "chat_of_another_business": FOREIGN_KEY,
        "business_of_the_other_chat": FOREIGN_KEY,
        "no_author": NOT_NULL,
    }


def resume(business: uuid.UUID, conversation: uuid.UUID, **changes: str) -> str:
    row = {
        "business_id": f"'{business}'",
        "conversation_id": f"'{conversation}'",
        "resumed_by": f"'{AUTHOR}'",
        **changes,
    }
    return (
        f"insert into public.conversation_resumes ({', '.join(row)}) "
        f"values ({', '.join(row.values())})"
    )


def test_a_chat_is_resumed_once_and_only_a_chat_of_its_own_business(
    world: World,
) -> None:
    cases = {
        "first": resume(world.a, world.conv_a),
        "again": resume(world.a, world.conv_a),
        "another_chat": resume(world.a, world.conv_a2),
        "chat_of_another_business": resume(world.a, world.conv_b),
        "no_one": resume(world.b, world.conv_b, resumed_by="null"),
    }
    assert world.target.sqlstates(cases) == {
        "first": None,
        "again": UNIQUE,
        "another_chat": None,
        "chat_of_another_business": FOREIGN_KEY,
        "no_one": NOT_NULL,
    }


def test_an_outbound_row_is_a_turns_part_or_a_staff_reply_never_both_or_neither(
    world: World,
) -> None:
    ids = {
        name: world.target.sql(
            staff_reply(business, conversation, client_key=f"'{name}'")
            + " returning id"
        )[0]
        for name, business, conversation in (
            ("one", world.a, world.conv_a),
            ("two", world.a, world.conv_a),
            ("three", world.a, world.conv_a),
            ("of_b", world.b, world.conv_b),
            ("in_a2", world.a, world.conv_a2),
        )
    }

    def staff(name: str, **changes: str) -> str:
        return world.outbound(
            turn="null", part="null", staff_reply_id=f"'{ids[name]}'", **changes
        )

    cases = {
        "staff_reply": staff("one"),
        "same_reply_again": staff("one"),
        "second_reply": staff("two"),
        "turn_part_beside_it": world.outbound(),
        "reply_and_a_turn_part": world.outbound(
            part="2", staff_reply_id=f"'{ids['three']}'"
        ),
        "reply_and_a_turn": world.outbound(
            turn="3", part="null", staff_reply_id=f"'{ids['three']}'"
        ),
        "neither": world.outbound(turn="null", part="null"),
        "no_conversation": staff("three", conversation_id="null"),
        "inbound_with_a_reply": world.message(
            provider_message_id="'wamid.20'", staff_reply_id=f"'{ids['three']}'"
        ),
        "reply_of_another_business": staff("of_b"),
        "reply_of_another_chat": staff("in_a2"),
        "after_the_answer": staff(
            "three",
            provider_message_id="'wamid.21'",
            delivery_status="'sent'",
        ),
    }
    assert world.target.sqlstates(cases) == {
        "staff_reply": None,
        "same_reply_again": UNIQUE,
        "second_reply": None,
        "turn_part_beside_it": None,
        "reply_and_a_turn_part": CHECK,
        "reply_and_a_turn": CHECK,
        "neither": CHECK,
        "no_conversation": CHECK,
        "inbound_with_a_reply": CHECK,
        "reply_of_another_business": FOREIGN_KEY,
        "reply_of_another_chat": FOREIGN_KEY,
        "after_the_answer": None,
    }


def test_the_chat_lookups_the_inbox_and_the_pause_make_have_an_index(
    world: World,
) -> None:
    """The pause runs in every WhatsApp turn: `handoffs` and the counts it reads are
    found by conversation, not by a scan of the business's rows."""
    indexes = world.target.sql(
        "select string_agg(indexdef, ' | ') from pg_indexes "
        "where schemaname = 'public' and tablename in "
        "('handoffs', 'messages_taken', 'llm_calls', 'staff_replies')"
    )[0]
    for expected in (
        "ON public.handoffs USING btree (business_id, conversation_id)",
        "ON public.messages_taken USING btree (business_id, conversation_id)",
        "ON public.llm_calls USING btree (business_id, conversation_id)",
        (
            "ON public.staff_replies USING btree "
            "(business_id, conversation_id, created_at, id)"
        ),
    ):
        assert expected in indexes, expected


# --- the webhook's lookup ---


@pytest.fixture
async def door_session(
    throwaway: Target, built: tuple[str, JobPrincipal]
) -> AsyncIterator[AsyncSession]:
    """A session on the worker's login, no role switch: how the webhook's door calls
    the lookup (T043: the API's login no longer may)."""
    engine = worker_engine(throwaway.settings, built[0], built[1])
    try:
        async with AsyncSession(engine) as session:
            yield session
    finally:
        await engine.dispose()


async def test_the_lookup_finds_an_active_connection_and_returns_two_ids_only(
    world: World, door_session: AsyncSession
) -> None:
    found = await connection_for_webhook(door_session, PROVIDER, "acc-a")
    assert found is not None
    assert (found.business_id, found.connection_id) == (world.a, world.connection_a)
    columns = (
        await door_session.execute(
            text("select * from private.channel_connection_for_webhook(:p, :a)"),
            {"p": PROVIDER, "a": "acc-b"},
        )
    ).keys()
    assert list(columns) == ["business_id", "connection_id"]


async def test_the_lookup_finds_nothing_for_a_disabled_wrong_or_unknown_account(
    world: World, door_session: AsyncSession
) -> None:
    world.target.sql(
        "update public.channel_connections set status = 'disabled' "
        f"where id = '{world.connection_b}'"
    )
    for provider, account in (
        (PROVIDER, "acc-b"),  # disabled
        (PROVIDER, "acc-zzz"),  # unknown
        ("whatsapp_sim", "acc-a"),  # another provider's id space
        (PROVIDER, "ACC-A"),  # no case folding
        (PROVIDER, "acc-a "),  # no trimming
        (PROVIDER, "%"),  # no pattern
        (PROVIDER, ""),
    ):
        assert await connection_for_webhook(door_session, provider, account) is None
    # The disabled one is found again once it is active: only `status` decides.
    world.target.sql(
        "update public.channel_connections set status = 'active' "
        f"where id = '{world.connection_b}'"
    )
    found = await connection_for_webhook(door_session, PROVIDER, "acc-b")
    assert found is not None and found.business_id == world.b


async def test_the_lookup_ignores_the_last_check_and_the_card(
    world: World, door_session: AsyncSession
) -> None:
    """T318: whether a connection needs a new token is its last check, not its status,
    so the lookup is unchanged: an active connection is found whatever the check says
    (the webhook never reads a token), and `disabled` alone hides it."""
    world.target.sql(
        "update public.channel_connections set last_check_code = 'token_refused', "
        "last_checked_at = now(), display_phone_number = '15555555555', "
        f"verified_name = 'Dana' where id = '{world.connection_b}'"
    )
    found = await connection_for_webhook(door_session, PROVIDER, "acc-b")
    assert found is not None and found.connection_id == world.connection_b
    columns = (
        await door_session.execute(
            text("select * from private.channel_connection_for_webhook(:p, :a)"),
            {"p": PROVIDER, "a": "acc-b"},
        )
    ).keys()
    assert list(columns) == ["business_id", "connection_id"]


async def test_the_lookup_is_not_fooled_by_a_type_planted_in_the_callers_pg_temp(
    world: World, door_session: AsyncSession
) -> None:
    """Rule T019/T008: under `search_path = ''` the temporary schema is still searched
    first for type and relation names; every name in the body is qualified, so a planted
    `pg_temp.text`, `pg_temp.uuid` or `pg_temp.channel_connections` changes nothing."""
    await door_session.execute(text("create type pg_temp.text as enum ('active')"))
    await door_session.execute(text("create type pg_temp.uuid as enum ('x')"))
    await door_session.execute(
        text("create temp table channel_connections (provider int, status int)")
    )
    found = await connection_for_webhook(door_session, PROVIDER, "acc-a")
    assert found is not None and found.business_id == world.a


def can_execute(database: str, principal: JobPrincipal, role: str) -> bool:
    with login_connection(database, principal) as connection:
        try:
            connection.execute(f"set local role {role}")
            connection.execute(
                "select * from private.channel_connection_for_webhook('p', 'a')"
            )
            return True
        except psycopg.errors.InsufficientPrivilege:
            return False
        finally:
            connection.rollback()


def test_only_the_worker_login_may_execute_the_lookup(
    world: World, built: tuple[str, JobPrincipal]
) -> None:
    database, principal = built
    assert can_execute(database, principal, principal.login)
    assert not can_execute(database, principal, "authenticated")
    assert not can_execute(database, principal, principal.role)
    owners = world.target.sql(
        "select string_agg(grantee::regrole::text, ',' "
        "order by grantee::regrole::text) "
        "from aclexplode((select proacl from pg_proc where oid = "
        "'private.channel_connection_for_webhook(text, text)'::regprocedure))"
    )
    assert set(owners[0].split(",")) == {"postgres", principal.login}


# --- contacts ---


@pytest.fixture
async def salon(
    world: World, throwaway: Target, built: tuple[str, JobPrincipal]
) -> AsyncIterator["Scope"]:
    engine = worker_engine(throwaway.settings, built[0], built[1])  # T043
    try:
        yield Scope(world, business_scope(engine, job_role=built[1].role))
    finally:
        await engine.dispose()


class Scope:
    def __init__(self, world: World, scope: object) -> None:
        self.world = world
        self.scope = scope

    async def resolve(
        self, business: uuid.UUID, user: str, phone: str | None = None
    ) -> tuple[uuid.UUID, str | None, bool]:
        async with self.scope(business) as session:  # type: ignore[operator]
            record = await resolve_contact(session, business, "whatsapp", user, phone)
        return record.id, record.phone, record.phone_verified


async def test_a_new_identity_makes_one_contact_and_the_same_identity_finds_it(
    salon: "Scope",
) -> None:
    a = salon.world.a
    first = await salon.resolve(a, "BSUID.1")
    again = await salon.resolve(a, "BSUID.1")
    other = await salon.resolve(a, "BSUID.2")
    assert first == again and first[1:] == (None, False)
    assert other[0] != first[0]
    assert salon.world.target.sql(
        "select count(*) from public.contacts where business_id = "
        f"'{a}' and id <> '{salon.world.contact_a}'"
    ) == ["2"]
    # The same id in another business is another customer there, never a join.
    elsewhere = await salon.resolve(salon.world.b, "BSUID.1")
    assert elsewhere[0] not in (first[0], other[0])


async def test_a_phone_is_kept_only_when_the_channel_sent_it_and_updates_the_contact(
    salon: "Scope",
) -> None:
    a = salon.world.a
    nobody = await salon.resolve(a, "BSUID.1")  # a user with a username: no phone
    assert nobody[1:] == (None, False)
    # The number arrives later, as WhatsApp sends it (no plus): the same contact.
    learnt = await salon.resolve(a, "BSUID.1", "972501234567")
    assert learnt == (nobody[0], "+972501234567", True)
    # A message with no phone does not take it away.
    assert await salon.resolve(a, "BSUID.1") == learnt
    # A new number replaces it on the same contact.
    moved = await salon.resolve(a, "BSUID.1", "972509998877")
    assert moved == (nobody[0], "+972509998877", True)
    # A value that is not a phone is dropped, not stored and not repaired.
    for bad in ("0501234567", "n/a", "+972 50", ""):
        assert await salon.resolve(a, "BSUID.1", bad) == moved
    # A contact made with a phone from the start is verified at once.
    made = await salon.resolve(a, "BSUID.9", "972501112233")
    assert made[1:] == ("+972501112233", True)


async def test_two_webhooks_for_a_new_customer_make_one_contact(
    salon: "Scope",
) -> None:
    a = salon.world.a
    results = await asyncio.gather(*(salon.resolve(a, "BSUID.race") for _ in range(8)))
    assert len({r[0] for r in results}) == 1
    assert salon.world.target.sql(
        f"select count(*) from public.contact_identities where business_id = '{a}' "
        "and provider_user_id = 'BSUID.race'"
    ) == ["1"]
