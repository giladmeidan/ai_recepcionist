"""What code writes into a reply on our own diary (T352): the booking summary under the
model's words, a move's or a cancellation's (T353), and a question of the salon's that
the reply left out.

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
    Change,
    accepts_change,
    change_text,
    is_asked,
    offers_a_time,
    summary_text,
)

# A sentence's end with the space behind it, or a line's.
_SENTENCES = re.compile(r"(?<=[.!?\u061f])\s+|\n+")
# Something done, or a booking that stands, right above "shall I book it?". Wider than
# `unbacked_claim` and `says_saved`: a sentence dropped here costs nothing.
_DONE = re.compile(
    r"(?<![א-ת])[וש]?(?:שיניתי|שינינו|עדכנתי|עדכנו|העברתי|העברנו|החלפתי|החלפנו|קבעתי|קבענו"
    r"|סידרתי|סידרנו|ביטלתי|ביטלנו|שריינתי|שריינו|ה?מאושרת?|אושרה?|שמורה?|ה?מוכ(?:ן|נה))(?![א-ת])"
    r"|\b(?:all set|confirmed|done|(?:I|we)(?:[’']ve|\s+have)?\s+"
    r"(?:changed|updated|moved|switched|booked|reserved|passed))\b",
    re.IGNORECASE,
)


# Hers, of something written down: "רשמתי", "רשמנו את הרגישות ביומן", "I've noted". Not
# a denial, and not what she offers to do ("לרשום?").
_SAVED = re.compile(
    r"(?<![א-ת])(?<!לא )(?<!טרם )(?<!כמו )(?<!כפי )[וש]?"
    r"(?:רשמתי|רשמנו|שמרתי|שמרנו|ציינתי|ציינו|תיעדתי|תיעדנו|נרשמה?|נשמרה?|הוספתי|הוספנו)"
    r"(?![א-ת])"
    r"|\b(?:I|we)(?:'ve|\s+have)?\s+(?:noted|recorded|saved|written|added)\b",
    re.IGNORECASE,
)


def says_saved(text: str) -> bool:
    """Does a reply say that something was noted or saved?"""
    return _SAVED.search(text) is not None


def plain_sentences(
    said: TurnOutput | None, *, claims: Callable[[str], bool]
) -> list[str]:
    """Her sentences that leave a summary's one question alone."""
    return [
        sentence.strip()
        for sentence in _SENTENCES.split(shown_text(said.text) if said else "")
        if sentence.strip()
        and not has_question(sentence)
        and not claims(sentence)
        and not _DONE.search(sentence)
        and not offers_a_time(sentence)
    ]


def summary_reply(
    said: TurnOutput | None,
    summary: BookingSummary,
    language: str,
    *,
    claims: Callable[[str], bool],
    first: str = "",
) -> TurnOutput:
    """The reply that ends with the summary. `said` is the model's (None: it gave
    none), `claims` whether a sentence says something was done that was not. `first`:
    code's own news of what the turn did, above them (T386)."""
    asks = summary_text(summary, language)
    kept: list[str] = []
    for sentence in [*filter(None, [first]), *plain_sentences(said, claims=claims)]:
        longer = "\n\n".join([" ".join([*kept, sentence]), asks])
        if len(longer) <= MAX_REPLY_CHARS and summary.accepts(longer):
            kept.append(sentence)
    return TurnOutput(
        outcome="clarify",
        text="\n\n".join([*([" ".join(kept)] if kept else []), asks]),
        choices=list(CARD_ANSWERS[language]),
        facts=said.facts if said and kept else [],
    )


def change_reply(
    said: TurnOutput | None,
    change: Change,
    language: str,
    *,
    claims: Callable[[str], bool],
    booked: bool = False,
) -> TurnOutput:
    """The reply that ends with a change's summary (T353). Of the model's words only
    sentences that leave the one question alone are kept: none that asks, none `claims`
    finds, and none that says it is done or offers a time. After a booking made in this
    turn (`booked`) its confirmation is one of them, so the last two are not asked."""
    asks = change_text(change, language)
    kept: list[str] = []
    for sentence in _SENTENCES.split(shown_text(said.text) if said else ""):
        if (
            not sentence.strip()
            or has_question(sentence)
            or "?" in sentence
            or claims(sentence)
            or (not booked and (_DONE.search(sentence) or offers_a_time(sentence)))
        ):
            continue
        longer = "\n\n".join([" ".join([*kept, sentence.strip()]), asks])
        if len(longer) <= MAX_REPLY_CHARS and accepts_change(change, longer):
            kept.append(sentence.strip())
    return TurnOutput(
        outcome="booked" if booked else "clarify",
        text="\n\n".join([*([" ".join(kept)] if kept else []), asks]),
        choices=list(CARD_ANSWERS[language]),
        facts=said.facts if said and kept else [],
    )


# A change that was refused again and again until no step was left: code answers, so
# the customer does not get the apology of a failed turn. THE HEBREW IS A DRAFT.
NO_CHANGE = {
    "he": (
        "לא הצלחתי להכין את השינוי, ולא בוצע שינוי. אפשר לכתוב שוב את היום והשעה "
        "הרצויים, או לבקש להשאיר הודעה לצוות."
    ),
    "en": (
        "I could not prepare that change, and nothing was changed. You can write the "
        "day and time you want again, or ask to leave a message for the team."
    ),
}


def no_change_reply(language: str) -> TurnOutput:
    return TurnOutput(outcome="clarify", text=NO_CHANGE[language], choices=[], facts=[])


def _hebrew(text: str) -> bool:
    return re.search("[א-ת]", text) is not None


def with_questions(said: TurnOutput, questions: Sequence[str]) -> TurnOutput:
    """The reply with each of the salon's questions it left out added at its end. One in
    another language than the question cannot be compared: there the salon's words are
    added only where she asked nothing at all."""
    text = shown_text(said.text)
    asks = has_question(text)
    left = [
        q
        for q in questions
        if not is_asked(q, [text], others=questions)
        and not (asks and _hebrew(q) and not _hebrew(text))
    ]
    if not left:
        return said
    added = "\n".join(q if has_question(q) else f"{q.rstrip(' .:')}?" for q in left)
    room = MAX_REPLY_CHARS - len(added) - 1
    return said.model_copy(
        update={"text": f"{text[:room].rstrip()}\n{added}", "choices": []}
    )
