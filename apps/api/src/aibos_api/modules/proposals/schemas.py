"""What the review routes answer. One class per kind, told apart by `kind`, so that a
screen's types follow from it. Texts from a page or a file are plain text: nothing here
is a link or markup."""

import datetime
import uuid
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aibos_api.modules.brain.models import (
    EmployeeData,
    EmployeeEntry,
    EntryKind,
    FaqData,
    FaqEntry,
    HoursData,
    HoursEntry,
    LocationData,
    LocationEntry,
    PolicyData,
    PolicyEntry,
    PreferencesData,
    PreferencesEntry,
    ReviewKind,
    ServiceData,
    ServiceEntry,
    Source,
)
from aibos_api.modules.proposals.rules import BulkBlock
from aibos_api.modules.proposals.suggest import Confidence, DateKind

BULK_MAX = 100


class _View(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Found(_View):
    """A suggestion and where it was found."""

    source: Literal[Source.WEBSITE, Source.FILE, Source.INTERVIEW]
    source_name: str | None
    source_place: str | None
    quote: str | None
    source_date: datetime.date | None
    source_date_kind: DateKind | None
    confidence: Confidence | None
    # Only the fields it states, and what names the entry.
    suggested: dict[str, Any]


class Similar(_View):
    """What a suggestion's name is near (T209): an entry of the Brain or another waiting
    suggestion, by its id and its name. Only a service or an employee has any."""

    type: Literal["entry", "suggestion"]
    id: uuid.UUID
    name: str


class PriceWarning(_View):
    """The description says an amount that is not the price (retro P2). A warning on the
    review screen, never a block."""

    described: Decimal
    price: Decimal


class _Waiting(_Found):
    """`entry_id` is the entry it is about now: null for a new one, and for the contact
    and the preferences, which have no id. `before` is that entry as it is (null: there
    is none) and `after` what it would be (null: not a whole entry yet). With no
    `blocks` it may be approved with others."""

    id: uuid.UUID
    entry_id: uuid.UUID | None
    # A file's rule that fits none of the twelve policy topics is kept as a question
    # (T206, D8); this says so, so the screen can tell the owner.
    note: Literal["policy_without_topic"] | None
    blocks: list[BulkBlock]
    disagrees_with: list[uuid.UUID]
    # The other waiting suggestions that state the same fields about the same entry
    # (T209): one line to a person, decided together.
    same_as: list[uuid.UUID]
    # The entries and suggestions with a near name: asked about, never assumed.
    similar: list[Similar]
    created_at: datetime.datetime


# What an entry would be. Classes of their own, so that the contract keeps one schema
# for each `*Data` body.
class LocationAfter(LocationData):
    pass


class HoursAfter(HoursData):
    pass


class ServiceAfter(ServiceData):
    pass


class EmployeeAfter(EmployeeData):
    pass


class PolicyAfter(PolicyData):
    pass


class FaqAfter(FaqData):
    pass


class PreferencesAfter(PreferencesData):
    pass


class WaitingLocation(_Waiting):
    kind: Literal[EntryKind.LOCATION]
    before: LocationEntry | None
    after: LocationAfter | None


class WaitingHours(_Waiting):
    kind: Literal[EntryKind.HOURS]
    before: HoursEntry | None
    after: HoursAfter | None


class WaitingService(_Waiting):
    kind: Literal[EntryKind.SERVICE]
    before: ServiceEntry | None
    after: ServiceAfter | None
    price_warning: PriceWarning | None


class WaitingEmployee(_Waiting):
    kind: Literal[EntryKind.EMPLOYEE]
    before: EmployeeEntry | None
    after: EmployeeAfter | None


class WaitingPolicy(_Waiting):
    kind: Literal[EntryKind.POLICY]
    before: PolicyEntry | None
    after: PolicyAfter | None


class WaitingFaq(_Waiting):
    kind: Literal[EntryKind.FAQ]
    before: FaqEntry | None
    after: FaqAfter | None


class WaitingPreferences(_Waiting):
    kind: Literal[EntryKind.PREFERENCES]
    before: PreferencesEntry | None
    after: PreferencesAfter | None


Waiting = Annotated[
    WaitingLocation
    | WaitingHours
    | WaitingService
    | WaitingEmployee
    | WaitingPolicy
    | WaitingFaq
    | WaitingPreferences,
    Field(discriminator="kind"),
]


class Origin(_Found):
    """The approved suggestion behind an entry that is in the Brain now: the last one
    that changed it. `edited`: a person changed the entry while approving it or since,
    so its present values are theirs."""

    kind: ReviewKind
    entry_id: uuid.UUID | None
    proposal_id: uuid.UUID
    edited: bool
    approved_at: datetime.datetime


class EntryChange(StrEnum):
    ADDED = "added"
    CHANGED = "changed"
    DELETED = "deleted"


class ChangedEntry(_View):
    """One entry a save changed, and what names it: the field its kind is named by, and
    none for the contact and the preferences."""

    entry_id: uuid.UUID | None
    what: EntryChange
    name: str | None = None
    question: str | None = None
    topic: str | None = None
    weekday: int | None = None
    on_date: datetime.date | None = None


class OwnerChangeView(_View):
    """One save by the owner or an administrator that was not undone. `undoable`: every
    entry still is what it left. (The undo can still be refused, when the old name or
    the place in the list was taken.)"""

    change_id: uuid.UUID
    kind: EntryKind
    entries: list[ChangedEntry]
    changed_by: uuid.UUID | None
    changed_at: datetime.datetime
    undoable: bool


class ProposalsView(_View):
    """`more`: there are more waiting than are listed."""

    waiting: list[Waiting]
    more: bool
    origins: list[Origin]
    changes: list[OwnerChangeView]


class WaitingCount(_View):
    waiting: int


class BulkApproval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    proposal_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=BULK_MAX)]


class NotApprovedReason(StrEnum):
    """Why a suggestion was not approved with the others: it is already decided, one of
    its `BulkBlock`s, or the Brain's own refusal."""

    DECIDED = "decided"
    INCOMPLETE = BulkBlock.INCOMPLETE.value
    ENTRY_DELETED = BulkBlock.ENTRY_DELETED.value
    SEVERAL_ENTRIES = BulkBlock.SEVERAL_ENTRIES.value
    SIMILAR_NAME = BulkBlock.SIMILAR_NAME.value
    SUGGESTIONS_DIFFER = BulkBlock.SUGGESTIONS_DIFFER.value
    REPLACES_VALUE = BulkBlock.REPLACES_VALUE.value
    DUPLICATE_ENTRY = "duplicate_entry"
    ENTRY_LIMIT_REACHED = "entry_limit_reached"


class NotApproved(_View):
    id: uuid.UUID
    reason: NotApprovedReason


class BulkAnswer(_View):
    """Every id that was sent, once: approved, or left as it was, with
    the reason."""

    approved: list[uuid.UUID]
    not_approved: list[NotApproved]


class LinkTo(BaseModel):
    """What a suggestion is said to be the same as: an entry of the Brain, or another
    suggestion of the same kind. Exactly one."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entry_id: uuid.UUID | None = None
    proposal_id: uuid.UUID | None = None
    also_link: list[uuid.UUID] = Field(
        default_factory=list,
        max_length=50,
        description=(
            "The rest of the line the person answered for: the other suggestions that "
            "say the same thing. They are linked in the same transaction."
        ),
    )

    @model_validator(mode="after")
    def _exactly_one(self) -> "LinkTo":
        if (self.entry_id is None) == (self.proposal_id is None):
            raise ValueError("give an entry_id or a proposal_id, not both and not none")
        return self
