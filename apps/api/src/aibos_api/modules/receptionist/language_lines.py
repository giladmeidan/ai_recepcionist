"""What becomes of a reply in another language than the one code chose (T386).

`Speech` belongs to one turn of `loop.py`. A finished reply of hers (text and choices)
that `language_check` finds in another language is not sent: she is asked once for it
again, in the turn's one correction, and while her text is written no part of such a
sentence is streamed. When the second is wrong too, when no call or too little time is
left to ask, or when the model fails while she writes it again, code's own line goes
out: the news of what was done in the turn, or that there is no answer, with the offer
of a message. Such a turn is a reply, never a model fault that is tried again (T381).

Only her words are read: a summary, the salon's questions and the lines here are code's
and are in the language the turn was given."""

import asyncio
import html
import json
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from aibos_api.modules.receptionist import texts
from aibos_api.modules.receptionist.language_check import Tongue
from aibos_api.modules.receptionist.models import Outcome, TurnOutput
from aibos_api.modules.receptionist.replies import shown_text
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.tools import ToolOutcome, appointment_text

# Code's words, one part of `loop.correction`.
CORRECTION_LANGUAGE = (
    "Your reply is not written in {language}. This customer is answered only in "
    "{language}, whatever language they write in or ask for: send the same reply "
    "again with its text and every choice in {language}, and nothing in another "
    "language. Keep a name, a brand or an address as the salon's data or the customer "
    "wrote it. Do not repeat a tool call that already worked in this turn. "
)
# A rewrite is asked for only this long after the turn began, and waited for this long,
# and never later than a little before the turn's deadline (`turn.
# TURN_DEADLINE_SECONDS`), so that code's line still goes out.
ASK_UNTIL_SECONDS = 45.0
REWRITE_SECONDS = 35.0
REPLY_BY_SECONDS = 80.0
# What was done, in the order it is told.
_TOLD: tuple[Outcome, ...] = ("booked", "message_taken", "lead_captured", "handed_off")


@dataclass
class Speech:
    """The language of one turn: `tongue` judges her words, `document` names what was
    booked. `held`: she was asked to write a reply again."""

    tongue: Tongue
    document: SnapshotDocument
    held: bool = False
    booked: list[ToolOutcome] = field(default_factory=list)
    began: float = field(default_factory=time.monotonic)

    def heard(self, outcome: ToolOutcome) -> None:
        """A tool of this turn answered: what it booked, and whom it named."""
        if outcome.outcome == "booked":
            self.booked.append(outcome)
        for found in (outcome.read, outcome.offered):
            for person in (found or {}).get("people") or ():
                self.tongue.words.add_name(person["name"])

    def is_wrong(self, output: TurnOutput) -> bool:
        return self.tongue.is_wrong(shown_text(output.text), output.choices)

    def may_ask(self) -> bool:
        return time.monotonic() - self.began <= ASK_UNTIL_SECONDS

    def correction(self) -> str:
        return CORRECTION_LANGUAGE.format(language=self.tongue.name)

    def rewrite_ends(self) -> float:
        """When the reply she writes again is waited for no longer (the loop's
        clock)."""
        left = self.began + REPLY_BY_SECONDS - time.monotonic()
        return asyncio.get_running_loop().time() + min(REWRITE_SECONDS, left)

    def right_part(self, output: TurnOutput, confirmed: set[str]) -> TurnOutput:
        """Her words as they may stand above a summary of code's: what was done in the
        turn in code's words, or else her sentences in the right language."""
        if not self.tongue.in_another(shown_text(output.text), output.choices):
            return output
        done = self._news(confirmed)
        text = done or self.tongue.right_part(shown_text(output.text))
        return output.model_copy(update={"text": text, "choices": []})

    def fixed(
        self, confirmed: set[str], tried: set[str], *, unknown: bool
    ) -> TurnOutput:
        """The reply code writes in place of hers. `unknown`: whether a booking of this
        turn was made is not known."""
        language = self.tongue.code
        outcome: Outcome = "unknown"
        text = self._news(confirmed)
        if text:
            outcome = next(o for o in _TOLD if o in confirmed)
        elif unknown:
            text = texts.NOT_CERTAIN[language]
        else:
            lines = [texts.NO_ANSWER[language]]
            if "create_booking" in tried:
                lines.insert(0, texts.NOT_BOOKED[language])
            text = " ".join(lines)
        return TurnOutput(outcome=outcome, text=text, choices=[], facts=[])

    def _news(self, confirmed: set[str]) -> str:
        """What tools of this turn did, one line each. Empty when nothing was done."""
        lines: list[str] = []
        for outcome in _TOLD:
            if outcome not in confirmed:
                continue
            said = texts.DONE[outcome][self.tongue.code]
            if outcome == "booked":
                lines += [said.format(what=what) for what in self._bookings()]
            else:
                lines.append(said)
        return "\n".join(lines)

    def _bookings(self) -> Sequence[str]:
        """Each booking the calendar confirmed in this turn, from the tool's result."""
        names = {s.id: s.name for s in self.document.services}
        found: dict[str, None] = {}
        for outcome in self.booked:
            said = json.loads(outcome.content)
            what = appointment_text(
                names.get(uuid.UUID(said["service_id"]), ""),
                datetime.fromisoformat(said["start"]),
                self.tongue.code,
                html.unescape(said.get("person", "")),
            )
            found[what] = None
        return list(found)


__all__ = ["CORRECTION_LANGUAGE", "Speech"]
