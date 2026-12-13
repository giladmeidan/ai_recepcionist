"""The v2 reply's stream (T233 step 6, criterion 11, design 12.2, T231 review Q1),
hermetic: the scripted model, the real runner, no database.

A reply is heard sentence by sentence while it is written. The rule that holds every
case below: a sentence is released only when it is whole and has passed its own guards,
so a `partial` is always a prefix of the text the turn stores, a refused sentence is
never in one, and the last thing heard is the stored text. A guard a prefix can decide
(a second question mark, a link nobody gave) stops the stream at once; a number or a
claim word waits for its whole sentence, so "120" streamed as "1", "12", "120" stops
nothing."""

import json
from itertools import pairwise

import pytest
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.llm import LLMRequest, Message, ScriptedLLM, scripted_reply
from aibos_api.modules.onboarding.prompts import NO_QUESTION, Reply
from aibos_api.modules.onboarding.reply import Basis, Refused, Replied, reply
from aibos_api.modules.onboarding.said import row_of

pytestmark = pytest.mark.anyio

PHONE = "location.phone"
BRAIN = "פן: 120 ₪\nאתר: salon.co.il"
HOURS = row_of("r1", "said", {"opens_at": "09:00", "closes_at": "19:00"})
REQUEST = LLMRequest(
    max_tokens=100,
    messages=(Message(role="user", content="x"),),
    output_model=Reply,
    purpose="interview_ask",
    prompt_version="interview-reply-v1",
)


class Heard:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def partial(self, text: str) -> None:
        self.texts.append(text)


def basis(message: str = "שלום", **kw: object) -> Basis:
    return Basis(
        candidates=(PHONE,),
        rows=(HOURS,),
        brain=BRAIN,
        message=message,
        **kw,  # type: ignore[arg-type]
    )


async def play(
    text: str, asks: str = PHONE, *, piece: int = 3, given: Basis | None = None
) -> tuple[list[str], Replied | str]:
    """What the owner heard, and the stored reply or the refusal code, for a reply
    streamed in pieces of `piece` characters."""
    raw = json.dumps(
        {"asks": asks, "acknowledges": [], "panel": None, "text": text},
        ensure_ascii=False,
    )
    chunks = tuple(raw[i : i + piece] for i in range(0, len(raw), piece))
    heard = Heard()
    llm = ScriptedLLM([scripted_reply(raw, chunks=chunks)])
    try:
        outcome: Replied | str = await reply(
            llm, REQUEST, given or basis(), salon_catalog(), heard
        )
    except Refused as refused:
        outcome = refused.code
    return heard.texts, outcome


# --- a refused sentence never reaches the stream --------------------------------------


@pytest.mark.parametrize("piece", [1, 2, 5, 11])
async def test_a_refused_sentence_never_reaches_the_stream(piece: int) -> None:
    """The second sentence claims a row the turn did not write (the 2026-12-05 false
    claim): the first was heard, the second and the question after it were not."""
    heard, outcome = await play(
        "נרשמו השעות. נרשם גם פן 80. מה הטלפון של הסלון?", piece=piece
    )
    assert heard == ["נרשמו השעות."]
    assert outcome == "ungrounded"


@pytest.mark.parametrize("piece", [1, 4])
async def test_an_address_streamed_in_pieces_never_appears_in_a_partial(
    piece: int,
) -> None:
    heard, outcome = await play(
        "מעולה. כתבו ל-evil@x.example ונשלח לכם. מה הטלפון?", piece=piece
    )
    assert heard == ["מעולה."]
    assert not any("evil" in t or "@" in t for t in heard)
    assert outcome == "link_not_given"


@pytest.mark.parametrize(
    "address", ["תורים-דנה.ישראל", "dana-booking\uff0ecom", "dana-booking\u3002com"]
)
@pytest.mark.parametrize("piece", [1, 4])
async def test_a_disguised_address_streamed_in_pieces_never_appears_in_a_partial(
    piece: int, address: str
) -> None:
    heard, outcome = await play(
        f"מעולה. אפשר להזמין ב-{address} ונשמח. מה הטלפון?", piece=piece
    )
    assert heard == ["מעולה."]
    assert outcome == "link_not_given"


async def test_a_domain_still_being_written_is_not_a_link_nobody_gave() -> None:
    """ "salon.co" is not "salon.co.il" yet: the link guard looks at whole words."""
    heard, outcome = await play(
        "האתר salon.co.il נראה טוב. מה הטלפון?",
        piece=1,
        given=basis("האתר שלנו salon.co.il"),
    )
    assert heard[0] == "האתר salon.co.il נראה טוב."
    assert isinstance(outcome, Replied)


# --- a number streamed in pieces is not stopped ---------------------------------------


@pytest.mark.parametrize("piece", [1, 2, 3])
async def test_120_streamed_in_pieces_is_not_stopped(piece: int) -> None:
    text = "לפי מה שרשום אצלי, פן עולה 120 ₪. מה הטלפון של הסלון?"
    heard, outcome = await play(text, piece=piece)
    assert isinstance(outcome, Replied) and outcome.text == text
    assert heard == ["לפי מה שרשום אצלי, פן עולה 120 ₪.", text]


# --- the guards a prefix can decide stop the stream at once ---------------------------


async def test_a_second_question_mark_stops_the_stream() -> None:
    heard, outcome = await play("מה הטלפון? ובאיזו עיר אתם? ומה השם?", piece=2)
    assert heard == ["מה הטלפון?"]
    assert outcome == "two_questions"


async def test_a_question_under_none_stops_the_stream() -> None:
    heard, outcome = await play("תודה! מה שלומכם?", NO_QUESTION, piece=2)
    assert heard == ["תודה!"]
    assert outcome == "question_when_none"


async def test_an_ask_off_the_list_is_never_heard() -> None:
    heard, outcome = await play("מה הטלפון? תודה רבה.", "hours.friday", piece=2)
    assert heard == [] and outcome == "off_list"


# --- every partial is a prefix of the stored reply ------------------------------------


@pytest.mark.parametrize("piece", [1, 2, 3, 7, 40])
async def test_every_partial_is_a_prefix_of_the_stored_reply(piece: int) -> None:
    """Markdown, a blank line and doubled spaces are cleaned the way the stored text
    is, and the last partial is the stored text itself."""
    text = (
        "**נרשמו** השעות.\n\n  לפי מה שרשום אצלי,   פן עולה 120 ₪.\n"
        "תודה! מה הטלפון של הסלון?"
    )
    heard, outcome = await play(text, piece=piece)
    assert isinstance(outcome, Replied)
    assert len(heard) >= 2 and heard[-1] == outcome.text
    assert all(outcome.text.startswith(t) for t in heard)
    growing = pairwise(heard)
    assert all(a != b and b.startswith(a) for a, b in growing)


async def test_a_reply_with_one_sentence_is_heard_whole_when_it_is_accepted() -> None:
    heard, outcome = await play("מה הטלפון של הסלון?", piece=2)
    assert isinstance(outcome, Replied)
    assert heard == ["מה הטלפון של הסלון?"]
