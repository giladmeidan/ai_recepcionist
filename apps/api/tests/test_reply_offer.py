"""The reply's offer of a waiting suggestion (T235 step 2, rule C), hermetic: the
scripted model, the real runner, no database.

What is pinned: when `confirms` is the one alias code listed, the stored reply is the
model's lead-in, a line break and the line CODE wrote (so the one question mark is
code's); an alias nobody listed is `confirm_unlisted`; an offer that is more than a
lead-in is `lead_in`; the stream sends only the lead-in while it is written and the
stored text, ending with the line, last; the model's own question never reaches the
owner. The line's own content is `test_confirm.py`'s."""

import json
from typing import Any

import pytest
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.llm import LLMRequest, Message, ScriptedLLM, scripted_reply
from aibos_api.modules.onboarding.prompts import NO_QUESTION, ReplyV4
from aibos_api.modules.onboarding.reply import Basis, Refused, Replied, judge, reply
from aibos_api.modules.onboarding.said import row_of

pytestmark = pytest.mark.anyio

CATALOG = salon_catalog()
LINE = "תספורת: מחיר 130 ₪ (מהאתר). לאשר?"
LEAD = "אם הבנתי נכון:"
REQUEST = LLMRequest(
    max_tokens=100,
    messages=(Message(role="user", content="x"),),
    output_model=ReplyV4,
    purpose="interview_ask",
    prompt_version="interview-reply-v5",
)


def basis(**kw: Any) -> Basis:
    args: dict[str, Any] = {
        "candidates": ("location.city",),
        "rows": (),
        "brain": "service: name תספורת, 120",
        "message": "שלום",
        "confirm_alias": "p1",
        "confirm_line": LINE,
    }
    return Basis(**{**args, **kw})


def out(
    text: str = LEAD, confirms: str | None = "p1", asks: str = NO_QUESTION
) -> ReplyV4:
    return ReplyV4(asks=asks, acknowledges=[], confirms=confirms, panel=None, text=text)


def refusal(reply_: ReplyV4, given: Basis | None = None) -> str:
    with pytest.raises(Refused) as why:
        judge(reply_, given or basis(), CATALOG)
    return why.value.code


# --- the stored reply ---------------------------------------------------------------


def test_an_offer_is_the_lead_in_a_line_break_and_codes_line() -> None:
    accepted = judge(out(), basis(), CATALOG)
    assert accepted.text == f"{LEAD}\n{LINE}"
    assert accepted.asked is None and accepted.offered
    assert accepted.checked.panel is None


def test_the_one_question_mark_of_an_offer_is_codes() -> None:
    accepted = judge(out(), basis(), CATALOG)
    assert accepted.text.count("?") == 1 and accepted.text.endswith("?")


def test_a_reply_that_offers_nothing_is_judged_as_before() -> None:
    plain = out("באיזו עיר נמצא הסלון?", None, "location.city")
    accepted = judge(plain, basis(), CATALOG)
    assert (accepted.text, accepted.asked, accepted.offered) == (
        "באיזו עיר נמצא הסלון?",
        "location.city",
        False,
    )


# --- what is refused ----------------------------------------------------------------


@pytest.mark.parametrize(
    "given",
    [
        basis(confirm_alias=None, confirm_line=None),  # nothing was listed
        basis(confirm_alias="p2"),  # the model named another one
    ],
)
def test_an_alias_code_did_not_list_is_refused(given: Basis) -> None:
    assert refusal(out(), given) == "confirm_unlisted"


@pytest.mark.parametrize(
    "reply_",
    [
        out(asks="location.city"),  # an offer asks nothing else
        out("אם הבנתי נכון, האם מחיר התספורת 130?"),  # the model's own question
        out("אם הבנתי נכון?"),
        out("אם הבנתי נכון:\nתספורת 130 ₪. לאשר?"),  # a line of its own
        out("אחד. שניים. שלושה."),  # three sentences
        out("תספורת עולה 130 ₪:"),  # a value the line says
        out("א" * 401),  # not short
    ],
)
def test_an_offer_that_is_more_than_a_lead_in_is_refused(reply_: ReplyV4) -> None:
    assert refusal(reply_) == "lead_in"


def test_a_lead_in_may_repeat_a_number_of_a_row_of_this_turn() -> None:
    rows = (row_of("r1", "said", {"price_amount": 130}),)
    said = out("רשמתי 130 ₪ לתספורת, ועוד פרט:")
    accepted = judge(said, basis(rows=rows), CATALOG)
    assert accepted.offered


def test_a_lead_in_that_claims_an_action_code_did_not_do_is_ungrounded() -> None:
    assert refusal(out("אישרתי את זה.")) == "ungrounded"
    assert refusal(out("נרשם גם פן 80.")) == "lead_in"  # a number no row has


# --- the stream ---------------------------------------------------------------------


class Heard:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def partial(self, text: str) -> None:
        self.texts.append(text)


async def play(
    text: str = LEAD,
    confirms: str | None = "p1",
    asks: str = NO_QUESTION,
    *,
    piece: int = 3,
    given: Basis | None = None,
) -> tuple[list[str], Replied | str]:
    raw = json.dumps(
        {
            "asks": asks,
            "acknowledges": [],
            "confirms": confirms,
            "panel": None,
            "text": text,
        },
        ensure_ascii=False,
    )
    chunks = tuple(raw[i : i + piece] for i in range(0, len(raw), piece))
    heard = Heard()
    llm = ScriptedLLM([scripted_reply(raw, chunks=chunks)])
    try:
        outcome: Replied | str = await reply(
            llm, REQUEST, given or basis(), CATALOG, heard
        )
    except Refused as refused:
        outcome = refused.code
    return heard.texts, outcome


@pytest.mark.parametrize("piece", [1, 4, 13])
async def test_the_stream_sends_the_lead_in_and_codes_line_last(piece: int) -> None:
    heard, outcome = await play("אחד. שניים.", piece=piece)
    assert isinstance(outcome, Replied)
    assert heard[-1] == f"אחד. שניים.\n{LINE}" == outcome.text
    # every earlier partial is a prefix of the lead-in: the line is never heard early
    assert all(h in ("אחד.", "אחד. שניים.") for h in heard[:-1])


@pytest.mark.parametrize("piece", [1, 4])
async def test_a_question_in_the_lead_in_never_reaches_the_owner(piece: int) -> None:
    heard, outcome = await play("יש משהו. האם לאשר?", piece=piece)
    assert outcome == "lead_in"
    assert not any("?" in h for h in heard)


async def test_an_alias_nobody_listed_streams_nothing() -> None:
    heard, outcome = await play(confirms="p9")
    assert (heard, outcome) == ([], "confirm_unlisted")


async def test_three_sentences_stop_the_stream_at_the_third() -> None:
    heard, outcome = await play("אחד. שניים. שלושה.", piece=2)
    assert outcome == "lead_in"
    assert all("שלושה" not in h for h in heard)


def test_the_model_is_not_shown_the_row_of_an_approval_but_is_told_to_say_nothing() -> (
    None
):
    """On Haiku, listing the approved row in `<recorded>` made it write "נרשם: ..."
    twice running after the owner's yes (T235 recording); code's sentence says it, so
    the block hides the row and says so, and the guard still holds it."""
    from aibos_api.modules.onboarding.context import RecordedRow, recorded_block

    row = RecordedRow(
        "r1", "confirmed", "service", {"name": "פן", "price_amount": "80"}
    )
    block = recorded_block([row], hedged=0, refused=0, waiting=0)
    assert "פן" not in block and "r1" not in block
    assert "no row was written this turn" in block and "approved" in block
    other = RecordedRow("r1", "said", "service", {"name": "גוונים"})
    both = recorded_block([other, row], hedged=0, refused=0, waiting=0)
    assert "r1 (said)" in both and "(confirmed)" not in both
