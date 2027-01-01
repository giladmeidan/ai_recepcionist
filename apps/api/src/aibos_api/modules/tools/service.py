"""The tool registry and `execute` (T105 step 2, decision 8).

`execute` runs ONE tool call inside the caller's session and transaction: it never opens
a session, takes no scope and imports no channel code. The caller (the receptionist's
turn) opens a short transaction, takes the conversation's lock, checks the turn is still
open, calls `execute`, writes the `action` event it returns, and commits. So the row the
tool made, the invocation, the audit event and the `action` event are all there or none
is, and nothing is reported to the model before the commit.

A call is checked in this order, and the first failure is a REFUSAL: a `refused`
invocation row (the only trace, never the input; an unknown tool has no name in it) and
an `is_error` result for the model with a stable code and a fixed hint, never an
exception text. Unknown tool, no permission, not available in a simulation, invalid
input (the contract's input model), then the tool's own check (the phone). A call that
passes is a success: the same idempotency key in this conversation gives back the first
call's row and writes nothing; otherwise the tool's row, the `succeeded` invocation and
the audit event are written.

AUDIT. `message.taken`, `handoff.requested` and (T301) `lead.captured` carry the tool,
its version and for a handoff the reason code, for a lead the service id. Never a name,
a phone or a text.

T301. `capture_lead` runs here like the first two (it needs no calendar). The two tools
that reach a calendar cannot run in one transaction around a call that may take seconds:
`booking.execute_calendar_tool` runs them in three steps and uses this module's `refuse`
and `invocation` for the refusal rows.
"""

import hashlib
import json
import re
import uuid
from collections.abc import Mapping
from typing import Any, Protocol

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.tools.contracts import (
    PERMISSION_REQUEST_HANDOFF,
    PERMISSION_TAKE_MESSAGE,
    Checked,
    HandoffInput,
    TakeMessageInput,
    ToolContext,
    ToolDefinition,
    ToolDescription,
    ToolOutcome,
    ToolRefusal,
    ToolResult,
    schema_for_model,
)
from aibos_api.modules.tools.leads import CAPTURE_LEAD
from aibos_api.modules.tools.pinned import resolve_phone
from aibos_api.modules.tools.policy import require_hebrew
from aibos_api.modules.tools.validation import phone_written

# Codes the model is told, each with one fixed hint. They never hold the input.
HINTS: Mapping[str, str] = {
    "unknown_tool": "That tool does not exist. Use only the tools you were given.",
    "not_permitted": (
        "This chat may not use that tool. Do not try again: tell the customer plainly "
        "what you cannot do and offer what you can."
    ),
    "not_available": "That tool is not available in this chat. Do not try again.",
    "invalid_input": (
        "The input was not valid. Check every field against the tool's schema and "
        "call it again."
    ),
    "phone_missing": (
        "There is no phone number yet. Ask the customer for it, then call the tool "
        "again."
    ),
    "phone_invalid": (
        "That is not a phone number. Ask the customer to write it again, then call "
        "the tool again."
    ),
    "phone_unverified": (
        "The customer has not written that number in this chat. Ask for it and pass "
        "exactly what they write."
    ),
    # T343: the model's "placeholder" calls (`policy.require_hebrew`).
    "text_not_hebrew": (
        "Nothing was done: the text has no Hebrew. If the customer did not ask to "
        "leave a message or their details and no rule calls for it, do not call it: "
        "go on with what they asked. Otherwise call it again with the text in Hebrew."
    ),
    "summary_not_hebrew": (
        "Nothing was done: the summary has no Hebrew. If nobody asked for a person "
        "and no rule calls for one (a complaint, for example), do not call it: go on "
        "with what the customer asked. Otherwise call it again with a summary in "
        "Hebrew."
    ),
    # T301: the booking tools.
    "no_calendar": (
        "There is no calendar behind booking in this chat. Do not try again: tell the "
        "customer plainly and offer to take a message."
    ),
    "outside_hours": (
        "The salon is closed now, and outside its opening hours this chat only takes "
        "messages. Do not try again: offer to take a message."
    ),
    "unknown_service": (
        "That is not a service on the salon's list. Use the id of a service from the "
        "list you were given."
    ),
    "service_not_bookable": (
        "This service cannot be booked in the chat. Do not try again: offer to take a "
        "message."
    ),
    "invalid_range": (
        "The dates must be one day or at most 14 days, and the last day must not be "
        "before the first."
    ),
    "too_far": (
        "Only the next 14 days can be booked here. Do not try again: tell the customer "
        "and offer to take a message."
    ),
    "not_a_slot": (
        "That is not one of the salon's free times. Call check_availability and offer "
        "only times it returns."
    ),
    "slot_taken": (
        "That time is no longer free. Offer the other times in this result, or call "
        "check_availability again. Do not say it is booked."
    ),
    # T301 and T330 (ADR-030 decision 15): code decides that the customer agreed to this
    # booking. Each hint says nothing was booked, not to call again in this message, and
    # what to write next, so a refusal costs one message and not a turn's last calls.
    "not_confirmed": (
        "Nothing was booked by this call: your previous message did not read this "
        "booking back and ask only whether to book it, so the customer has not agreed "
        "to it yet. Do not call "
        "create_booking again in this message. If the day, the time or the service is "
        "one you have not read back yet, call check_availability for it first and "
        "read back only a time it returned. Write one message that reads back the "
        "service named exactly as in the salon's data, the day, the time as digits "
        "(for example 10:00), the customer's name exactly as you pass it to "
        "create_booking and their phone if they typed it, and ends with one question, "
        "whether to book it, and no other question, with a yes and a no as the "
        "choices. Call create_booking only after their next "
        "message says yes."
    ),
    "read_back_incomplete": (
        "Nothing was booked by this call: your previous message left out part of the "
        "booking (the parts are listed in `missing`), so the customer has not agreed "
        "to all of it. Do not call create_booking again in this message. Write one "
        "message that reads back all of it, the service named exactly as in the "
        "salon's data, the day, the time as digits (for example 10:00), the "
        "customer's name exactly as you pass it to create_booking and their phone if "
        "they typed it, ask for a yes with a yes and a no as the choices, and call "
        "create_booking only after their next message says yes."
    ),
    "not_a_yes": (
        "Nothing was booked by this call: the customer's message is not a plain yes "
        "to what you read back (it may be a question, a change, a no or a doubt, a "
        "yes with something else beside it, an earlier message you never answered, or"
        " a tap on an older message of yours). Do not call create_booking again in "
        "this message. First answer what they actually said, then write the whole "
        "booking back in one message, also when nothing changed. If they changed the "
        "day, the time or the service, call check_availability for it first and read "
        "back only a time it returned. If they said no, ask what to change. Ask for a"
        " yes with a yes and a no as the choices, and call create_booking only after "
        "a message that says yes."
    ),
    # T324 (ADR-037 decision 5).
    "existing_booking": (
        "Nothing was booked by this call: this customer already has the booking "
        "listed here, made in an earlier chat, and you have not named it in this "
        "chat. Do not call "
        "create_booking again in this message. Name that booking (its service, day "
        "and time as digits) and ask whether this is an additional booking, for "
        "example for someone else; read the new booking back too, and call it only "
        "after their next message says yes."
    ),
    "calendar_unavailable": (
        "The calendar did not answer. Do not say that an appointment was booked now: "
        "say plainly that you cannot reach the calendar now and offer to take a "
        "message."
    ),
    # T330: the create was sent (or an earlier one may have been) and nothing confirmed
    # it, so neither "booked" nor "not booked" is known to be true.
    "booking_unconfirmed": (
        "The calendar did not answer, so it is not known whether this appointment was "
        "made. Do not say it is booked, and do not say that it is not booked or that "
        "there is no appointment: say plainly that you could not confirm the booking "
        "now, and offer to take a message so that the team checks it."
    ),
    "booking_limit": (
        "No more bookings can be made in this chat now. Do not try again: tell the "
        "customer plainly and offer to take a message."
    ),
    # T344 (ADR-045): v2's two tools. `confirm_booking` books only the stored proposal,
    # and code decides whether the customer's message agreed to its card.
    "nothing_proposed": (
        "Nothing was booked: no appointment was proposed in this chat. Call "
        "propose_booking first."
    ),
    "card_not_shown": (
        "Nothing was booked: the customer has not been shown the summary of this "
        "appointment. Call propose_booking again so that it is shown."
    ),
    "card_not_answered": (
        "Nothing was booked: the customer wrote something after the summary that was "
        "not answered, so their yes may not be to it. Answer what they wrote, with "
        'summary "show" so that the summary is shown again.'
    ),
    "card_stale_tap": (
        "Nothing was booked: the customer tapped a choice of an older message. Answer "
        'with summary "show" so that the summary is shown again.'
    ),
    "card_numbers": (
        "Nothing was booked: the customer's message holds a number that is not on the "
        "summary (another time, day or number). If they want a change, call "
        "check_availability and propose_booking with it; otherwise call "
        "propose_booking so that the summary is shown again."
    ),
    "card_declined": (
        "Nothing was booked: the customer answered no to the summary. Ask what they "
        "would like to change."
    ),
    "message_unread": (
        "Nothing was booked: part of what the customer sent was not read. Say so, with "
        'summary "show" so that they can answer the summary again.'
    ),
    "booking_not_on_card": (
        "Nothing was booked: this customer has a booking from an earlier chat that "
        "the summary did not show. Call propose_booking again so that the summary "
        "shows it."
    ),
    "already_proposed": (
        "Only one appointment can be shown for approval at a time, and one was "
        "already made in this message. Wait for the customer's answer."
    ),
    "already_booked": (
        "This appointment is already booked in this chat. Do not propose it again."
    ),
    "unknown_team_member": (
        "Nothing was shown to the customer: team_member must be a name from the team, "
        "exactly as written there, or null when there is no team. Choose someone who "
        "does this treatment and works then."
    ),
    # T352, only on our own diary, where the salon approves bookings itself.
    "message_not_asked": (
        "Nothing was saved: in this chat the customer has not clearly asked for a "
        "message or agreed to one. Do not call take_message or capture_lead again in "
        "this answer, and do not say that anything was noted, saved or passed on. Say "
        "that the salon approves bookings itself and ask whether to take a message "
        "(הודעה) with the day and the person they wish. Take it once they agree."
    ),
    "lead_limit": (
        "The details of enough interested customers were kept in this chat. Do not "
        "try again: say the salon's team will get back to them."
    ),
}


def _check_take_message(given: TakeMessageInput, context: ToolContext) -> Checked:
    # Before the phone: nobody is asked for one for a call that should not be made.
    require_hebrew(given.message, "text_not_hebrew")
    phone = resolve_phone(given.phone, context)
    wanted = json.dumps(
        [given.name, phone, given.message], ensure_ascii=False, separators=(",", ":")
    )
    return Checked(
        key="take_message:" + hashlib.sha256(wanted.encode("utf-8")).hexdigest(),
        values={
            "customer_name": given.name,
            "phone": phone,
            "message": given.message,
        },
    )


# T324 step 4 (BEFORE_PILOT, T315 `ai`): rule 5 and the summary's description ask for a
# noun phrase with no customer as its subject, yet Haiku opened 3 of 3 summaries with
# "הלקוח ביקש". Code decides what the team reads: a summary that OPENS with the customer
# (any gendered or slash form) and a verb of asking or complaining is stored as the noun
# phrase: "בקשה ל..."/"בקשה ש..." and "תלונה על..."/"תלונה ש..." when such a clause
# follows the verb, otherwise the noun, a colon and the rest ("בקשה: תור לפן", a leading
# object marker "את" dropped; T324 review R3). The model's own call is unchanged, so no
# recorded request is. LIMIT: only that opening, and only the verbs below ("הלקוח שאל"
# is kept); a noun that starts with ל or ש is read as a clause ("בקשה שינוי"); the
# customer elsewhere in the text is kept.
_SUBJECT = r"ה?לקוח(?:ה|/ה)?"
_ASKS = r"ביקש(?:ה|/ה)?|מבקש(?:ת|/ת)?|רוצה|רצה|רצתה"
_COMPLAINS = r"מתלונ(?:ן/ת|ן|נת)|התלונ(?:ן/ה|ן|נה)"  # final ן, but נ before a suffix
_OPENING = re.compile(
    rf"^\s*{_SUBJECT}\s+(?:(?P<asks>{_ASKS})|(?P<complains>{_COMPLAINS}))\s+(?P<rest>\S.*)$",
    re.DOTALL,
)

_ASK_CLAUSE = re.compile(r"[לש]")
_COMPLAINT_CLAUSE = re.compile(r"על\s|ש")
_OBJECT_MARKER = re.compile(r"^את\s+")


def neutral_summary(summary: str) -> str:
    """The summary as the team should read it: see `_OPENING`."""
    found = _OPENING.match(summary)
    if found is None:
        return summary
    rest = found.group("rest")
    if found.group("asks"):
        noun, joins = "בקשה", _ASK_CLAUSE.match(rest)
    else:
        noun, joins = "תלונה", _COMPLAINT_CLAUSE.match(rest)
    if joins:
        return f"{noun} {rest}"
    return f"{noun}: {_OBJECT_MARKER.sub('', rest, count=1)}"


def _check_handoff(given: HandoffInput, context: ToolContext) -> Checked:
    # T343: a mistaken hand-over pauses a WhatsApp chat.
    require_hebrew(given.summary, "summary_not_hebrew")
    return Checked(
        key="handoff_to_human",
        values={"reason": given.reason, "summary": neutral_summary(given.summary)},
        audit={"reason": given.reason},
    )


TAKE_MESSAGE = ToolDefinition(
    name="take_message",
    version=1,
    description=(
        "Leave a message for the salon's team, so that someone calls the customer back "
        "or deals with a request you cannot answer. Call it only after the customer "
        "has given their name and a phone number in this chat: pass the number exactly "
        "as the customer wrote it (null only if you were told the number is already "
        "known), and write the message in a few clear words in Hebrew, for the team. "
        "Never invent or complete a name or a number. It has succeeded only when the "
        "result says so."
    ),
    input_model=TakeMessageInput,
    output_model=ToolResult,
    permission=PERMISSION_TAKE_MESSAGE,
    idempotency="input",
    audit_action=AuditAction.MESSAGE_TAKEN,
    audit_target=AuditTarget.MESSAGE_TAKEN,
    runs_in_simulation=True,
    outcome="message_taken",
    check=_check_take_message,
    insert_sql=(
        "insert into public.messages_taken (business_id, conversation_id, "
        "customer_name, phone, message) values (:business_id, :conversation_id, "
        ":customer_name, :phone, :message) returning id"
    ),
)

HANDOFF_TO_HUMAN = ToolDefinition(
    name="handoff_to_human",
    version=1,
    description=(
        "Ask a person at the salon to take over this chat: when the customer asks for "
        "a person, has a complaint, or you cannot help and a message is not enough. "
        "Give a reason code and a summary of one or two sentences for the person who "
        "will read it. It is done once per chat. It has succeeded only when the "
        "result says so."
    ),
    input_model=HandoffInput,
    output_model=ToolResult,
    permission=PERMISSION_REQUEST_HANDOFF,
    idempotency="conversation",
    audit_action=AuditAction.HANDOFF_REQUESTED,
    audit_target=AuditTarget.HANDOFF,
    runs_in_simulation=True,
    outcome="handed_off",
    check=_check_handoff,
    insert_sql=(
        "insert into public.handoffs (business_id, conversation_id, reason, summary) "
        "values (:business_id, :conversation_id, :reason, :summary) returning id"
    ),
)

# The tools the model is shown today (T105).
REGISTRY: Mapping[str, ToolDefinition] = {
    d.name: d for d in (HANDOFF_TO_HUMAN, TAKE_MESSAGE)
}

# What `execute` can run: the above and the tools of T301 that need no calendar. The
# receptionist is not shown `capture_lead` until its prompt asks for it, and no chat is
# given its permission until the configuration allows it (`pinned.booking_permissions`).
EXECUTABLE: Mapping[str, ToolDefinition] = {**REGISTRY, CAPTURE_LEAD.name: CAPTURE_LEAD}

# The permissions a chat with the receptionist is given by default: the caller's code
# grants them, so a channel that must not take messages simply does not.
RECEPTIONIST_PERMISSIONS = frozenset(
    {PERMISSION_TAKE_MESSAGE, PERMISSION_REQUEST_HANDOFF}
)


def describe_tools() -> list[ToolDescription]:
    """What the model is shown, in a fixed order (the order is part of the cached
    prefix)."""
    return [
        ToolDescription(
            name=d.name,
            description=d.description,
            input_schema=schema_for_model(d.input_model),
        )
        for d in sorted(REGISTRY.values(), key=lambda d: d.name)
    ]


class Named(Protocol):
    """What a refusal needs of a tool: its name and version (a calendar tool of
    `booking.py` is not a `ToolDefinition`)."""

    @property
    def name(self) -> str: ...

    @property
    def version(self) -> int: ...


async def succeeded_count(
    session: AsyncSession,
    context: ToolContext,
    tool: str,
    *,
    this_turn: bool = False,
) -> int:
    """How many times `tool` succeeded in this chat (or this turn), by what was written
    in `tool_invocations`: the count a per-chat limit is taken against."""
    return int(
        (
            await session.execute(
                text(
                    "select count(*) from public.tool_invocations where "
                    "business_id = :b and conversation_id = :c and tool = :t "
                    "and status = 'succeeded' and (not :this_turn or turn = :turn)"
                ),
                {
                    "b": context.business_id,
                    "c": context.conversation_id,
                    "t": tool,
                    "this_turn": this_turn,
                    "turn": context.turn,
                },
            )
        ).scalar_one()
    )


async def turn_wrote(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    turn: int,
) -> bool:
    """Did any tool of this turn succeed in writing something (T381: such a turn is
    never tried again)?"""
    return bool(
        await session.scalar(
            text(
                "select exists (select 1 from public.tool_invocations where "
                "business_id = :b and conversation_id = :c and turn = :turn "
                "and status = 'succeeded')"
            ),
            {"b": business_id, "c": conversation_id, "turn": turn},
        )
    )


async def invocation(
    session: AsyncSession,
    context: ToolContext,
    definition: Named | None,
    *,
    error_code: str | None = None,
    key: str | None = None,
    result_id: uuid.UUID | None = None,
) -> None:
    await session.execute(
        text(
            "insert into public.tool_invocations (business_id, conversation_id, turn, "
            "tool, version, status, error_code, idempotency_key, result_id) values "
            "(:business_id, :conversation_id, :turn, :tool, :version, :status, "
            ":error_code, :key, :result_id)"
        ),
        {
            "business_id": context.business_id,
            "conversation_id": context.conversation_id,
            "turn": context.turn,
            "tool": None if definition is None else definition.name,
            "version": None if definition is None else definition.version,
            "status": "refused" if error_code is not None else "succeeded",
            "error_code": error_code,
            "key": key,
            "result_id": result_id,
        },
    )


async def refuse(
    session: AsyncSession,
    context: ToolContext,
    definition: Named | None,
    code: str,
    fields: list[str] | None = None,
    extra: Mapping[str, Any] | None = None,
    hints: Mapping[str, str] | None = None,
) -> ToolOutcome:
    """`hints` are a tool's own words for its codes, read before `HINTS`."""
    await invocation(session, context, definition, error_code=code)
    hint = (hints or {}).get(code) or HINTS[code]
    body: dict[str, Any] = {"status": "error", "error": code, "hint": hint}
    if fields:
        body["fields"] = fields
    if extra:
        body.update(extra)
    return ToolOutcome(
        status="refused",
        content=json.dumps(body, ensure_ascii=False),
        is_error=True,
        tool=None if definition is None else definition.name,
        version=None if definition is None else definition.version,
        error_code=code,
    )


# T315 (BEFORE_PILOT "Handoff without a phone"): on WhatsApp a customer may be known by
# an id only, and the team has no number to call. The handoff tool's result then says
# so, the way ADR-030 decision 15 puts a hint in a result rather than a sentence in the
# prompt (so the prompt version and the recorded cassettes do not change).
NO_CALLBACK_NOTE = (
    "No phone number is known for this customer, so the team cannot call them back: do "
    "not promise a call or that someone will get back to them by phone. Say that the "
    "team has been told, and that if they want to be contacted they can write their "
    "phone number here."
)


def _note_for(definition: ToolDefinition, context: ToolContext) -> str | None:
    if (
        definition.name == "handoff_to_human"
        and context.channel == "whatsapp"
        and context.contact_phone is None
        and not phone_written(context.customer_texts)
    ):
        return NO_CALLBACK_NOTE
    return None


def _success(
    definition: ToolDefinition,
    result_id: uuid.UUID,
    *,
    repeat: bool,
    context: ToolContext,
) -> ToolOutcome:
    note = _note_for(definition, context)
    return ToolOutcome(
        status="succeeded",
        content=ToolResult(
            result=definition.outcome, already_done=repeat, note=note
        ).model_dump_json(exclude_none=True),
        is_error=False,
        tool=definition.name,
        version=definition.version,
        result_id=result_id,
        outcome=definition.outcome,
        repeat=repeat,
        action={
            "tool": definition.name,
            "version": definition.version,
            "result": definition.outcome,
            "result_id": str(result_id),
            "repeat": repeat,
        },
    )


async def execute(
    session: AsyncSession, context: ToolContext, name: str, given: object
) -> ToolOutcome:
    """Run one tool call in the caller's transaction. See the module docstring."""
    definition = EXECUTABLE.get(name)
    if definition is None:
        return await refuse(session, context, None, "unknown_tool")
    if definition.permission not in context.permissions:
        return await refuse(session, context, definition, "not_permitted")
    if context.simulation and not definition.runs_in_simulation:
        return await refuse(session, context, definition, "not_available")
    if (
        context.salon_approves
        and definition.name in ("take_message", "capture_lead")
        and not context.message_wished
    ):
        return await refuse(session, context, definition, "message_not_asked")
    try:
        parsed = definition.input_model.model_validate(given)
    except ValidationError as error:
        known = definition.input_model.model_fields
        fields = sorted(
            {
                str(e["loc"][0])
                for e in error.errors(include_input=False, include_url=False)
                if e["loc"] and e["loc"][0] in known
            }
        )
        return await refuse(session, context, definition, "invalid_input", fields)
    try:
        checked = definition.check(parsed, context)
    except ToolRefusal as refusal:
        return await refuse(
            session, context, definition, refusal.code, extra=refusal.extra
        )
    first = (
        await session.execute(
            text(
                "select result_id from public.tool_invocations where "
                "business_id = :b and conversation_id = :c and idempotency_key = :k "
                "and status = 'succeeded'"
            ),
            {
                "b": context.business_id,
                "c": context.conversation_id,
                "k": checked.key,
            },
        )
    ).scalar_one_or_none()
    if first is not None:
        return _success(definition, first, repeat=True, context=context)
    if (
        definition.per_chat_limit is not None
        and await succeeded_count(session, context, definition.name)
        >= definition.per_chat_limit
    ):
        return await refuse(session, context, definition, definition.limit_code)
    result_id = (
        await session.execute(
            text(definition.insert_sql),
            {
                "business_id": context.business_id,
                "conversation_id": context.conversation_id,
                **checked.values,
            },
        )
    ).scalar_one()
    await invocation(session, context, definition, key=checked.key, result_id=result_id)
    await record(
        session,
        business_id=context.business_id,
        action=definition.audit_action,
        target_type=definition.audit_target,
        target_id=result_id,
        payload={
            "tool": definition.name,
            "tool_version": definition.version,
            **checked.audit,
        },
    )
    return _success(definition, result_id, repeat=False, context=context)


async def record_code_handoff(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    reason: str,
    summary: str,
) -> uuid.UUID:
    """A handoff that CODE asks for, not the model (T309, ADR-042): the contact-limit
    line (`contact_limit`) and the owner's take-over (`owner_took_over`). The row and
    its `handoff.requested` audit event are written in the caller's transaction, so
    there is never one without the other. `reason` is a code and `summary` a fixed
    sentence the caller owns: never the customer's words or the model's. The audit
    payload is the reason and `source: code` (a tool's carries `tool` and its version):
    no text, no phone. The chat is paused from this row on (`channels.turn`)."""
    handoff_id = (
        await session.execute(
            text(HANDOFF_TO_HUMAN.insert_sql),
            {
                "business_id": business_id,
                "conversation_id": conversation_id,
                "reason": reason,
                "summary": summary,
            },
        )
    ).scalar_one()
    await record(
        session,
        business_id=business_id,
        action=AuditAction.HANDOFF_REQUESTED,
        target_type=AuditTarget.HANDOFF,
        target_id=handoff_id,
        payload={"reason": reason, "source": "code"},
    )
    return handoff_id  # type: ignore[no-any-return]
