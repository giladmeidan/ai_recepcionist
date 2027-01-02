"""The audit module's `record` (T010), hermetic: a fake session, no database.

The database half (the migration, its grants and policies, the create path) is
`tests/integration/test_audit_events.py`. Here: what `record` refuses before any SQL
(criterion 10), what it sends when it accepts, and that the enums fit the database
(criterion 11).
"""

import json
import re
import uuid
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest
from aibos_api.modules.audit import service
from aibos_api.modules.audit.service import (
    AuditAction,
    AuditPayloadError,
    AuditTarget,
    record,
)

BUSINESS_ID = uuid.UUID("33333333-3333-4333-8333-333333333333")
TARGET_ID = uuid.UUID("44444444-4444-4444-8444-444444444444")
# A constant, so the parametrised test ids do not change from run to run.
SOME_UUID = uuid.UUID("55555555-5555-4555-8555-555555555555")

# The migration's own check text, so a value the database would refuse cannot ship.
ACTION_FORMAT = re.compile(r"^[a-z][a-z_]*\.[a-z][a-z_]*$")
TARGET_FORMAT = re.compile(r"^[a-z][a-z_]*$")


class FakeSession:
    """Records each statement and its parameters."""

    def __init__(self) -> None:
        self.statements: list[tuple[str, dict[str, Any]]] = []

    async def execute(
        self, statement: Any, params: dict[str, Any] | None = None
    ) -> Any:
        self.statements.append((str(statement), dict(params or {})))
        return SimpleNamespace()


async def call(
    session: FakeSession,
    payload: Any = None,
    *,
    action: Any = AuditAction.BUSINESS_CREATED,
    target_type: Any = AuditTarget.BUSINESS,
) -> None:
    await record(
        session,  # type: ignore[arg-type]
        business_id=BUSINESS_ID,
        action=action,
        target_type=target_type,
        target_id=TARGET_ID,
        payload=payload,
    )


# --- criterion 10: refused before any SQL ------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("label", "kwargs"),
    [
        ("plain str action", {"action": "business.created"}),
        ("plain str target", {"target_type": "business"}),
        ("none action", {"action": None}),
        ("wrong enum", {"action": AuditTarget.BUSINESS}),
    ],
)
async def test_audit_record_refuses_a_plain_string_for_an_enum(
    label: str, kwargs: dict[str, Any]
) -> None:
    session = FakeSession()
    with pytest.raises(AuditPayloadError):
        await call(session, **kwargs)
    assert session.statements == [], label


def refused_payloads() -> list[tuple[str, Any, str | None]]:
    """`(label, payload, the refused string value or None)`."""
    cases: list[tuple[str, Any, str | None]] = [
        ("9 keys", {f"k{i}": 1 for i in range(9)}, None),
        ("a non-mapping", [("a", 1)], None),
    ]
    for key in ("Bad", "a-b", "", "x" * 41, "1a", "סלון", 3):
        cases.append((f"key {key!r}", {key: 1}, None))
    values: list[Any] = [
        1.5,
        [1],
        {"a": 1},
        b"x",
        SOME_UUID,
        "",
        "x" * 65,
        "two words",
        "סלון",
        "a\nb",
        "a@b.co",
        "050 123",
    ]
    for value in values:
        cases.append(
            (
                f"value {value!r}",
                {"code": value},
                value if isinstance(value, str) else None,
            )
        )
    # More than 1,024 bytes of compact JSON can only come from integers (a key is at
    # most 40 characters and a string value at most 64). The exact edge is pinned below.
    cases.append(("too large", {f"k{i}": 10**300 for i in range(5)}, None))
    return cases


REFUSED = refused_payloads()  # once: the ids below must be the same on every call


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("label", "payload", "refused"), REFUSED, ids=[case[0] for case in REFUSED]
)
async def test_audit_record_refuses_a_bad_payload_before_any_sql(
    label: str, payload: Any, refused: str | None
) -> None:
    session = FakeSession()
    with pytest.raises(AuditPayloadError) as excinfo:
        await call(session, payload)
    assert session.statements == [], label
    message = str(excinfo.value)
    assert "payload" in message  # it names the rule
    if refused:  # and never the value it refused
        assert refused not in message, label


@pytest.mark.anyio
async def test_audit_record_names_the_key_and_the_rule_for_a_bad_value() -> None:
    with pytest.raises(AuditPayloadError) as excinfo:
        await call(FakeSession(), {"time_zone": "not a code"})
    message = str(excinfo.value)
    assert "time_zone" in message
    assert "not a code" not in message


@pytest.mark.anyio
async def test_audit_record_does_not_echo_a_bad_key_either() -> None:
    # A key is caller text too: an error names its position, not the text.
    with pytest.raises(AuditPayloadError) as excinfo:
        await call(FakeSession(), {"ok": 1, "Jane Doe": 2})
    assert "Jane" not in str(excinfo.value)


# --- accepted ---------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"time_zone": "Asia/Jerusalem"},
        {"time_zone": "America/Argentina/Buenos_Aires"},
        {"category": "hair_salon", "count": 3, "flag": True, "nothing": None},
        {"k": "a" * 64},
        {"id": "c0ffee00-0000-4000-8000-000000000000", "ratio": -2, "v": "a+b:c/d.e-f"},
        {f"key_{i}": i for i in range(8)},
        {"k" * 40: 1},  # the longest key
        MappingProxyType({"a": "b"}),  # a Mapping that is not a dict
    ],
)
async def test_audit_record_accepts_codes_ids_counts_and_flags(payload: Any) -> None:
    session = FakeSession()
    await call(session, payload)
    assert len(session.statements) == 1


def payload_of_bytes(size: int) -> dict[str, int]:
    """A payload whose compact JSON is exactly `size` bytes: `{"n":` and `}` are 6."""
    payload = {
        "n": 10 ** (size - 7)
    }  # 1 followed by `size - 7` zeros: `size - 6` digits
    assert len(json.dumps(payload, separators=(",", ":"))) == size
    return payload


@pytest.mark.anyio
async def test_audit_record_pins_both_sides_of_the_size_and_key_limits() -> None:
    session = FakeSession()
    await call(session, payload_of_bytes(1024))  # exactly the limit: accepted
    assert len(session.statements) == 1
    refused = FakeSession()
    with pytest.raises(AuditPayloadError):
        await call(refused, payload_of_bytes(1025))  # one byte over
    assert refused.statements == []
    with pytest.raises(AuditPayloadError):
        await call(refused, {"k" * 41: 1})  # one character over
    assert refused.statements == []


@pytest.mark.anyio
@pytest.mark.parametrize("value", ["+972501234567", "Dana_Cohen", 972501234567])
async def test_audit_record_is_a_format_guard_not_a_content_check(value: Any) -> None:
    # PINNED ON PURPOSE (T010 security S1): a phone number or a transliterated name
    # looks like a code and passes. The module docstring says so; callers and their
    # reviewers carry the rest of the rule. If this ever starts failing, the rule got
    # stricter: update the docstring with it.
    session = FakeSession()
    await call(session, {"v": value})
    assert len(session.statements) == 1


@pytest.mark.anyio
async def test_audit_record_runs_one_statement_naming_five_columns() -> None:
    session = FakeSession()
    payload = {"category": "hair_salon", "time_zone": "Asia/Jerusalem", "n": 2}
    await call(session, payload)
    ((sql, params),) = session.statements
    lowered = " ".join(sql.lower().split())
    assert lowered.startswith("insert into public.audit_events (")
    columns = re.search(r"\(([^)]*)\) values", lowered)
    assert columns is not None
    assert [c.strip() for c in columns.group(1).split(",")] == [
        "business_id",
        "action",
        "target_type",
        "target_id",
        "payload",
    ]
    assert "returning" not in lowered  # works whether or not SELECT is granted
    assert set(params) == {
        "business_id",
        "action",
        "target_type",
        "target_id",
        "payload",
    }
    assert params["business_id"] == BUSINESS_ID
    assert params["action"] == "business.created"
    assert params["target_type"] == "business"
    assert params["target_id"] == TARGET_ID
    # Compact JSON text in a parameter, never formatted into the SQL.
    assert isinstance(params["payload"], str)
    assert " " not in params["payload"]
    assert json.loads(params["payload"]) == payload
    for code in ("hair_salon", "Asia/Jerusalem"):
        assert code not in sql
    for made in (BUSINESS_ID, TARGET_ID):
        assert str(made) not in sql


@pytest.mark.anyio
async def test_audit_record_sends_an_empty_object_for_no_payload() -> None:
    session = FakeSession()
    await call(session, None)
    assert session.statements[0][1]["payload"] == "{}"


def test_audit_record_has_no_actor_argument_and_takes_the_callers_session() -> None:
    import inspect

    parameters = inspect.signature(record).parameters
    assert list(parameters) == [
        "session",
        "business_id",
        "action",
        "target_type",
        "target_id",
        "payload",
    ]
    assert not any("actor" in name for name in parameters)
    assert "actor" not in service._INSERT_SQL.lower().split("values")[0]


# --- criterion 11: the enums fit the database ---------------------------------------


def test_every_audit_action_and_target_fits_the_migration_check() -> None:
    assert list(AuditAction) and list(AuditTarget)
    for action in AuditAction:
        assert ACTION_FORMAT.fullmatch(action.value), action
        assert len(action.value) <= 64
    for target in AuditTarget:
        assert TARGET_FORMAT.fullmatch(target.value), target
        assert len(target.value) <= 64


def test_the_pinned_values_are_the_events_written_so_far() -> None:
    assert {a.value for a in AuditAction} == {
        "business.created",
        "business_member.added",
        "customer.erased",
        "brain_entry.created",
        "brain_entry.updated",
        "brain_entry.deleted",
        "brain_change.undone",
        "brain_none.recorded",
        "brain_none.undone",
        "proposal.suggested",
        "proposal.superseded",
        "proposal.approved",
        "proposal.rejected",
        "proposal.linked",
        "snapshot.published",
        "snapshot.rolled_back",
        "message.taken",
        "handoff.requested",
        "booking.created",
        "lead.captured",
        "onboarding.started",
        "onboarding.state_moved",
        "onboarding.sources_said",
        "onboarding.skipped",
        "onboarding.passed",
        "onboarding.confirmed",
        "knowledge_source.added",
        "knowledge_source.upload_finished",
        "knowledge_source.queued_again",
        "knowledge_source.read",
        "knowledge_source.failed",
        "calendar_event.removed",
        "channel.message_skipped",
        "channel.connected",
        "channel.disconnected",
        "channel.needs_reconnect",
        "integration.connected",
        "integration.disconnected",
        "integration.needs_reconnect",
        "simulation.run_started",
        "billing_account.updated",
        "billing_subscription.started",
        "billing_subscription.moved",
        "billing_adjustment.added",
        "billing_period.closed",
        "billing_period.close_failed",
        "billing_payment_method.saved",
        "billing_statement.held",
        "billing_statement.released",
        "billing_charge.succeeded",
        "billing_charge.failed",
        "billing_charge.refused",
        "billing_charge.unresolved",
        "billing_card.consent_given",
        "billing_card.returned",
        "billing_card.setup_failed",
        "billing_entitlement.would_limit",
        "staff_reply.created",
        "conversation.resumed",
        "contact.blocked",
        "contact.phone_viewed",
        "contact.unblocked",
        "diary_rules.updated",
        "diary_mode.changed",
        "diary_copy.started",
        "diary_copy.stopped",
        "diary_staff.created",
        "diary_staff.updated",
        "diary_time_off.added",
        "diary_time_off.removed",
        "diary_appointment.added",
        "diary_appointment.moved",
        "diary_appointment.cancelled",
        "diary_appointment.no_show",
        "diary_appointment.no_show_undone",
        "diary_gift.rule_saved",
        "diary_gift.given",
        "diary_gift.undone",
        "diary_waitlist.added",
        "diary_waitlist.called",
        "diary_waitlist.removed",
        "diary_waitlist.switched",
        "diary_draft.made",
        "diary_draft.item_answered",
        "diary_draft.person_set",
        "diary_draft.declined",
        "diary_draft.discarded",
        "diary_draft.confirmed",
    }
    assert {t.value for t in AuditTarget} == {
        "business",
        "user",
        "brain_entry",
        "brain_change",
        "brain_none",
        "proposal",
        "snapshot",
        "message_taken",
        "handoff",
        "booking",
        "lead",
        "onboarding_session",
        "knowledge_source",
        "integration",
        "channel_connection",
        "simulation_run",
        "billing_account",
        "billing_subscription",
        "billing_adjustment",
        "billing_statement",
        "billing_payment_method",
        "billing_charge",
        "staff_reply",
        "conversation",
        "contact_block",
        "booking_claim",
        "diary_staff",
        "diary_time_off",
        "diary_appointment",
        "diary_waitlist",
    }


def test_the_module_imports_no_other_module() -> None:
    import ast
    from pathlib import Path

    tree = ast.parse(Path(service.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [("." * node.level) + (node.module or "")]
        assert not any("aibos_api" in n or n.startswith(".") for n in names), names
