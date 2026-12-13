"""The v2 reply: one model call after the answer is recorded, and the guards that decide
whether its text may be shown (T233 step 5, design 2 step T8 and T9, 4.2, 4.3, 4.4).

A reply may answer the owner from `<brain>`, say what was recorded (only what the rows
listed in `<recorded>` say), ask one question about a candidate, or ask nothing at all
(`asks: "none"`). Nothing here writes: this file imports neither the owner's path nor an
approval nor the Brain's write file, and the `owner-path` contract (`pyproject.toml`)
makes that a failing check, not a review remark. `agent.py` holds the turn's order and
reads the rows this file judges against.

THE MODEL PROPOSES, CODE DECIDES. The reply's own fields are never evidence: `asks` is
checked against the candidates code listed, `acknowledges` is ignored (code grades the
text against the rows it read itself, `said.grounded`), the panel against the catalog
(`panels.check`). A reply the guards refuse is not stored and not shown: `Refused` with
a stable code, and the turn falls back the way v1's does (the echo of what was
recorded and the catalog's hint). The codes: `empty`, `question_when_none` (`asks` is
"none" and the text asks), `two_questions`, `off_list`, `no_question` (it names a
candidate and asks nothing), `ungrounded`, `link_not_given`, and (T235, rule C)
`confirm_unlisted` (`confirms` names an alias code did not list this turn) and
`lead_in` (an offer whose `asks` is not "none", or whose text is more than a short
lead-in: a question mark, a line break, three sentences, a number that is not a row's).

THE OFFER (T235). When `confirms` is the alias of the one suggestion code listed
(`Basis.confirm_alias`), the model's text is only a lead-in and the reply's stored text
is that lead-in, a line break and `Basis.confirm_line`, which code wrote: the model
never writes the question, so the one question mark of the reply is code's and the
last line is the line the next turn's yes is compared with. This file never sees
an id and never imports `confirm.py` (it would reach `proposals.review`): `agent.py`
passes the two strings.

THE STREAM (design 12.2). The reply is judged WHOLE at the end (`judge`, the authority)
and is heard sentence by sentence while it is written (`ReplyStreamer`): a sentence is
released only when it is complete and has passed its own guards (`said.grounded` against
the `Basis` read before the call), so no refused sentence is ever sent and every
`partial` is a prefix of the text the turn stores. The guards a prefix can decide (a
second question mark, a question mark under `asks: "none"`, a link nobody gave, an
`asks` off the list) stop the stream for good the moment they are seen; the ones it
cannot (a number, a claim word) wait for the whole sentence. The last `partial` is the
stored text, sent by `finish`. A reply refused after some of it was heard is replaced
by the turn's fallback on `done`. The catalog is an argument: this file holds no
requirement id and no word of a vertical.
"""

import re
from dataclasses import dataclass
from typing import Protocol, cast

from pydantic_core import from_json

from aibos_api.modules.brain.catalog import Catalog
from aibos_api.modules.llm import LLMRequest, SinkBinder
from aibos_api.modules.onboarding.panels import Checked, check
from aibos_api.modules.onboarding.prompts import (
    MAX_REPLY_CHARS,
    NO_QUESTION,
    Reply,
    ReplyV4,
)
from aibos_api.modules.onboarding.said import (
    Row,
    asks_a_question,
    asks_more_than_one,
    given_links,
    grounded,
    links_in,
    number_keys,
    shown_text,
)

MAX_RAW_CHARS = 8000  # a reply's JSON longer than this is not streamed any more
_MARKUP = re.compile(r"[*_`#>]+")  # what `shown_text` takes out
# A sentence ends at ".", "!" or "?" followed by a space or a line break (so not inside
# "9.5" or "salon.co.il"), or at a line break: `said.grounded`'s own reading.
_SENTENCE_END = re.compile(r"[.!?\u061f]+(?=\s)|\n")
# A lead-in (T235): at most two sentences, one line, a few hundred characters.
LEAD_IN_SENTENCES = 2
LEAD_IN_CHARS = 400
_SENTENCES = re.compile(r"[^.!?\u061f]+(?:[.!?\u061f]+|$)")


class PartialSink(Protocol):
    """Who hears the reply's text. The core never knows who."""

    async def partial(self, text: str) -> None: ...


class Refused(Exception):
    """The reply may not be shown (`code`). Never carries the model's words."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Basis:
    """What a reply is judged against, all of it read by code before the call.

    `candidates`: the ids the reply may ask about. `rows`: the rows this turn wrote
    (`context.grounding_rows`). `brain`: the render the model was shown (the numbers
    and links it holds may be repeated). `message`: the owner's message of this turn.
    `window`: the owner's messages of the recent turns (a link the owner gave may be
    repeated; their numbers never). `waiting`: the values of waiting suggestions (a
    sentence that names its source may repeat them). `others`: the names of the entries
    that exist elsewhere (a claim of recording that names one no row is about is
    refused). `hedged`: the numbers of the facts of this message that were dropped as
    unsure (never said as known)."""

    candidates: tuple[str, ...]
    rows: tuple[Row, ...]
    brain: str
    message: str
    window: tuple[str, ...] = ()
    waiting: tuple[str, ...] = ()
    others: tuple[str, ...] = ()
    hedged: frozenset[str] = frozenset()
    # T235: the alias of the one suggestion this reply may offer and the line code wrote
    # for it (both None: nothing is offered this turn).
    confirm_alias: str | None = None
    confirm_line: str | None = None


@dataclass(frozen=True)
class Replied:
    """An accepted reply: the text as stored, the requirement it asks (None when it
    asks nothing) and the panel code kept (`panels.check`)."""

    text: str
    asked: str | None
    checked: Checked
    offered: bool = False


def lead_in_problem(text: str, basis: Basis, *, whole: bool = True) -> bool:
    """The text is not a lead-in: a line break, a question mark, more than
    `LEAD_IN_SENTENCES` sentences, more than `LEAD_IN_CHARS` characters, or a number
    that is not one of this turn's rows (a lead-in repeats no value: the line says it).
    Every test is monotone, so the stream applies it to the text so far with
    `whole=False` (the last sentence, maybe unfinished, is then not counted)."""
    if "\n" in text or asks_a_question(text) or len(text) > LEAD_IN_CHARS:
        return True
    sentences = [
        m.group().strip() for m in _SENTENCES.finditer(text) if m.group().strip()
    ]
    if not whole and sentences and not re.search(r"[.!?\u061f]$", text.rstrip()):
        sentences.pop()
    if len(sentences) > LEAD_IN_SENTENCES:
        return True
    if any(c.isdecimal() for c in text):
        keys = number_keys(text)
        return not keys or not keys <= {k for row in basis.rows for k in row.keys}
    return False


def _offer(reply: Reply | ReplyV4, text: str, basis: Basis) -> Replied:
    """`confirms` is set: the text is a lead-in and the stored reply ends with code's
    line."""
    if (
        basis.confirm_alias is None
        or basis.confirm_line is None
        or getattr(reply, "confirms", None) != basis.confirm_alias
    ):
        raise Refused("confirm_unlisted")
    if reply.asks != NO_QUESTION or lead_in_problem(text, basis):
        raise Refused("lead_in")
    refusal = grounded(
        text,
        rows=basis.rows,
        brain=basis.brain,
        message=basis.message,
        window=basis.window,
        waiting=basis.waiting,
        others=basis.others,
        hedged=basis.hedged,
    )
    if refusal is not None:
        raise Refused(refusal.code)
    # never the model's own: the checked panel of "no question" is none
    return Replied(f"{text}\n{basis.confirm_line}", None, check(None, None), True)


def judge(reply: Reply | ReplyV4, basis: Basis, catalog: Catalog) -> Replied:
    """The guards, in order; `Refused` with the first one the reply breaks."""
    text = shown_text(reply.text, MAX_REPLY_CHARS)
    if not text:
        raise Refused("empty")
    if getattr(reply, "confirms", None) is not None:
        return _offer(reply, text, basis)
    if reply.asks == NO_QUESTION:
        if asks_a_question(text):
            raise Refused("question_when_none")
        asked: str | None = None
    else:
        if asks_more_than_one(text):
            raise Refused("two_questions")
        if reply.asks not in basis.candidates:
            raise Refused("off_list")
        if not asks_a_question(text):
            raise Refused("no_question")
        asked = reply.asks
    refusal = grounded(
        text,
        rows=basis.rows,
        brain=basis.brain,
        message=basis.message,
        window=basis.window,
        waiting=basis.waiting,
        others=basis.others,
        hedged=basis.hedged,
    )
    if refusal is not None:
        raise Refused(refusal.code)
    requirement = None if asked is None else catalog.requirement(asked)
    return Replied(text, asked, check(reply.panel, requirement))


class ReplyStreamer:
    """Turns the growing JSON of the reply into `partial` events (design 12.2).

    Nothing until `asks` is complete (the text, the last field, began). Then, each
    time the text grew by a twentieth or the JSON is whole: the monotone guards on the
    text so far (a second `?`, a `?` under `asks: "none"`, a link nobody gave in the
    words that are complete) stop the stream for good; every sentence that is complete
    and not yet judged is judged ALONE by `said.grounded`; the passed ones are sent as
    the text up to the last of them, as the stored reply would show it. A sentence
    that is refused is never sent, and nothing after it. The last sentence has nothing
    after it to say it is whole: `finish` sends the stored text, which the whole reply
    was judged to be. An offer (T235) streams only its lead-in, under the same guards
    and the lead-in's own; `finish` then sends the stored text, which ends with the
    line code wrote: that line is always the last thing the owner sees arrive."""

    def __init__(self, sink: PartialSink, basis: Basis) -> None:
        self._sink = sink
        self._basis = basis
        self._linked = given_links(basis.brain, basis.message, *basis.window)
        self._raw = ""
        self._sent = ""
        self._cut = 0  # the plain text before this was judged and sent
        self._seen = 0
        self._stopped = False

    async def on_text(self, piece: str) -> None:
        if self._stopped:
            return
        self._raw += piece
        if len(self._raw) > MAX_RAW_CHARS:
            self._stopped = True
            return
        try:
            found = from_json(self._raw.encode(), allow_partial="trailing-strings")
        except ValueError:
            return
        if not isinstance(found, dict) or not isinstance(found.get("text"), str):
            return
        asks = found.get("asks")
        confirms = found.get("confirms")
        whole = _whole(self._raw)
        if not isinstance(asks, str) or (list(found)[-1] == "asks" and not whole):
            return  # `asks` is not complete: nothing can be judged yet
        if asks != NO_QUESTION and asks not in self._basis.candidates:
            self._stopped = True
            return
        if confirms is not None and confirms != self._basis.confirm_alias:
            self._stopped = True  # an offer code did not list: `judge` refuses it
            return
        text = cast(str, found["text"])
        if len(text) < self._seen + max(1, self._seen // 20) and not whole:
            return
        self._seen = len(text)
        plain = _MARKUP.sub("", text)
        if confirms is not None and (
            asks != NO_QUESTION or lead_in_problem(plain, self._basis, whole=whole)
        ):
            self._stopped = True  # more than a lead-in: `judge` refuses it
            return
        if self._monotone_stop(asks, plain):
            self._stopped = True
            return
        await self._release(plain)

    def _monotone_stop(self, asks: str, plain: str) -> bool:
        """A guard a prefix of the text can already break for good."""
        if asks == NO_QUESTION and asks_a_question(plain):
            return True
        if asks != NO_QUESTION and asks_more_than_one(plain):
            return True
        # Only words that are complete: "salon.co" may still become "salon.co.il".
        complete = plain[: max(map(plain.rfind, (" ", "\n", "\t"))) + 1]
        return any(k not in self._linked for k in links_in(complete)[0])

    async def _release(self, plain: str) -> None:
        cut = self._cut
        while (end := _SENTENCE_END.search(plain, cut)) is not None:
            sentence = plain[cut : end.end()].strip()
            if sentence and self._refuses(sentence):
                self._stopped = True
                break
            cut = end.end()
        if cut == self._cut:
            return
        self._cut = cut
        shown = shown_text(plain[:cut], MAX_REPLY_CHARS)
        if shown and shown != self._sent:
            self._sent = shown
            await self._sink.partial(shown)

    def _refuses(self, sentence: str) -> bool:
        basis = self._basis
        return (
            grounded(
                sentence,
                rows=basis.rows,
                brain=basis.brain,
                message=basis.message,
                window=basis.window,
                waiting=basis.waiting,
                others=basis.others,
                hedged=basis.hedged,
            )
            is not None
        )

    async def finish(self, stored: str) -> None:
        """The accepted reply, as stored: sent unless it was the last partial."""
        if stored != self._sent:
            self._sent = stored
            await self._sink.partial(stored)


def _whole(raw: str) -> bool:
    """The JSON is complete: no more text can come."""
    try:
        from_json(raw.encode())
    except ValueError:
        return False
    return True


async def reply(
    port: SinkBinder,
    request: LLMRequest,
    basis: Basis,
    catalog: Catalog,
    sink: PartialSink | None = None,
) -> Replied:
    """The reply call and its guards: `Replied`, or `Refused`; any failure of the call
    itself is raised as it is (the turn turns it into a fallback code). `sink` hears
    the reply as `ReplyStreamer` releases it, and then exactly the stored text."""
    if sink is None:
        response = await port.complete(request)
        return judge(cast(Reply | ReplyV4, response.parsed), basis, catalog)
    streamer = ReplyStreamer(sink, basis)
    response = await port.stream(request, streamer.on_text)
    accepted = judge(cast(Reply | ReplyV4, response.parsed), basis, catalog)
    await streamer.finish(accepted.text)
    return accepted
