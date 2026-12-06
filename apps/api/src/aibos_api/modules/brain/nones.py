"""What the owner said there is none of (T203, retro P1 option C): the rows of
`brain_nones`, as the owner's path writes them and as coverage reads them.

A none is outside the Brain's typed tables and outside the snapshot: the receptionist
does not see it (snapshot v1 is unchanged). It tells "not asked yet" from "asked, there
is none", so the interview never asks it again and readiness counts it. A value in the
Brain always wins over a none (`coverage`).

WHAT A NONE CAN NAME (`NoneTarget`), the same shapes coverage reads:

- a field of a one-row entry (`location.website`): `kind` and `field`, never an entry;
- a whole section of a list ("no employees"): `kind` of a list, no field, no entry;
- a field of every entry of a list ("no durations"), or of one entry: `kind`, `field`,
  and the entry's id or none.

The field must be an optional field of the kind (one that can be "not known"). A weekday
is open or closed and a policy is a statement ("אין מקדמה"), so `hours` and `policy`
have no none; a price is an amount or "on consultation", so a service's price has none
either (`NO_NONE`, also refused by the table).

THE QUOTE is the owner's words, required on the owner's path (`NoneQuote`: NFC, cleaned
and at most 2,000 characters, as a suggestion's quote). Every member of the business can
read it (no route returns it yet); it never reaches a snapshot, a log or an audit
payload.

THIS FILE ONLY READS. Writing and undoing are in `brain.writes`, reached only through
`proposals.owner` (the contracts `brain-writes` and `owner-path`).
"""

import datetime
import unicodedata
import uuid
from typing import Annotated, Any, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictStr,
    model_validator,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.brain.coverage import OwnerSaidNone
from aibos_api.modules.brain.models import (
    EmployeeData,
    EntryKind,
    FaqData,
    LocationData,
    PreferencesData,
    ServiceData,
    block,
)
from aibos_api.modules.brain.service import READERS
from aibos_api.modules.identity.businesses import require_role

ONE_ROW = frozenset({EntryKind.LOCATION, EntryKind.PREFERENCES})
_MODELS: dict[EntryKind, type[BaseModel]] = {
    EntryKind.LOCATION: LocationData,
    EntryKind.SERVICE: ServiceData,
    EntryKind.EMPLOYEE: EmployeeData,
    EntryKind.FAQ: FaqData,
    EntryKind.PREFERENCES: PreferencesData,
}
# Optional fields that are never "none": a price is an amount or "on consultation".
NO_NONE: dict[EntryKind, frozenset[str]] = {
    EntryKind.SERVICE: frozenset({"price_kind", "price_amount"})
}
# The fields that can be "not known" (optional, None by default), per kind.
NONE_FIELDS: dict[EntryKind, frozenset[str]] = {
    kind: frozenset(
        name
        for name, info in model.model_fields.items()
        if not info.is_required() and info.default is None
    )
    - NO_NONE.get(kind, frozenset())
    for kind, model in _MODELS.items()
}
QUOTE_MAX = 2000


def _nfc(value: Any) -> Any:
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else value


# The owner's words: NFC, then the Brain's text cleaning (trimmed, not blank, no control
# characters, at most 2,000 characters), as `proposals.suggest`'s quote.
NoneQuote = Annotated[StrictStr, BeforeValidator(_nfc), block(QUOTE_MAX)]


class NoneTarget(BaseModel):
    """What a none is about. `field` None: the whole section; `entry_id` None: not one
    entry. Refused (ValueError) when it is not one of the shapes above."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: EntryKind
    field: str | None = None
    entry_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _a_shape_coverage_reads(self) -> Self:
        if self.kind not in NONE_FIELDS:
            raise ValueError("a weekday or a policy has no none: it is a value")
        if self.field is not None and self.field not in NONE_FIELDS[self.kind]:
            raise ValueError("field is not an optional field of this kind")
        if self.kind in ONE_ROW and (self.field is None or self.entry_id is not None):
            raise ValueError("a one-row kind names a field and never an entry")
        if self.field is None and self.entry_id is not None:
            raise ValueError("a whole section names no entry")
        return self


class SaidNone(NoneTarget):
    """One row of `brain_nones`. The quote is the owner's words: readable by every
    member of the business, never logged, never in an audit payload."""

    id: uuid.UUID
    quote: Annotated[str, Field(max_length=QUOTE_MAX)] | None = None
    created_by: uuid.UUID | None = None
    created_at: datetime.datetime

    def for_coverage(self) -> OwnerSaidNone:
        return OwnerSaidNone(self.kind, self.field, self.entry_id)


COLUMNS = "id, kind, field, entry_id, quote, created_by, created_at"


def none_of(row: Any) -> SaidNone:
    return SaidNone.model_validate(dict(row))


async def read_nones(session: AsyncSession, business_id: uuid.UUID) -> list[SaidNone]:
    """Every none of a business the caller belongs to, oldest first."""
    await require_role(session, business_id, READERS)
    result = await session.execute(
        text(
            f"select {COLUMNS} from public.brain_nones "
            "where business_id = :business_id order by created_at, id"
        ),
        {"business_id": business_id},
    )
    return [none_of(row) for row in result.mappings().all()]
