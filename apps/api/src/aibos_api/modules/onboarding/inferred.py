"""The way in for a fact the interview inferred rather than heard (T203 decision 1): it
becomes an `interview` suggestion that waits in "מוח עסקי", never an owner's change.

THIS FILE CANNOT REACH THE OWNER'S PATH: it may not import `proposals.owner`,
`proposals.review` or the Brain's write file, directly or through another file (the
contract `owner-path` in the root `pyproject.toml`). It uses `proposals.suggest` only.

What reaches it (`said.plan`): a fact the model gave without the owner's words, with
words the message does not hold, or with a price the words do not show; and a fact the
owner said that is not a whole entry yet (`owner.say_facts`'s `incomplete`, a phone
before the city). Its quote is the owner's whole message, which is what was said; the
model's words are never kept. A fact that is not valid field by field is refused and
counted, never suggested.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.brain.models import Source
from aibos_api.modules.onboarding.said import InferredFact
from aibos_api.modules.proposals.suggest import Suggestion, suggest


@dataclass(frozen=True)
class Suggested:
    """The suggestions added (their ids), and how many facts were refused."""

    added: list[uuid.UUID]
    refused: int


async def suggest_inferred(
    session: AsyncSession,
    business_id: uuid.UUID,
    facts: Sequence[InferredFact],
    owner_text: str | None,
    source_name: str | None = None,
    source_place: str | None = None,
) -> Suggested:
    """Suggest each fact, as `interview`, with `owner_text` as its quote: the owner's
    message (a turn), or the owner's verified words, or none (T211: a default text,
    which no one said). `source_name` is a fixed code the screen words (T227: the
    owner's description); `source_place` is a fixed code too (T227: the fields
    the agent inferred). In
    the caller's transaction; `suggest` takes the Brain's write lock and checks the
    role (owner and administrator)."""
    made: list[Suggestion] = []
    refused = 0
    for fact in facts:
        try:
            made.append(
                Suggestion(
                    kind=fact.kind,
                    fields=fact.fields,
                    source=Source.INTERVIEW,
                    quote=owner_text,
                    source_name=source_name,
                    source_place=source_place,
                )
            )
        except ValidationError:
            refused += 1
    if not made:
        return Suggested([], refused)
    result = await suggest(session, business_id, made)
    return Suggested(result.added, refused)
