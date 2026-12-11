"""The snapshot document and its compiler (T101 step 3), hermetic: no database.

What is pinned: the same Brain gives the same bytes and hash whatever the clock, key
order or form of a number; unknown stays unknown; the committed JSON Schema is the
model's; the document's types do not leak the Brain's; the size limit is the
database's. The database half (publish, rollback, audit, races) is
`tests/integration/test_snapshots.py`.
"""

import datetime
import json
import re
import subprocess
import sys
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.brain import models as brain
from aibos_api.modules.identity.businesses import Category
from aibos_api.modules.snapshots import document as doc
from aibos_api.modules.snapshots import service as snapshot_service
from aibos_api.modules.snapshots.compiler import compile_document
from aibos_api.modules.snapshots.json_schema import REGENERATE, SCHEMA_PATHS, render

NOW = datetime.datetime(2026, 12, 2, 12, 0, tzinfo=datetime.UTC)
LATER = NOW + datetime.timedelta(days=30)
BUSINESS = doc.BusinessFacts(
    name="מספרת דנה", category=Category.HAIR_SALON, time_zone="Asia/Jerusalem"
)


def ident(n: int) -> uuid.UUID:
    return uuid.UUID(int=n)


def day(n: int, at: datetime.datetime = NOW, **fields: Any) -> brain.HoursEntry:
    base: dict[str, Any] = {"id": ident(n), "source": "owner", "updated_at": at}
    return brain.HoursEntry.model_validate({**base, **fields})


def service(
    n: int, name: str, at: datetime.datetime = NOW, **fields: Any
) -> brain.ServiceEntry:
    base = {"id": ident(n), "source": "owner", "updated_at": at, "name": name}
    return brain.ServiceEntry.model_validate({**base, **fields})


def sample(at: datetime.datetime = NOW) -> brain.Brain:
    return brain.Brain.model_validate(
        {
            "business_id": ident(99),
            "location": brain.LocationEntry.model_validate(
                {"source": "owner", "updated_at": at, "city": "תל אביב"}
            ),
            "hours": [
                day(1, at, weekday=0, opens_at="09:00", closes_at="17:00"),
                day(2, at, weekday=5, is_closed=True),
                day(3, at, on_date="2027-04-22", is_closed=True, note="חג"),
            ],
            "services": [
                service(
                    4,
                    "תספורת",
                    at,
                    price_kind="fixed",
                    price_amount="180",
                    duration_minutes=45,
                ),
                service(5, "צבע", at, price_kind="from", price_amount=Decimal("250.5")),
                service(6, "ייעוץ", at, price_kind="on_consultation"),
                service(7, "פן", at),
            ],
            "employees": [],
            "policies": [
                brain.PolicyEntry.model_validate(
                    {
                        "id": ident(8),
                        "source": "owner",
                        "updated_at": at,
                        "topic": "deposit",
                        "statement": "אין מקדמה",
                    }
                )
            ],
            "faqs": [],
            "preferences": brain.PreferencesEntry.model_validate(
                {"source": "owner", "updated_at": at, "languages": ["he", "en"]}
            ),
        }
    )


def test_the_same_brain_gives_the_same_bytes_and_hash_whatever_the_clock() -> None:
    first = compile_document(BUSINESS, sample(NOW))
    again = compile_document(BUSINESS, sample(NOW))
    later = compile_document(BUSINESS, sample(LATER))  # every `updated_at` differs
    assert first.text == again.text == later.text
    assert first.content_hash == again.content_hash == later.content_hash
    assert first.content_hash == doc.content_hash_of(first.text)
    assert len(first.content_hash) == 64
    # Characters, not bytes: Hebrew is one character each, written as itself.
    assert first.size_chars == len(first.text) < len(first.text.encode())
    assert "מספרת דנה" in first.text and "\\u" not in first.text
    # No time and no user: not a key, not a value.
    assert not re.search(
        r'"(created_at|updated_at|updated_by|published_by)"', first.text
    )
    assert NOW.isoformat()[:10] not in first.text


def test_the_hash_does_not_depend_on_key_order_or_number_form() -> None:
    compiled = compile_document(BUSINESS, sample())
    parsed = json.loads(compiled.text)

    def reversed_keys(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: reversed_keys(v) for k, v in reversed(list(value.items()))}
        if isinstance(value, list):
            return [reversed_keys(v) for v in value]
        return value

    # What `jsonb` hands back: the same value, other key order.
    assert doc.canonical_text(reversed_keys(parsed)) == compiled.text
    # The model reads the stored form back, and writes the same bytes again.
    again = doc.SnapshotDocument.model_validate(reversed_keys(parsed))
    assert again == compiled.document
    assert doc.canonical_text(again.model_dump(mode="json")) == compiled.text


def test_a_price_has_one_written_form_and_unknown_stays_unknown() -> None:
    document = compile_document(BUSINESS, sample()).document
    cut, colour, consult, blow = document.services
    assert cut.price == doc.Price(kind="fixed", amount="180.00", currency="ILS")  # type: ignore[arg-type]
    assert colour.price is not None and colour.price.amount == "250.50"
    assert consult.price is not None
    assert (consult.price.kind, consult.price.amount) == ("on_consultation", None)
    # A service nobody priced: no price at all, and no duration: never 0 or free.
    assert (blow.price, blow.duration_minutes) == (None, None)
    assert cut.duration_minutes == 45
    free = compile_document(
        BUSINESS,
        sample().model_copy(
            update={
                "services": [service(1, "Free", price_kind="fixed", price_amount=0)]
            }
        ),
    ).document.services[0]
    assert free.price is not None and free.price.amount == "0.00"


def test_hours_name_the_weekdays_and_a_missing_day_is_missing_not_closed() -> None:
    document = compile_document(BUSINESS, sample()).document
    assert [(d.day.value, d.is_closed) for d in document.hours.weekly] == [
        ("sunday", False),
        ("friday", True),
    ]  # Monday to Thursday and Saturday were never described: no entry
    (holiday,) = document.hours.dates
    assert (holiday.date, holiday.is_closed, holiday.note) == (
        datetime.date(2027, 4, 22),
        True,
        "חג",
    )
    sunday, friday = document.hours.weekly
    assert (sunday.opens_at, sunday.closes_at) == ("09:00", "17:00")
    assert (friday.opens_at, friday.closes_at) == (None, None)


def test_every_entry_keeps_its_row_id_and_source_and_the_order_is_the_brains() -> None:
    document = compile_document(BUSINESS, sample()).document
    assert [s.id for s in document.services] == [ident(4), ident(5), ident(6), ident(7)]
    assert document.policies[0].id == ident(8)
    assert document.location is not None and document.location.street is None
    assert {s.source for s in document.services} == {doc.Source.OWNER}


def test_a_missing_location_or_preferences_is_null_and_not_a_blocker() -> None:
    bare = sample().model_copy(update={"location": None, "preferences": None})
    compiled = compile_document(BUSINESS, bare)
    assert (compiled.document.location, compiled.document.preferences) == (None, None)
    assert doc.publish_blockers(compiled.document, compiled.size_chars) == ()


def test_the_refusals_are_found_together_and_in_a_fixed_order() -> None:
    empty = compile_document(BUSINESS, brain.Brain(business_id=ident(1)))
    assert doc.publish_blockers(empty.document, empty.size_chars) == (
        doc.PublishReason.NO_SERVICES,
        doc.PublishReason.NO_WEEKLY_HOURS,
    )
    only_dates = sample().model_copy(
        update={"hours": [day(3, on_date="2027-04-22", is_closed=True)]}
    )
    c = compile_document(BUSINESS, only_dates)
    assert doc.publish_blockers(c.document, c.size_chars) == (
        doc.PublishReason.NO_WEEKLY_HOURS,
    )
    big = sample().model_copy(
        update={
            "services": [
                service(i, f"S{i}", description="x" * 1000) for i in range(1, 70)
            ]
        }
    )
    c = compile_document(BUSINESS, big)
    assert c.size_chars > doc.MAX_SIZE_CHARS
    assert doc.publish_blockers(c.document, c.size_chars) == (
        doc.PublishReason.DOCUMENT_TOO_LARGE,
    )
    assert doc.publish_blockers(c.document, doc.MAX_SIZE_CHARS) == ()


def test_the_services_limit_is_the_databases() -> None:
    migration = next(
        Path(__file__).parents[3].glob("supabase/migrations/*_snapshots.sql")
    )
    found = re.search(r"size_chars between 1 and (\d+)", migration.read_text("utf-8"))
    assert found is not None and int(found.group(1)) == doc.MAX_SIZE_CHARS


def test_a_document_the_model_refuses_is_not_built() -> None:
    good = json.loads(compile_document(BUSINESS, sample()).text)
    changes: list[Callable[[dict[str, Any]], object]] = [
        lambda d: d.update(schema_version=3),
        lambda d: d.update(schema_version=1),  # a version 1 has no configuration
        lambda d: d.pop("configuration"),
        lambda d: d["configuration"].update(take_message=False),
        lambda d: d["configuration"].update(outside_hours="whenever"),
        lambda d: d["configuration"]["handoff_rules"].append(
            {"condition": "nobody", "action": "hand_off"}
        ),
        lambda d: d["configuration"].update(extra=1),
        lambda d: d.update(extra=1),
        lambda d: d["services"][0]["price"].update(amount="180"),
        lambda d: d["services"][0]["price"].update(currency="USD"),
        lambda d: d["hours"]["weekly"][0].update(opens_at="9am"),
        lambda d: d["hours"]["weekly"][0].update(day="someday"),
        lambda d: d["services"][0].pop("price"),
    ]
    for change in changes:
        bad = json.loads(json.dumps(good))
        change(bad)
        with pytest.raises(ValueError):
            doc.SnapshotDocument.model_validate(bad)


def test_a_refused_value_is_not_in_the_error_text() -> None:
    """The document and the service's models too: an uncaught `ValidationError` reaches
    a log and must not carry the salon's text (review E1)."""
    private_text = "0501234567 hers alone"
    good = json.loads(compile_document(BUSINESS, sample()).text)
    good["location"]["phone"] = 5  # the wrong type
    good["services"][0]["price"]["amount"] = private_text
    good["business"]["name"] = private_text
    good["extra"] = private_text
    with pytest.raises(ValueError) as refused:
        doc.SnapshotDocument.model_validate(good)
    assert "validation errors" in str(refused.value)
    assert private_text not in str(refused.value)
    row = {
        "id": ident(1),
        "version": private_text,
        "content_hash": private_text,
        "is_live": private_text,
    }
    with pytest.raises(ValueError) as refused:
        snapshot_service.SnapshotSummary.model_validate(row)
    assert private_text not in str(refused.value)


def test_the_documents_enums_are_the_brains() -> None:
    for mine, theirs in (
        (doc.Source, brain.Source),
        (doc.PriceKind, brain.PriceKind),
        (doc.PolicyTopic, brain.PolicyTopic),
        (doc.ReplyLength, brain.ReplyLength),
    ):
        assert [(m.name, m.value) for m in mine] == [
            (t.name, t.value) for t in theirs
        ], mine.__name__
    assert [d.value for d in doc.Weekday] == [
        "sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    ]  # fmt: skip


def test_the_document_module_does_not_load_a_brain_type() -> None:
    # What `receptionist` imports: a fresh interpreter, so earlier tests cannot hide it.
    code = (
        "import sys, aibos_api.modules.snapshots.document;"
        "bad = [m for m in sys.modules if m.startswith('aibos_api.modules.brain')];"
        "sys.exit(1 if bad else 0)"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, check=False
    )
    assert result.returncode == 0, result.stderr.decode()


FROZEN = Path(__file__).parents[3] / "packages/domain-schemas/snapshot-v1.frozen.json"


def test_a_stored_version_one_document_still_reads() -> None:
    """The frozen file is a published v1 document and its hash, written once. Stored
    snapshots can never be rewritten (ADR-005), so today's model must still parse it,
    write the same bytes and read back what the database would hold."""
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    stored = frozen["document"]
    assert stored["schema_version"] == 1
    reader = doc.SnapshotDocument.model_validate(stored)
    assert reader.schema_version == 1 and reader.configuration is None
    try:
        parsed = doc.SnapshotDocumentV1.model_validate(stored)
    except ValueError as error:
        pytest.fail(
            "A stored version-1 snapshot no longer parses, so the document's shape "
            "changed. A changed shape needs a new schema_version with its own types; "
            f"regenerating the JSON Schema does not help.\n{error}"
        )
    again = doc.canonical_text(parsed.model_dump(mode="json"))
    assert again == doc.canonical_text(stored), (
        "The model no longer writes a stored v1 document back as it was: a changed "
        "shape needs a new schema_version, not a regenerate."
    )
    assert doc.content_hash_of(again) == frozen["content_hash"]
    assert len(again) == frozen["size_chars"]
    # It is a whole document, so a new optional section cannot slip past it: every
    # field of every type in it is present.
    assert parsed.location is not None and parsed.preferences is not None
    assert parsed.hours.weekly and parsed.hours.dates and parsed.employees
    assert {s.price.kind.value for s in parsed.services if s.price} == {
        "fixed", "from", "on_consultation",
    }  # fmt: skip
    assert any(s.price is None for s in parsed.services)


@pytest.mark.parametrize("source", ["website", "file", "interview"])
def test_a_version_one_document_may_name_the_sources_of_t201(source: str) -> None:
    """Each fact keeps the source it was approved with, through a store and a read."""
    stored = json.loads(FROZEN.read_text(encoding="utf-8"))["document"]
    stored["location"]["source"] = stored["services"][0]["source"] = source
    parsed = doc.SnapshotDocumentV1.model_validate(stored)
    assert parsed.model_dump(mode="json") == stored
    assert doc.SnapshotDocument.model_validate(stored).location is not None
    with pytest.raises(ValueError):
        stored["location"]["source"] = "model"
        doc.SnapshotDocument.model_validate(stored)


@pytest.mark.parametrize("version", [1, 2])
def test_the_committed_json_schemas_are_the_models(version: int) -> None:
    path = SCHEMA_PATHS[version]
    committed = path.read_text(encoding="utf-8") if path.exists() else ""
    assert committed == render(version), (
        f"{path.name} is stale: regenerate it with\n  {REGENERATE}\n"
        "But if test_a_stored_version_one_document_still_reads failed too, the model "
        "changed a published shape: that needs a new schema_version, not a regenerate."
    )
    schema = json.loads(committed)
    assert schema["properties"]["schema_version"] == {
        "const": version, "title": "Schema Version", "type": "integer",
    }  # fmt: skip
    # Version 2 is version 1 and a required configuration (T301).
    assert ("configuration" in schema["required"]) == (version == 2)


def test_the_published_version_is_two_and_the_reader_takes_both() -> None:
    assert doc.SCHEMA_VERSION == 2 and doc.READABLE_VERSIONS == (1, 2)
    compiled = compile_document(BUSINESS, sample())
    assert compiled.document.schema_version == 2
    assert compiled.document.configuration is not None
    # Strictly a version 2, and the reader reads the same bytes back.
    assert doc.SnapshotDocumentV2.model_validate_json(compiled.text) == (
        doc.SnapshotDocumentV2.model_validate(compiled.document.model_dump(mode="json"))
    )
    assert doc.SnapshotDocument.model_validate_json(compiled.text) == compiled.document


def test_a_brain_with_no_configuration_publishes_the_defaults() -> None:
    """No row is Q4's defaults, and saving the defaults changes nothing published."""
    empty = compile_document(BUSINESS, sample())
    configuration = empty.document.configuration
    assert configuration is not None
    assert configuration.model_dump(mode="json") == {
        "take_message": True,
        "handoff": True,
        "capture_lead": False,
        "book": False,
        "upselling": False,
        "outside_hours": "as_usual",
        "handoff_rules": [
            {"condition": "asks_for_person", "action": "hand_off"},
            {"condition": "complaint", "action": "hand_off"},
        ],
    }
    saved = sample().model_copy(
        update={
            "configuration": brain.ConfigurationEntry(
                source=brain.Source.OWNER, updated_at=LATER
            )
        }
    )
    assert compile_document(BUSINESS, saved).content_hash == empty.content_hash


def test_a_chosen_configuration_is_compiled_whole_and_changes_the_hash() -> None:
    chosen = brain.ConfigurationEntry(
        source=brain.Source.OWNER,
        updated_at=NOW,
        book=True,
        capture_lead=True,
        upselling=True,
        handoff=False,
        outside_hours=brain.OutsideHours.MESSAGE_ONLY,
        handoff_rules=[
            brain.HandoffRule(
                condition=brain.HandoffCondition.BOOKING_FAILED,
                action=brain.RuleAction.TAKE_MESSAGE,
            )
        ],
    )
    base = compile_document(BUSINESS, sample())
    made = compile_document(
        BUSINESS, sample().model_copy(update={"configuration": chosen})
    )
    assert made.content_hash != base.content_hash
    configuration = json.loads(made.text)["configuration"]
    assert configuration == {
        "take_message": True,
        "handoff": False,
        "capture_lead": True,
        "book": True,
        "upselling": True,
        "outside_hours": "message_only",
        "handoff_rules": [{"condition": "booking_failed", "action": "take_message"}],
    }
    # No source, time or user: only what she may do.
    assert "updated_at" not in made.text.split('"configuration"')[1]


def test_the_documents_configuration_enums_are_the_brains() -> None:
    for mine, theirs in (
        (doc.OutsideHours, brain.OutsideHours),
        (doc.HandoffCondition, brain.HandoffCondition),
        (doc.RuleAction, brain.RuleAction),
    ):
        assert [(m.name, m.value) for m in mine] == [
            (t.name, t.value) for t in theirs
        ], mine.__name__
