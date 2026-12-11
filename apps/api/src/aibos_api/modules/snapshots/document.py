"""The snapshot document (schema versions 1 and 2): the typed shape of what is
published.

A snapshot is the Brain compiled into one self-contained document. This module holds
only the document's own types and the rules about its bytes; it imports no `brain`
type, so `receptionist` can read a snapshot without knowing the Brain's tables
(overview section 3). `compiler` builds a document from the Brain; `service` stores
it.

WHAT MAKES THE BYTES STABLE. The same Brain must give the same bytes and the same
hash, so the document holds no timestamps and no user ids, every list has the Brain's
stable order, and every value has one written form: a price is the text `"180.00"`
(never a float, never `180`), a date is `"2027-04-22"`, a time is `"09:00"`, a weekday
is a name. There are no floats at all, so a document read back from `jsonb` (which
keeps neither key order nor number formatting) gives back the same value.

WHAT THE HASH COVERS. `canonical_text` is the document as compact JSON with its keys
sorted and Hebrew written as itself (not `\\uXXXX`). `content_hash` is the SHA-256 of
that text in UTF-8; `size_chars` is the text's length in characters. A document read
from the database is hashed from its parsed value in the same way, so it verifies
against the stored hash whatever order `jsonb` returned its keys in.

UNKNOWN STAYS UNKNOWN. Every optional field is present and `null` when the Brain does
not know it: a service without a price has `price: null`, a service without a duration
has `duration_minutes: null`, and a weekday nobody described is missing from
`hours.weekly`; none of them becomes 0, "free" or "closed".

A PUBLISHED SHAPE IS FROZEN. Snapshots are immutable and are read back through these
types for as long as they exist, so a change to them that a stored version-1 document
no longer fits (a new required field, a renamed one, a narrower pattern) is a new
`schema_version` with its own types, never an edit of version 1 plus a regenerated
JSON Schema. `packages/domain-schemas/snapshot-v1.frozen.json` is one such stored
document; `test_snapshot_document.py` fails when it stops reading.

VERSION 2 (T301) adds one required section, `configuration`: what the receptionist may
do, upselling, what happens outside opening hours and the typed handoff rules. What is
published now is version 2 (`SCHEMA_VERSION`); every stored version-1 document keeps
reading through `SnapshotDocument`, which reads both: for a version 1 `configuration` is
`None`, and a reader treats that as "no booking, no lead; message and handoff as in
Phase 2". `SnapshotDocumentV1` and `SnapshotDocumentV2` are the strict shapes of each
version, the ones the committed JSON Schemas are made from.

Each entry keeps the id of its Brain row and its `source`, so a later task can show the
facts an answer used. The two one-row sections (`location`, `preferences`) have no id.
"""

import datetime
import hashlib
import json
import uuid
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from aibos_api.modules.identity.businesses import Category

SCHEMA_VERSION = 2
READABLE_VERSIONS = (1, 2)
# The most characters a document may have. The same number as the `snapshots.size_chars`
# check in the migration (a unit test compares them); the service refuses first.
MAX_SIZE_CHARS = 60_000
CURRENCY = "ILS"


class Source(StrEnum):
    """Who stands behind a fact (the same as the Brain's). Every version published
    before T201 says `owner`; widening this list is not a new schema version, because
    each of them still reads the same."""

    OWNER = "owner"
    WEBSITE = "website"
    FILE = "file"
    INTERVIEW = "interview"


class PriceKind(StrEnum):
    FIXED = "fixed"
    FROM = "from"
    ON_CONSULTATION = "on_consultation"


class PolicyTopic(StrEnum):
    CANCELLATION = "cancellation"
    LATE_ARRIVAL = "late_arrival"
    NO_SHOW = "no_show"
    DEPOSIT = "deposit"
    PAYMENT_METHODS = "payment_methods"
    CHILDREN = "children"
    WALK_INS = "walk_ins"
    REFUNDS = "refunds"
    SENSITIVITY_TEST = "sensitivity_test"
    GIFT_VOUCHERS = "gift_vouchers"
    PRODUCT_RETURNS = "product_returns"
    PETS = "pets"


class ReplyLength(StrEnum):
    SHORT = "short"
    BALANCED = "balanced"
    DETAILED = "detailed"


class OutsideHours(StrEnum):
    AS_USUAL = "as_usual"
    MESSAGE_ONLY = "message_only"


class HandoffCondition(StrEnum):
    ASKS_FOR_PERSON = "asks_for_person"
    COMPLAINT = "complaint"
    UNKNOWN_ANSWER = "unknown_answer"
    BOOKING_FAILED = "booking_failed"


class RuleAction(StrEnum):
    HAND_OFF = "hand_off"
    TAKE_MESSAGE = "take_message"


class Weekday(StrEnum):
    """In the order of the Brain's numbers: 0 is Sunday."""

    SUNDAY = "sunday"
    MONDAY = "monday"
    TUESDAY = "tuesday"
    WEDNESDAY = "wednesday"
    THURSDAY = "thursday"
    FRIDAY = "friday"
    SATURDAY = "saturday"


Clock = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
# Shekels with two decimals, as text: 0.00 to 100000.00.
Amount = Annotated[str, StringConstraints(pattern=r"^\d{1,6}\.\d{2}$")]


class _Model(BaseModel):
    # A refused value is salon text or a phone number: an error that reaches a log must
    # not carry it (the message names the field and the rule, never the input).
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class BusinessFacts(_Model):
    """From `businesses`, not from the Brain."""

    name: str
    category: Category
    time_zone: str


class Location(_Model):
    source: Source
    city: str
    street: str | None
    phone: str | None
    email: str | None
    website: str | None
    arrival_notes: str | None


class _Day(_Model):
    """One day: closed (no times) or open (`opens_at` before `closes_at`, and an
    optional break inside)."""

    id: uuid.UUID
    source: Source
    is_closed: bool
    opens_at: Clock | None
    closes_at: Clock | None
    break_starts_at: Clock | None
    break_ends_at: Clock | None
    note: str | None


class WeeklyDay(_Day):
    day: Weekday


class DatedDay(_Day):
    """A date that replaces the weekly day for that date."""

    date: datetime.date


class Hours(_Model):
    """`weekly` lists the weekdays the owner described, Sunday first; a weekday that is
    not there is not known. `dates` lists the dated days, earliest first."""

    weekly: list[WeeklyDay]
    dates: list[DatedDay]


class Price(_Model):
    """`amount` is null exactly when `kind` is `on_consultation`."""

    kind: PriceKind
    amount: Amount | None
    currency: Literal["ILS"]


class Service(_Model):
    id: uuid.UUID
    source: Source
    name: str
    description: str | None
    price: Price | None
    duration_minutes: int | None


class Employee(_Model):
    id: uuid.UUID
    source: Source
    name: str
    role: str | None
    specialties: str | None
    notes: str | None


class Policy(_Model):
    id: uuid.UUID
    source: Source
    topic: PolicyTopic
    statement: str


class Faq(_Model):
    id: uuid.UUID
    source: Source
    question: str
    answer: str


class Preferences(_Model):
    source: Source
    tone: str | None
    reply_length: ReplyLength | None
    greeting: str | None
    languages: list[str]
    topics_to_avoid: str | None
    handoff_rules: str | None


class HandoffRule(_Model):
    condition: HandoffCondition
    action: RuleAction


class Configuration(_Model):
    """What the receptionist may do (version 2). `take_message` is always true: it is
    her fallback when anything else is refused or fails. Booking additionally needs a
    calendar at run time; this says only what the owner allows. One rule per
    condition, at most 10."""

    take_message: Literal[True]
    handoff: bool
    capture_lead: bool
    book: bool
    upselling: bool
    outside_hours: OutsideHours
    handoff_rules: list[HandoffRule]


class _Document(_Model):
    """The sections both versions have. `schema_version` is first so that the committed
    JSON Schemas keep it first; each class below narrows it."""

    schema_version: int
    business: BusinessFacts
    location: Location | None
    hours: Hours
    services: list[Service]
    employees: list[Employee]
    policies: list[Policy]
    faqs: list[Faq]
    preferences: Preferences | None


class SnapshotDocumentV1(_Document):
    """The compiled Brain of one business, schema version 1."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, title="SnapshotDocument"
    )

    schema_version: Literal[1]


class SnapshotDocumentV2(_Document):
    """The compiled Brain of one business, schema version 2: version 1 and the
    receptionist's configuration."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, title="SnapshotDocument"
    )

    schema_version: Literal[2]
    configuration: Configuration


class SnapshotDocument(_Document):
    """The compiled Brain of one business, as a reader sees it: version 1 or 2.
    `configuration` is None exactly for a version 1 (it has none), and is there for a
    version 2."""

    schema_version: Literal[1, 2]
    configuration: Configuration | None = None

    @model_validator(mode="after")
    def _configuration_follows_the_version(self) -> Self:
        if (self.schema_version == 2) != (self.configuration is not None):
            raise ValueError("configuration is in a version 2 document and only there")
        return self


# The bytes -------------------------------------------------------------------------


def canonical_text(document: Mapping[str, Any]) -> str:
    """The one written form of a document (see the module docstring). `document` is a
    parsed JSON object: what `model_dump(mode="json")` gives, or what `jsonb`
    returns."""
    return json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def content_hash_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class PublishReason(StrEnum):
    """Why a document cannot be published. Codes, never Brain text."""

    NO_SERVICES = "no_services"
    NO_WEEKLY_HOURS = "no_weekly_hours"
    DOCUMENT_TOO_LARGE = "document_too_large"


def publish_blockers(
    document: SnapshotDocument, size_chars: int
) -> tuple[PublishReason, ...]:
    """The refusals of publishing, all of them, in a fixed order. A missing location or
    preferences section is not one: the receptionist says it does not know."""
    found: list[PublishReason] = []
    if not document.services:
        found.append(PublishReason.NO_SERVICES)
    if not document.hours.weekly:
        found.append(PublishReason.NO_WEEKLY_HOURS)
    if size_chars > MAX_SIZE_CHARS:
        found.append(PublishReason.DOCUMENT_TOO_LARGE)
    return tuple(found)
