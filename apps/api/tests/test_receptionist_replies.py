"""What the model's answer becomes before anyone sees it (T105 review C2, C3, C9, C10,
E7, S2, S4, S5).

The model may write a longer list or a longer button label than we show, and a
character a person could not safely read; code trims and cleans, and only `outcome` and
`text` (not empty) are strict. The same cleaning (`shown_text`) is what the stream sends
and what a stored reply holds. The Markdown patterns are bounded, and the streamer's
work grows with the text, not with the text squared.
"""

import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from aibos_api.modules.llm import InvalidOutput
from aibos_api.modules.receptionist.loop import ReplyStreamer
from aibos_api.modules.receptionist.models import (
    MAX_CHOICES,
    MAX_FACTS,
    MAX_REPLY_CHARS,
    Inbound,
    TurnOutput,
)
from aibos_api.modules.receptionist.prompt import build_prompt
from aibos_api.modules.receptionist.replies import (
    build_reply,
    shown_text,
    strip_markdown,
)
from aibos_api.modules.snapshots.document import SnapshotDocument
from pydantic import ValidationError

NOW = datetime(2027, 3, 1, 8, 5, tzinfo=UTC)
# Built, not written: a bidirectional character in the source would reorder it for
# whoever reads it.
RLO, LRI, PDI, RLM = chr(0x202E), chr(0x2066), chr(0x2069), chr(0x200F)


def salon(services: int = 15) -> SnapshotDocument:
    return SnapshotDocument.model_validate(
        {
            "schema_version": 1,
            "business": {
                "name": "מספרת דנה",
                "category": "hair_salon",
                "time_zone": "Asia/Jerusalem",
            },
            "location": None,
            "hours": {"weekly": [], "dates": []},
            "services": [
                {
                    "id": str(uuid.UUID(int=100 + n)),
                    "source": "owner",
                    "name": f"שירות {n}",
                    "description": None,
                    "price": {"kind": "fixed", "amount": "120.00", "currency": "ILS"},
                    "duration_minutes": None,
                }
                for n in range(services)
            ],
            "employees": [],
            "policies": [],
            "faqs": [],
            "preferences": None,
        }
    )


def output(**given: Any) -> TurnOutput:
    return TurnOutput.model_validate(
        {"outcome": "answered", "text": "שלום", "choices": [], "facts": [], **given}
    )


def test_the_whole_price_list_fits_in_one_reply() -> None:
    """C2: the demo salon has 15 services; naming them all is the obvious question."""
    prompt = build_prompt(salon(15), [], "x", now=NOW)
    keys = [f"services/{n}" for n in range(1, 16)]
    reply, found = build_reply(output(facts=keys), prompt.index)
    assert [f.key for f in reply.facts] == keys
    assert reply.dropped_facts == 0 and len(found) == 15


def test_facts_beyond_the_bound_are_cut_not_failed_and_counted() -> None:
    prompt = build_prompt(salon(60), [], "x", now=NOW)
    keys = [f"services/{n}" for n in range(1, 61)]
    reply, _ = build_reply(output(facts=keys), prompt.index)
    assert [f.key for f in reply.facts] == keys[:MAX_FACTS]
    assert reply.dropped_facts == 60 - MAX_FACTS


def test_choices_over_forty_characters_are_dropped_and_the_first_four_stay() -> None:
    prompt = build_prompt(salon(1), [], "x", now=NOW)
    long = "א" * 47
    reply, _ = build_reply(
        output(choices=["אחת", long, "שתיים", "שלוש", "ארבע", "חמש"]), prompt.index
    )
    labels = [o.label for o in reply.parts[1].options]  # type: ignore[union-attr]
    assert labels == ["אחת", "שתיים", "שלוש", "ארבע"]
    assert len(labels) == MAX_CHOICES


def test_text_over_the_bound_is_cut_in_the_stored_reply_and_the_stream_alike() -> None:
    prompt = build_prompt(salon(1), [], "x", now=NOW)
    reply, _ = build_reply(output(text="א" * 2600), prompt.index)
    assert len(reply.parts[0].text) == MAX_REPLY_CHARS  # type: ignore[union-attr]
    assert shown_text("א" * 2600) == "א" * MAX_REPLY_CHARS


def test_only_outcome_and_the_presence_of_a_text_are_strict() -> None:
    TurnOutput.model_validate(
        {
            "outcome": "answered",
            "text": "א" * 5000,
            "choices": ["x" * 90] * 9,
            "facts": ["k" * 90] * 99,
        }
    )
    # An empty text is well formed: the loop holds it back and asks once more (T105 F1);
    # `build_reply` still refuses to store one.
    assert output(text="").text == ""
    for bad in (
        {"outcome": "rebooked"},
        {"text": None},
    ):
        with pytest.raises(ValidationError):
            output(**bad)


def test_the_schema_tells_the_model_what_each_field_is() -> None:
    schema = TurnOutput.model_json_schema()["properties"]
    for name in ("outcome", "text", "choices", "facts"):
        assert schema[name].get("description"), name
    assert "maxLength" not in json.dumps(schema) and "maxItems" not in json.dumps(
        schema
    )


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("hello\x00there", "hellothere"),
        ("a\x1bb\x7fc", "abc"),
        ("שלום" + RLO + "עולם", "שלוםעולם"),
        ("a" + LRI + "b" + PDI + "c", "abc"),
        ("שורה\nשורה", "שורה\nשורה"),
        ("a\tb", "a b"),
        ("a\r\nb", "a\nb"),
        ("שלום" + RLM + "עולם", "שלום" + RLM + "עולם"),  # the Hebrew marks stay
    ],
)
def test_characters_a_person_could_not_safely_read_are_stripped(
    raw: str, shown: str
) -> None:
    assert shown_text(raw) == shown
    prompt = build_prompt(salon(1), [], "x", now=NOW)
    reply, _ = build_reply(output(text=raw + " ok", choices=[raw + "x"]), prompt.index)
    stored = json.dumps(reply.model_dump(mode="json"), ensure_ascii=False)
    assert "\x00" not in stored and RLO not in stored and "\x1b" not in stored


def test_a_lone_surrogate_in_a_text_is_stripped_too() -> None:
    # Pydantic refuses one in a model's JSON already (a failed turn, not a stored one);
    # the cleaning does not depend on that.
    assert shown_text("a\ud83db") == "ab"


def test_a_reply_that_is_nothing_but_unreadable_characters_is_not_an_answer() -> None:
    prompt = build_prompt(salon(1), [], "x", now=NOW)
    with pytest.raises(InvalidOutput):
        build_reply(output(text="\x00" + RLO), prompt.index)


@pytest.mark.parametrize("bad", ["a\ud83d", "x \ud800 y", "\udc00"])
def test_a_lone_surrogate_in_the_customers_text_is_refused_not_a_500(bad: str) -> None:
    with pytest.raises(ValidationError):
        Inbound(
            conversation_id=uuid.uuid4(),
            channel="playground",
            message_key=uuid.uuid4(),
            text=bad,
        )


# --- bounded cost (S2, C10) ---------------------------------------------------------


@pytest.mark.parametrize(
    "evil",
    [" *a" * 3000, "[" * 8000, "<a" * 4000, "![" * 4000, "**a " * 2000, "`a" * 4000],
)
def test_no_crafted_text_makes_the_markdown_cleaning_slow(evil: str) -> None:
    """Before the patterns were bounded each of these took seconds to minutes; the
    bound here is 1000 times what the fixed code needs."""
    started = time.perf_counter()
    strip_markdown(evil[: MAX_REPLY_CHARS * 2])
    shown_text(evil)
    assert time.perf_counter() - started < 5.0


class Heard:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def partial(self, text: str) -> None:
        self.texts.append(text)

    async def action(self, action: Any) -> None:  # pragma: no cover - unused here
        raise AssertionError


def reply_json(text: str) -> str:
    return json.dumps(
        {"outcome": "answered", "text": text, "choices": [], "facts": []},
        ensure_ascii=False,
    )


@pytest.mark.anyio
async def test_the_work_of_a_stream_grows_with_the_text_not_its_square(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A STEP bound, so it cannot flake: the characters handed to the cleaning over a
    whole reply fed in 4-character pieces. Cleaning the whole text for every piece costs
    about 500,000 for a reply cut at 2,000; the bound is 150,000."""
    cleaned = 0
    real = shown_text

    def counting(text: str) -> str:
        nonlocal cleaned
        cleaned += len(text)
        return real(text)

    monkeypatch.setattr("aibos_api.modules.receptionist.loop.shown_text", counting)
    heard = Heard()
    streamer = ReplyStreamer(heard, set())
    full = reply_json("שלום עולם " * 600)  # 6,000 characters, cut at 2,000
    for i in range(0, len(full), 4):
        await streamer.on_text(full[i : i + 4])
    assert cleaned < 150_000
    assert heard.texts[-1] == real("שלום עולם " * 600)
    assert len(heard.texts) > 20  # it still grew in many steps


@pytest.mark.anyio
async def test_the_stream_stops_when_the_text_passes_the_bound() -> None:
    heard = Heard()
    streamer = ReplyStreamer(heard, set())
    full = reply_json("א" * 3000)
    for i in range(0, len(full), 50):
        await streamer.on_text(full[i : i + 50])
    assert max(len(t) for t in heard.texts) == MAX_REPLY_CHARS
    assert heard.texts.count("א" * MAX_REPLY_CHARS) == 1


@pytest.mark.anyio
async def test_a_crafted_stream_cannot_hold_the_event_loop() -> None:
    started = time.perf_counter()
    heard = Heard()
    streamer = ReplyStreamer(heard, set())
    full = reply_json(" *a" * 4000)
    for i in range(0, len(full), 4):
        await streamer.on_text(full[i : i + 4])
    assert time.perf_counter() - started < 10.0  # was 14.5 s for 4,000 characters
    assert heard.texts and heard.texts[-1] == shown_text(" *a" * 4000)


@pytest.mark.anyio
async def test_unreadable_characters_are_not_sent() -> None:
    heard = Heard()
    streamer = ReplyStreamer(heard, set())
    full = reply_json("שלום" + RLO + "\x00 עולם")
    for i in range(0, len(full), 3):
        await streamer.on_text(full[i : i + 3])
    assert heard.texts[-1] == "שלום עולם"
    assert all(RLO not in t and "\x00" not in t for t in heard.texts)
