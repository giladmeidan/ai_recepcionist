"""The Brain's typed models: what a caller writes (`*Data`) and what is read (`*Entry`).

Each `*Data` model refuses what the table's check constraints refuse (migration
`brain_tables`), so a refused write is a `ValidationError` before any SQL. The database
stays the backstop. Rules, all mirrored from the migration:

- Text is cleaned (see "Text" below: invisible format characters are stripped, control
  characters refused), trimmed, then must be non-empty and at most the column's length,
  counted after cleaning. A one-line field holds no line break. Optional means `None`,
  and `None` means "not known": never 0, "closed" or "none". An empty string is not
  "not known": it is refused.
- A price has an amount exactly when its kind is `fixed` or `from`. A day is closed (no
  times) or open (`opens_at` before `closes_at`, an optional break strictly inside).
  Times are `"HH:MM"` text from 00:00 to 23:59: a salon that closes at midnight closes
  at 23:59. A date lies from 2020-01-01 to 2100-12-31, both inclusive. (The database
  refuses `24:00` and `infinity` too, with the same limits: the driver cannot read them
  back, so a row holding one would break reading the whole Brain.)
- The models forbid extra fields, so a caller can never send `id`, `business_id`,
  `source`, `updated_by`, `updated_at` or `created_at`: the server makes them.

`*Entry` is a row read back: the same fields plus `id` (not on the two one-row tables,
whose key is the business), `source` and `updated_at`. Every model is frozen. The lists
that live in Python only (policy topics, reply lengths, the order of languages) are the
migration's "the list is in Python".
"""

import datetime
import re
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    GetCoreSchemaHandler,
    StrictBool,
    StrictStr,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    model_validator,
)
from pydantic_core import InitErrorDetails, PydanticCustomError, core_schema


class EntryKind(StrEnum):
    """One value per Brain table."""

    LOCATION = "location"
    HOURS = "hours"
    SERVICE = "service"
    EMPLOYEE = "employee"
    POLICY = "policy"
    FAQ = "faq"
    PREFERENCES = "preferences"
    # The receptionist's typed configuration (T301). The owner's path only: it is never
    # suggested, so no suggestion, review or interview code handles it (`OWNER_ONLY`).
    CONFIGURATION = "configuration"


# The kinds an extracted fact can never be about, and that have no suggestion, review or
# interview path: the database refuses a proposal of them from any source but the owner.
OWNER_ONLY = frozenset({EntryKind.CONFIGURATION})


class ReviewKind(StrEnum):
    """The kinds a suggestion, an origin or the setup interview can be about:
    `EntryKind` without `OWNER_ONLY`. A wire model that can never hold the
    configuration says so with this type, so the screens' types leave it out too (a
    test keeps the two lists the same)."""

    LOCATION = "location"
    HOURS = "hours"
    SERVICE = "service"
    EMPLOYEE = "employee"
    POLICY = "policy"
    FAQ = "faq"
    PREFERENCES = "preferences"


class Source(StrEnum):
    """Who stands behind a row's present values: the same strings as the tables'
    `source` check. `interview` is what the setup agent infers; what the owner said is
    `owner`."""

    OWNER = "owner"
    WEBSITE = "website"
    FILE = "file"
    INTERVIEW = "interview"


class PriceKind(StrEnum):
    FIXED = "fixed"
    FROM = "from"
    ON_CONSULTATION = "on_consultation"


class PolicyTopic(StrEnum):
    """The known policy topics. A new one is a line here, not a migration."""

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
    """What she does when the business is closed: answer as usual (booking takes the
    next free slot), or only take a message. The list is also a check in the
    migration `receptionist_configuration`."""

    AS_USUAL = "as_usual"
    MESSAGE_ONLY = "message_only"


class HandoffCondition(StrEnum):
    """When a typed handoff rule applies: a closed list, one rule per condition (also
    checked by the migration)."""

    ASKS_FOR_PERSON = "asks_for_person"
    COMPLAINT = "complaint"
    UNKNOWN_ANSWER = "unknown_answer"
    BOOKING_FAILED = "booking_failed"


class RuleAction(StrEnum):
    """What a handoff rule does: hand the conversation to a person, or take a
    message."""

    HAND_OFF = "hand_off"
    TAKE_MESSAGE = "take_message"


# Text -----------------------------------------------------------------------------
#
# What a caller writes is cleaned and checked the same way for every text field
# (the owner's rule of T077, for names, applied to the whole Brain; review E2). Text
# reaches an immutable document and later a prompt, and pasted Hebrew carries invisible
# marks, so:
#   1. Format characters (Unicode category Cf: RLM, LRM, ZWJ, ZWNJ, the bidi overrides
#      and isolates, the BOM, the soft hyphen, the tag characters) are STRIPPED QUIETLY,
#      never refused. This also removes the joiner of an emoji sequence: accepted.
#   2. U+2028 and U+2029 are line breaks: refused in a one-line field, `\n` in a
#      multi-line one. A pasted `\r\n` becomes `\n`.
#   3. Any other control character (Cc: NUL, ESC, DEL, NEL, a lone `\r` ...) is refused,
#      except `\n` and `\t` in a multi-line field. A one-line field has neither inside
#      its text; at either end they are only spacing and are trimmed, as before.
#   4. A lone surrogate is refused (it cannot be sent as UTF-8).
#   5. The text is trimmed, must not be empty (a text of only invisible marks is
#      empty), and its length is counted AFTER all of this.
#   6. A text longer than `RAW_FACTOR` times its limit is refused as too long before any
#      of this: the steps above read it character by character, and the whole process
#      waits for them.
# The database's checks stay the backstop: they allow more (a tab in a one-line field,
# an ESC), so a row written before these rules, or by raw SQL, still reads: a stored
# row is validated with `STORED` as the context, which skips the cleaning (the
# database already guaranteed it is trimmed, non-blank and short enough).
STORED = {"stored": True}
RAW_FACTOR = 20

# `\S` and `strip()` agree with the database's `^\S([^\r\n]*\S)?$` on what is left.
_LINE = re.compile(r"\S([^\r\n]*\S)?")
_TEXT = re.compile(r"\S([\s\S]*\S)?")
_SURROGATE = re.compile("[\ud800-\udfff]")
_SEPARATORS = ("\u2028", "\u2029")
_SPACING = {"\n", "\t", "\r"}  # the controls a paste leaves around a value


@dataclass(frozen=True)
class Text:
    """The cleaning and checks above, with the field's limit kept as data: a test reads
    `limit` from the models and compares it with the database's column check, so the
    two cannot drift apart unseen. Used as `Annotated[StrictStr, line(80)]`."""

    limit: int
    lines: bool

    def __get_pydantic_core_schema__(
        self, source: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        return core_schema.with_info_after_validator_function(
            self.clean, handler(source)
        )

    def clean(self, value: str, info: ValidationInfo) -> str:
        if info.context is not None and info.context.get("stored"):
            return value
        too_long = f"must be at most {self.limit} characters"
        if len(value) > self.limit * RAW_FACTOR:
            raise ValueError(too_long)
        if _SURROGATE.search(value):
            raise ValueError("must not contain a lone surrogate")
        kept = "".join(c for c in value if unicodedata.category(c) != "Cf")
        if self.lines:
            kept = kept.replace("\r\n", "\n")
            for separator in _SEPARATORS:
                kept = kept.replace(separator, "\n")
        elif any(s in kept for s in _SEPARATORS):
            raise ValueError("must be one non-blank line")
        if any(unicodedata.category(c) == "Cc" and c not in _SPACING for c in kept):
            raise ValueError("must not contain control characters")
        trimmed = kept.strip()  # a tab or a newline at either end is only spacing
        inside = {"\r"} if self.lines else _SPACING
        if any(c in inside for c in trimmed):
            raise ValueError(
                "must not contain control characters"
                if self.lines
                else "must be one non-blank line"
            )
        if (_TEXT if self.lines else _LINE).fullmatch(trimmed) is None:
            raise ValueError("must not be blank")
        if len(trimmed) > self.limit:
            raise ValueError(too_long)
        return trimmed


def line(limit: int) -> Text:
    """A one-line field of at most `limit` characters, after cleaning."""
    return Text(limit, lines=False)


def block(limit: int) -> Text:
    """A field that may span lines, at most `limit` characters, after cleaning."""
    return Text(limit, lines=True)


# Times ----------------------------------------------------------------------------

# `[0-9]`, not `\d`: that one takes every script's digits, and Postgres does not.
_CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
FIRST_DATE = datetime.date(2020, 1, 1)
LAST_DATE = datetime.date(2100, 12, 31)


def _clock(value: str) -> str:
    if _CLOCK.fullmatch(value) is None:
        raise ValueError('must be a time as "HH:MM" (00:00 to 23:59)')
    return value


Clock = Annotated[StrictStr, AfterValidator(_clock)]


class _Model(BaseModel):
    # A refused value is salon text or a phone number: an error that reaches a log must
    # not carry it (the message names the field and the rule, never the input).
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


# What a caller writes ---------------------------------------------------------------


class LocationData(_Model):
    """Where the business is. Name, category and time zone stay on `businesses`."""

    city: Annotated[StrictStr, line(80)]
    street: Annotated[StrictStr, line(120)] | None = None
    phone: Annotated[StrictStr, line(32)] | None = None
    email: Annotated[StrictStr, line(254)] | None = None
    website: Annotated[StrictStr, line(300)] | None = None
    arrival_notes: Annotated[StrictStr, block(1000)] | None = None


class HoursData(_Model):
    """One day: a weekday (0 = Sunday) or a date, closed or open. A dated day replaces
    the weekly one. `is_closed` defaults to False, so a day with no times is refused
    (an open day needs its times); a day nobody described has no row at all and is not
    known, never "closed"."""

    weekday: Annotated[int, Field(strict=True, ge=0, le=6)] | None = None
    on_date: Annotated[datetime.date, Field(ge=FIRST_DATE, le=LAST_DATE)] | None = None
    is_closed: bool = False
    opens_at: Clock | None = None
    closes_at: Clock | None = None
    break_starts_at: Clock | None = None
    break_ends_at: Clock | None = None
    note: Annotated[StrictStr, line(200)] | None = None

    @model_validator(mode="after")
    def _day_is_one_thing(self) -> Self:
        if (self.weekday is None) == (self.on_date is None):
            raise ValueError("exactly one of weekday and on_date is required")
        times = (
            self.opens_at,
            self.closes_at,
            self.break_starts_at,
            self.break_ends_at,
        )
        if self.is_closed:
            if any(t is not None for t in times):
                raise ValueError("a closed day has no times")
            return self
        opens, closes, starts, ends = times
        if opens is None or closes is None or not opens < closes:
            raise ValueError("an open day needs opens_at before closes_at")
        if (starts is None) != (ends is None):
            raise ValueError("a break needs both its start and its end")
        # "HH:MM" text compares like the times it stands for.
        if (
            starts is not None
            and ends is not None
            and not opens < starts < ends < closes
        ):
            raise ValueError("the break must lie strictly inside the opening hours")
        return self


def _two_decimals(value: Decimal) -> Decimal:
    """The form the column holds. The field's limits are already checked, so this never
    rounds; it turns a zero like `0e-999999999`, which Postgres refuses, into `0.00`."""
    return value.quantize(Decimal("0.01"))


class ServiceData(_Model):
    """A service. `price_amount` is in shekels; with `price_kind` null or
    `on_consultation` there is no amount. A null duration is not known."""

    name: Annotated[StrictStr, line(120)]
    description: Annotated[StrictStr, block(1000)] | None = None
    price_kind: PriceKind | None = None
    price_amount: (
        Annotated[
            Decimal,
            Field(ge=0, le=100000, max_digits=9, decimal_places=2, allow_inf_nan=False),
            AfterValidator(_two_decimals),
        ]
        | None
    ) = None
    duration_minutes: Annotated[int, Field(strict=True, ge=1, le=1440)] | None = None

    @model_validator(mode="after")
    def _price_agrees(self) -> Self:
        has_amount = self.price_kind in (PriceKind.FIXED, PriceKind.FROM)
        if has_amount != (self.price_amount is not None):
            raise ValueError(
                "an amount is given exactly when the kind is fixed or from"
            )
        return self


class EmployeeData(_Model):
    """Staff the receptionist may mention. Nothing private."""

    name: Annotated[StrictStr, line(120)]
    role: Annotated[StrictStr, line(80)] | None = None
    specialties: Annotated[StrictStr, line(300)] | None = None
    notes: Annotated[StrictStr, block(500)] | None = None


class PolicyData(_Model):
    """One statement per topic."""

    topic: PolicyTopic
    statement: Annotated[StrictStr, block(1000)]


class FaqData(_Model):
    question: Annotated[StrictStr, line(300)]
    answer: Annotated[StrictStr, block(2000)]


Language = Annotated[StrictStr, StringConstraints(pattern=r"^[a-z]{2}$")]


class PreferencesData(_Model):
    """How the receptionist speaks and when it hands over. Nothing about a channel."""

    tone: Annotated[StrictStr, line(300)] | None = None
    reply_length: ReplyLength | None = None
    greeting: Annotated[StrictStr, line(300)] | None = None
    languages: Annotated[list[Language], Field(min_length=1, max_length=8)] = Field(
        default_factory=lambda: ["he"]
    )
    topics_to_avoid: Annotated[StrictStr, block(1000)] | None = None
    handoff_rules: Annotated[StrictStr, block(1000)] | None = None

    @model_validator(mode="after")
    def _hebrew_first(self) -> Self:
        if self.languages[0] != "he":
            raise ValueError("Hebrew (he) comes first")
        if len(set(self.languages)) != len(self.languages):
            raise ValueError("a language is listed once")
        return self


def _one_row_each[T: BaseModel](key: str) -> Callable[[list[T]], list[T]]:
    """Every item has `key`, and each value once. The error names the item and the
    field (`days`, 3, `weekday`), so a caller can show it in the right place."""

    def check(items: list[T]) -> list[T]:
        errors: list[InitErrorDetails] = []
        seen: set[Any] = set()
        for index, item in enumerate(items):
            value = getattr(item, key)
            if value is None:
                error = PydanticCustomError("missing", "Field required")
            elif value in seen:
                error = PydanticCustomError("duplicate_entry", "Listed more than once")
            else:
                seen.add(value)
                continue
            errors.append(InitErrorDetails(type=error, loc=(index, key), input=None))
        if errors:
            raise ValidationError.from_exception_data("items", errors)
        return items

    return check


class WeeklyHoursData(_Model):
    """The whole week: a weekday that is not listed is not known. No dated days."""

    days: Annotated[
        list[HoursData], Field(max_length=7), AfterValidator(_one_row_each("weekday"))
    ]


class PoliciesData(_Model):
    """All the policies: a topic that is not listed is not known."""

    policies: Annotated[
        list[PolicyData],
        Field(max_length=len(PolicyTopic)),
        AfterValidator(_one_row_each("topic")),
    ]


class HandoffRule(_Model):
    condition: HandoffCondition
    action: RuleAction


# Before the owner chooses (also for versions published before this existed): a person
# who is asked for, and a complaint, are handed over (today's behaviour, Q4).
DEFAULT_HANDOFF_RULES = (
    HandoffRule(condition=HandoffCondition.ASKS_FOR_PERSON, action=RuleAction.HAND_OFF),
    HandoffRule(condition=HandoffCondition.COMPLAINT, action=RuleAction.HAND_OFF),
)
MAX_HANDOFF_RULES = 10


class ConfigurationData(_Model):
    """What the receptionist may do and when she hands over (T301). One row per
    business. Every field has the default of "the owner has not chosen" (Q4): taking a
    message and handing off on, booking, leads and upselling off, outside hours as
    usual. `take_message` can only be true: it is the fallback of every refusal and
    failure and cannot be switched off (`Literal[True]`, and a check in the database).
    Handoff rules: one per condition, at most 10."""

    take_message: Literal[True] = True
    handoff: StrictBool = True
    capture_lead: StrictBool = False
    book: StrictBool = False
    upselling: StrictBool = False
    outside_hours: OutsideHours = OutsideHours.AS_USUAL
    handoff_rules: Annotated[
        list[HandoffRule],
        Field(max_length=MAX_HANDOFF_RULES),
        AfterValidator(_one_row_each("condition")),
    ] = Field(default_factory=lambda: list(DEFAULT_HANDOFF_RULES))


EntryData = (
    LocationData
    | HoursData
    | ServiceData
    | EmployeeData
    | PolicyData
    | FaqData
    | PreferencesData
    | ConfigurationData
)


# What is read -----------------------------------------------------------------------


class _Keyed(_Model):
    """The columns every row has, for the five tables keyed `(business_id, id)`."""

    id: uuid.UUID
    source: Source
    updated_at: datetime.datetime


class _Single(_Model):
    """The columns of the two one-row tables: the business is their key."""

    source: Source
    updated_at: datetime.datetime


class LocationEntry(LocationData, _Single):
    pass


class HoursEntry(HoursData, _Keyed):
    pass


class ServiceEntry(ServiceData, _Keyed):
    pass


class EmployeeEntry(EmployeeData, _Keyed):
    pass


class PolicyEntry(PolicyData, _Keyed):
    pass


class FaqEntry(FaqData, _Keyed):
    pass


class PreferencesEntry(PreferencesData, _Single):
    pass


class ConfigurationEntry(ConfigurationData, _Single):
    pass


Entry = (
    LocationEntry
    | HoursEntry
    | ServiceEntry
    | EmployeeEntry
    | PolicyEntry
    | FaqEntry
    | PreferencesEntry
    | ConfigurationEntry
)


class WeeklyHours(_Model):
    """The weekly days as they are stored, Sunday to Saturday."""

    days: list[HoursEntry]


class Policies(_Model):
    """The policies as they are stored, by topic."""

    policies: list[PolicyEntry]


class Brain(_Model):
    """The whole Brain of one business. `None` is "not set", never an empty entry.

    The order is by content and never by insertion or time, so the same Brain reads the
    same way twice: hours weekly first (Sunday to Saturday) then dated, by date;
    services, employees and FAQs by name or question in byte order, then id; policies
    by topic. A snapshot compiles from this."""

    business_id: uuid.UUID
    location: LocationEntry | None = None
    hours: list[HoursEntry] = Field(default_factory=list)
    services: list[ServiceEntry] = Field(default_factory=list)
    employees: list[EmployeeEntry] = Field(default_factory=list)
    policies: list[PolicyEntry] = Field(default_factory=list)
    faqs: list[FaqEntry] = Field(default_factory=list)
    preferences: PreferencesEntry | None = None
    configuration: ConfigurationEntry | None = None


class BrainView(Brain):
    """What `GET /brain` answers: the Brain, and what is behind booking (T301). The
    calendar is not part of the Brain and is never stored or published: it names the
    calendar the business has: its Google Calendar connection (`"google"`, or
    `"needs_reconnect"` when Google refused its token: she takes messages until the
    owner reconnects; T303), else the local demo calendar (`"demo"`), else `"none"`, so
    the settings screen can say whether the receptionist can book. `"diary"` is our own
    diary, for a business that books in it (T352). A snapshot compiles from `Brain`,
    never from this."""

    calendar: Literal["google", "needs_reconnect", "demo", "diary", "none"] = "none"
