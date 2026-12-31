"""What code writes into a reply on our own diary (T352): the booking summary under the
model's words, and a question of the salon's that the reply left out.

Of the model's own words beside a summary only sentences that leave its one question
alone are kept: none that asks, that says something was booked or saved, or that offers
a time; and none with which the booking guard would refuse the customer's yes
(`BookingSummary.accepts`). What is dropped is never asked for again: the summary holds
all that the customer has to agree to."""

import re
from collections.abc import Callable, Sequence

from aibos_api.modules.receptionist.models import MAX_REPLY_CHARS, TurnOutput
from aibos_api.modules.receptionist.replies import shown_text
from aibos_api.modules.receptionist.simple_texts import has_question
from aibos_api.modules.tools import (
    CARD_ANSWERS,
    BookingSummary,
    is_asked,
    summary_text,
    times_named,
)

# A sentence's end with the space behind it, or a line's.
_SENTENCES = re.compile(r"(?<=[.!?\u061f])\s+|\n+")
_DENIES = re.compile(
    r"(?<![א-ת])ו?(?:לא|אין|אינו|אינה|ה?תפוס(?:ה|ים|ות)?|נתפסה?)(?![א-ת])"
    r"|\b(?:no|not|taken|unavailable)\b|n[’']t\b",
    re.IGNORECASE,
)


def summary_reply(
    said: TurnOutput | None,
    summary: BookingSummary,
    language: str,
    *,
    claims: Callable[[str], bool],
) -> TurnOutput:
    """The reply that ends with the summary. `said` is the model's (None: it gave
    none), `claims` whether a sentence says something was done that was not."""
    asks = summary_text(summary, language)
    kept: list[str] = []
    for sentence in _SENTENCES.split(shown_text(said.text) if said else ""):
        if (
            not sentence.strip()
            or has_question(sentence)
            or claims(sentence)
            or (times_named(sentence) and not _DENIES.search(sentence))
        ):
            continue
        longer = "\n\n".join([" ".join([*kept, sentence.strip()]), asks])
        if len(longer) <= MAX_REPLY_CHARS and summary.accepts(longer):
            kept.append(sentence.strip())
    return TurnOutput(
        outcome="clarify",
        text="\n\n".join([*([" ".join(kept)] if kept else []), asks]),
        choices=list(CARD_ANSWERS[language]),
        facts=said.facts if said and kept else [],
    )


def with_questions(said: TurnOutput, questions: Sequence[str]) -> TurnOutput:
    """The reply with each of the salon's questions it left out added at its end. One in
    another language than the question cannot be compared: there the salon's words are
    added only where she asked nothing at all."""
    text = shown_text(said.text)
    if not re.search("[א-ת]", text) and has_question(text):
        return said
    left = [q for q in questions if not is_asked(q, [text])]
    if not left:
        return said
    added = "\n".join(q if has_question(q) else f"{q.rstrip(' .:')}?" for q in left)
    room = MAX_REPLY_CHARS - len(added) - 1
    return said.model_copy(
        update={"text": f"{text[:room].rstrip()}\n{added}", "choices": []}
    )
