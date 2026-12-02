"""Compile the Brain into a snapshot document. A pure function: no database, no clock,
no randomness, so the same Brain gives the same document, bytes and hash.

The Brain arrives in its stable order (`brain.models.Brain`), which this keeps. A
timestamp, `updated_at` or user id is never copied. The Brain is read table by table,
so the rows handed in may mix an edit that committed in the middle of the read; every
row is an approved fact, so each is still true, and that is accepted (nothing here
retries).
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from aibos_api.modules.brain.models import Brain
from aibos_api.modules.snapshots.document import (
    CURRENCY,
    SCHEMA_VERSION,
    BusinessFacts,
    SnapshotDocument,
    Weekday,
    canonical_text,
    content_hash_of,
)

_WEEKDAYS = list(Weekday)
_CENT = Decimal("0.01")


@dataclass(frozen=True)
class CompiledSnapshot:
    """A document and its bytes. `text` is what is stored and hashed."""

    document: SnapshotDocument
    text: str
    content_hash: str
    size_chars: int


def _amount(value: Decimal) -> str:
    """One written form: two decimals, no exponent (`180` and `180.0` both give
    `180.00`)."""
    return format(value.quantize(_CENT), "f")


def _day(entry: Any) -> dict[str, Any]:
    return {
        "id": entry.id,
        "source": entry.source.value,
        "is_closed": entry.is_closed,
        "opens_at": entry.opens_at,
        "closes_at": entry.closes_at,
        "break_starts_at": entry.break_starts_at,
        "break_ends_at": entry.break_ends_at,
        "note": entry.note,
    }


def compile_document(business: BusinessFacts, brain: Brain) -> CompiledSnapshot:
    """The Brain of `business` as a validated document and its canonical bytes."""
    location = brain.location
    preferences = brain.preferences
    data: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "business": business.model_dump(mode="json"),
        "location": None
        if location is None
        else {
            "source": location.source.value,
            "city": location.city,
            "street": location.street,
            "phone": location.phone,
            "email": location.email,
            "website": location.website,
            "arrival_notes": location.arrival_notes,
        },
        "hours": {
            "weekly": [
                {"day": _WEEKDAYS[h.weekday].value, **_day(h)}
                for h in brain.hours
                if h.weekday is not None
            ],
            "dates": [
                {"date": h.on_date.isoformat(), **_day(h)}
                for h in brain.hours
                if h.on_date is not None
            ],
        },
        "services": [
            {
                "id": s.id,
                "source": s.source.value,
                "name": s.name,
                "description": s.description,
                "price": None
                if s.price_kind is None
                else {
                    "kind": s.price_kind.value,
                    "amount": None
                    if s.price_amount is None
                    else _amount(s.price_amount),
                    "currency": CURRENCY,
                },
                "duration_minutes": s.duration_minutes,
            }
            for s in brain.services
        ],
        "employees": [
            {
                "id": e.id,
                "source": e.source.value,
                "name": e.name,
                "role": e.role,
                "specialties": e.specialties,
                "notes": e.notes,
            }
            for e in brain.employees
        ],
        "policies": [
            {
                "id": p.id,
                "source": p.source.value,
                "topic": p.topic.value,
                "statement": p.statement,
            }
            for p in brain.policies
        ],
        "faqs": [
            {
                "id": f.id,
                "source": f.source.value,
                "question": f.question,
                "answer": f.answer,
            }
            for f in brain.faqs
        ],
        "preferences": None
        if preferences is None
        else {
            "source": preferences.source.value,
            "tone": preferences.tone,
            "reply_length": None
            if preferences.reply_length is None
            else preferences.reply_length.value,
            "greeting": preferences.greeting,
            "languages": list(preferences.languages),
            "topics_to_avoid": preferences.topics_to_avoid,
            "handoff_rules": preferences.handoff_rules,
        },
    }
    document = SnapshotDocument.model_validate(data)
    text = canonical_text(document.model_dump(mode="json"))
    return CompiledSnapshot(document, text, content_hash_of(text), len(text))
