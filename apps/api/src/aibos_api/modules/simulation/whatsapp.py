"""The simulation's WhatsApp mode (T306 D5, ADR-036 decision 5): what a customer's side
of a WhatsApp conversation looks like to the core, and what her replies look like on
the customer's phone. PURE: no database, no model, no clock.

WHY IT LIVES HERE. `receptionist` imports no channel code (invariant 15), and the
simulation chat is a `simulation` chat on the DRAFT, so the heavier road (webhook,
stored
messages, a contact, a `whatsapp` chat on the live version, the WhatsApp cap) is not
taken. What a run needs from WhatsApp is only the channel's own rules, and those are
functions of text: `channels.inbox.fold` (what a burst, a tap and a bare number become)
and `channels.render.render_reply` (what a stored reply becomes). This module calls them
and nothing else of the channel.

THE CUSTOMER'S SIDE. Every input goes through `fold`:
- the FIRST message of a scenario is a burst of two (the greeting `whatsapp.greeting` of
  the lines file, then the scenario's line): one turn, one reply;
- a later line is one message;
- a CHOICE is a tap: when her last reply offered buttons or a list (never numbered text)
  and one of its options names the start the scenario wants (its `HH:MM`), the customer
  taps that option before her next line, once. The tap is the id `render.tap_id` gave
  the option, so `fold` maps it back to the option's own label through `options_of`,
  the way the worker's turn does. A tap is a look at a time, never a yes: the scenario's
  own "yes" line still follows.
- the contact carries a VERIFIED invented phone (`SIMULATED_PHONE`), so the core is told
  the number is known and she does not ask for it.

HER SIDE. `render_transcript` renders the stored replies on WhatsApp's limits (the
channel's `MessagingCapabilities` defaults, the same the real port has) as a pure
function of what is stored: nothing about the rendering is saved, so a change to the
renderer shows on the next read."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict

from aibos_api.modules.channels.inbox import (
    Folded,
    Pending,
    PreviousOptions,
    fold,
    options_of,
)
from aibos_api.modules.channels.port import (
    ButtonsMessage,
    ListMessage,
    MessagingCapabilities,
)
from aibos_api.modules.channels.render import (
    Outgoing,
    choice_style,
    render_reply,
    tap_id,
)
from aibos_api.modules.receptionist.models import ChoiceOption, ChoicesPart, TurnView
from aibos_api.modules.receptionist.whatsapp_texts import language_of
from aibos_api.modules.simulation.scenarios import Lines, lines_of_file

__all__ = [
    "CAPABILITIES",
    "SIMULATED_PHONE",
    "Tap",
    "WhatsappChoice",
    "WhatsappMessage",
    "burst",
    "plain",
    "previous_options",
    "render_transcript",
    "tap_for",
    "tapped",
]

# An invented, verified number. The simulation's customer never has a real one.
SIMULATED_PHONE: Final = "+972501234567"
# What the real port allows; the simulation must not allow more.
CAPABILITIES: Final = MessagingCapabilities()


def _greeting(lines: Lines | None = None) -> str:
    words = lines if lines is not None else lines_of_file()
    whatsapp = words["whatsapp"]
    assert isinstance(whatsapp, dict)
    return str(whatsapp["greeting"])


def _pending(
    conversation: uuid.UUID,
    number: int,
    place: int,
    at: datetime,
    *,
    body: str,
    kind: str = "text",
    reply_id: str | None = None,
) -> Pending:
    """One message as the channel's store would hold it. Its id is made from the chat
    and the place, so a retried turn names the same messages."""
    return Pending(
        provider_message_id=f"sim.{conversation}.{number}.{place}",
        kind=kind,
        handled_as="turn",
        body=body,
        reply_id=reply_id,
        at=at,
        age_seconds=0.0,
    )


def burst(
    conversation: uuid.UUID,
    number: int,
    line: str,
    at: datetime,
    *,
    lines: Lines | None = None,
) -> Folded:
    """The scenario's first message: a greeting, then the line, folded into ONE text."""
    messages = [
        _pending(conversation, number, 1, at, body=_greeting(lines)),
        _pending(conversation, number, 2, at, body=line),
    ]
    return fold(messages, PreviousOptions({}))


def plain(conversation: uuid.UUID, number: int, line: str, at: datetime) -> Folded:
    """One typed message."""
    return fold([_pending(conversation, number, 1, at, body=line)], PreviousOptions({}))


@dataclass(frozen=True)
class Tap:
    """A button or list row the customer touches: the reply it is in (`turn`), the
    option's id and its title. `kind` is what WhatsApp calls the message."""

    turn: int
    option_id: str
    label: str
    kind: Literal["button_reply", "list_reply"]


def previous_options(turns: Sequence[TurnView]) -> PreviousOptions:
    """Every option of every reply so far, by (turn, option id): what a tap id is read
    against. A bare number is never played, so no numbered options are kept."""
    by_id: dict[tuple[int, str], str] = {}
    for view in turns:
        if view.reply is not None:
            by_id |= options_of(list(view.reply.parts), view.turn)
    return PreviousOptions(by_id)


def tap_for(last: TurnView | None, wants: str) -> Tap | None:
    """The tap the customer makes on `last`, her last reply, or None. It must be
    tappable (buttons or a list) and one option's title must contain `wants` (a time
    such as `10:00`)."""
    if last is None or last.reply is None:
        return None
    for part in last.reply.parts:
        if not isinstance(part, ChoicesPart) or not part.options:
            continue
        style = choice_style([o.label for o in part.options], CAPABILITIES)
        if style == "numbered":
            continue
        option = _first_naming(part.options, wants)
        if option is not None:
            if style == "buttons":
                return Tap(last.turn, option.id, option.label, "button_reply")
            return Tap(last.turn, option.id, option.label, "list_reply")
    return None


def _first_naming(options: Sequence[ChoiceOption], wants: str) -> ChoiceOption | None:
    return next((o for o in options if wants in o.label), None)


def tapped(
    conversation: uuid.UUID,
    number: int,
    tap: Tap,
    turns: Sequence[TurnView],
    at: datetime,
) -> Folded:
    """The tap as one folded text: `fold` finds the option by the id we gave it, never
    by the title WhatsApp echoes."""
    message = _pending(
        conversation,
        number,
        1,
        at,
        body=tap.label,
        kind=tap.kind,
        reply_id=tap_id(tap.turn, tap.option_id),
    )
    return fold([message], previous_options(turns))


# --- what her replies look like on the customer's phone ---------------------------


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class WhatsappChoice(_Model):
    """A button or a list row: the id its tap returns and its title."""

    id: str
    title: str


class WhatsappMessage(_Model):
    """One message as WhatsApp delivers it, for the reply of `turn`. `button_text` is
    the label of the one button that opens a list."""

    turn: int
    kind: Literal["text", "buttons", "list"]
    body: str
    button_text: str | None = None
    choices: list[WhatsappChoice]


def _shown(turn: int, outgoing: Outgoing) -> WhatsappMessage:
    message = outgoing.message
    if isinstance(message, ButtonsMessage):
        return WhatsappMessage(
            turn=turn,
            kind="buttons",
            body=message.body,
            choices=[WhatsappChoice(id=c.id, title=c.title) for c in message.buttons],
        )
    if isinstance(message, ListMessage):
        return WhatsappMessage(
            turn=turn,
            kind="list",
            body=message.body,
            button_text=message.button_text,
            choices=[WhatsappChoice(id=c.id, title=c.title) for c in message.rows],
        )
    return WhatsappMessage(turn=turn, kind="text", body=message.body, choices=[])


def render_transcript(
    turns: Sequence[TurnView], languages: Sequence[str] | None = None
) -> list[WhatsappMessage]:
    """Every replied turn's reply as the messages WhatsApp would carry, in order. The
    language of the fixed lines (a list's button, a numbered text's intro) is the
    customer's, read from all her words among the salon's `languages`, as the worker's
    delivery reads it."""
    language = language_of([t.customer_text for t in turns], languages)
    shown: list[WhatsappMessage] = []
    for view in turns:
        if view.reply is None:
            continue  # a turn that did not reply has nothing to show
        for outgoing in render_reply(
            view.reply.parts, view.turn, CAPABILITIES, language
        ):
            shown.append(_shown(view.turn, outgoing))
    return shown
