"""What code knows of a turn that may book on a calendar that knows no people (T386):
the summary she called for, the yes the customer has just given, and what a reply of
hers leaves undone. `loop.DiaryLooks` is our own diary's.

WHAT WAS DONE COMES FIRST. A message or a lead saved in the same turn is told above the
summary, in code's words where hers do not (`news`). After a hand-over there is no
summary and no question: the chat is a person's, and the reply says so alone. No reply
then names the proposal, so no later yes books it.

THE REPLY ENDS WITH THE SUMMARY. Once `propose_booking` is accepted, code writes the
turn's reply: her own sentences that leave the one question alone, then the summary
(`diary_reply.summary_reply`). It needs no words of hers, so it also goes out when her
last call fails.

WHAT IS LEFT UNDONE (`wrong_with`). A reply that asks again after a yes, that reads a
booking back or asks whether to book in her own words, or that leaves the summary behind
while the booking is still wanted, books nothing and leads to nothing: she is told once
of each. The reply in hand goes out when that round fails."""

import asyncio
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from aibos_api.modules.receptionist.booking_sentences import (
    BOOK_IT_NOW,
    CALL_PROPOSE,
    SHOW_IT_AGAIN,
)
from aibos_api.modules.receptionist.booking_words import (
    Known,
    starts_then,
    unbacked_claim,
)
from aibos_api.modules.receptionist.change_words import NO_CHANGES, unbacked_change
from aibos_api.modules.receptionist.diary_reply import (
    plain_sentences,
    says_saved,
    summary_reply,
)
from aibos_api.modules.receptionist.models import (
    ACTION_OUTCOMES,
    AvailabilityRead,
    TurnOutput,
)
from aibos_api.modules.receptionist.replies import shown_text
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.tools import (
    BookingSummary,
    LookedTime,
    Proposal,
    ToolOutcome,
    as_data,
    leaves_it_open,
    reads_back,
    summary_text,
)
from aibos_api.modules.tools.confirmation import times_named

# Past this much of a turn a reply is not sent back, what follows is waited for this
# long, and never later than a little before the turn's deadline (`turn.
# TURN_DEADLINE_SECONDS`).
ASK_UNTIL_SECONDS = 45.0
ROUND_SECONDS = 35.0
REPLY_BY_SECONDS = 80.0
_SUMMARY = "propose_booking"
_BOOK = "create_booking"
# The guard's refusals of it: the customer has not agreed to it yet.
_NO_YES = frozenset({"not_confirmed", "not_a_yes", "read_back_incomplete"})


def book_it_now(agreed: Proposal) -> str:
    """`BOOK_IT_NOW` for the summary the customer said yes to."""
    return BOOK_IT_NOW.format(
        service=as_data(agreed.service), start=agreed.start.isoformat()
    )


def times_of(reads: Sequence[AvailabilityRead]) -> list[LookedTime]:
    """The free starts of stored looks, as the reply's checks read them. This calendar
    names nobody."""
    return [
        LookedTime(read.service_id, datetime.fromisoformat(slot), uuid.UUID(int=0), "")
        for read in reads
        for slot in read.slots
    ]


@dataclass
class SummaryTurn:
    """One turn's. `agreed`: the summary the newest message says yes to. `left_open`:
    her last reply ended with a summary, and that message is neither a yes nor its
    no. `saved`: an earlier turn of the chat did something."""

    document: SnapshotDocument
    today: datetime
    known: Known
    looked: list[LookedTime]
    agreed: Proposal | None = None
    left_open: bool = False
    saved: bool = False
    summary: BookingSummary | None = None
    asked: set[str] = field(default_factory=set)  # what she was asked to put right
    held: TurnOutput | None = None  # the last reply that was sent back
    acted: bool = False  # after that she used a tool that does something
    unread: bool = False  # a booking of this turn was refused: no yes to it
    refused: bool = False  # the same, for whatever reason: the yes is spent
    # T395: the bookings of this turn a line of the salon's speaks against: none of them
    # is shown, booked or tried again in it.
    ruled_out: set[tuple[uuid.UUID, datetime]] = field(default_factory=set)
    rule_asked: bool = False  # she named a line the salon did not write
    _summed: tuple[uuid.UUID, datetime] | None = None
    began: float = field(default_factory=time.monotonic)

    @property
    def rounds(self) -> int:
        return len(self.asked)

    def heard(self, outcome: ToolOutcome) -> None:
        """A tool of this turn answered."""
        if outcome.summary is not None:
            self.summary = outcome.summary
        if outcome.proposal is not None:
            kept = Proposal.model_validate(outcome.proposal)
            self._summed = (kept.service_id, kept.start)
        if outcome.ruled_out is not None:
            self.ruled_out.add(outcome.ruled_out)
            if outcome.ruled_out == self._summed:
                self.summary = None
        self.rule_asked = self.rule_asked or outcome.error_code == "rule_not_found"
        self.unread = self.unread or outcome.error_code in _NO_YES
        if outcome.tool == _BOOK and outcome.is_error:
            self.refused = True
        if outcome.read is not None:
            self.looked += times_of([AvailabilityRead.model_validate(outcome.read)])

    def round_ends(self) -> float:
        """When her next answer is waited for no longer (the loop's clock)."""
        left = self.began + REPLY_BY_SECONDS - time.monotonic()
        return asyncio.get_running_loop().time() + min(ROUND_SECONDS, left)

    def reply(
        self,
        said: TurnOutput | None,
        language: str,
        confirmed: set[str],
        *,
        unknown: bool,
        news: Callable[[], str] = str,
    ) -> TurnOutput | None:
        """The reply that ends with the summary of this turn; None where there is none,
        or a booking was made, or may have been (`unknown`), since. `news`: what the
        turn did, in code's words. After a hand-over it is that, and no summary."""
        if self.summary is None or "booked" in confirmed or unknown:
            return None
        saved = self.saved or bool(confirmed)

        def claims(sentence: str) -> bool:
            return (
                unbacked_claim(sentence, None, looked=True) is not None
                or unbacked_change(sentence, NO_CHANGES)
                or (not saved and says_saved(sentence))
            )

        done = said is not None and said.outcome in confirmed
        if said is not None and said.outcome in ACTION_OUTCOMES and not done:
            said = None  # what she says beside a false claim is not trusted either
        if "handed_off" in confirmed:
            kept = plain_sentences(said, claims=claims)
            if said is None or said.outcome != "handed_off" or not kept:
                kept = [news(), *kept]
            return TurnOutput(
                outcome="handed_off",
                text=" ".join(filter(None, kept)),
                choices=[],
                facts=said.facts if said is not None else [],
            )
        output = summary_reply(said, self.summary, language, claims=claims)
        above = output.text.removesuffix(summary_text(self.summary, language))
        if confirmed and not (len(confirmed) == 1 and says_saved(above)):
            output = summary_reply(
                said, self.summary, language, claims=claims, first=news()
            )
        if said is not None and done:
            output = output.model_copy(update={"outcome": said.outcome})
        return output

    def wrong_with(
        self, output: TurnOutput, confirmed: set[str], tried: set[str]
    ) -> str | None:
        """What to tell her of a well-formed reply before it is sent, once for each
        thing. None when it is fine, when this turn did something (that reply must
        reach the customer), and when too little of the turn's time is left."""
        if confirmed or time.monotonic() - self.began > ASK_UNTIL_SECONDS:
            return None
        found = self._left_undone(output, tried)
        if found is None or found[0] in self.asked:
            return None
        self.asked.add(found[0])
        self.held, self.acted = output, False
        return found[1]

    def _left_undone(
        self, output: TurnOutput, tried: set[str]
    ) -> tuple[str, str] | None:
        if _SUMMARY in tried or (_BOOK in tried and not self.unread):
            return None  # she did her part: what came back is hers to tell
        if self.agreed is not None and _BOOK not in tried:
            return "agreed", book_it_now(self.agreed)
        text, choices = shown_text(output.text), output.choices
        zone = ZoneInfo(self.document.business.time_zone)
        # A time the customer has already is spoken of, not asked for.
        looked = [
            t
            for t in self.looked
            if not starts_then(self.known.slots, t.start.astimezone(zone))
        ]
        own = (*(s.name for s in self.document.services), self.document.business.name)
        today = self.today.astimezone(zone).date()
        if reads_back(text, choices, looked, today=today, own=own):
            return "summary", CALL_PROPOSE
        if self.left_open and not self.unread:  # a refusal's hint said the same
            return "open", SHOW_IT_AGAIN
        # "Shall I book it?" with no time beside it. One that names a time the customer
        # has is about that one.
        theirs = times_named(text) & {slot.time for slot in self.known.slots}
        if (
            "?" in text
            and not self.saved
            and not theirs
            and leaves_it_open(text, choices, looked)
        ):
            return "summary", CALL_PROPOSE
        return None


__all__ = ["SummaryTurn", "book_it_now", "times_of"]
