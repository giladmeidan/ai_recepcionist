"""The per-contact protection decision (T320; docs/plan/whatsapp-protection-plan.md
section 3). A PURE function: counts and times in, a decision out. No database, no clock,
no import of a model, a port or the receptionist. `turn._claim` reads the counts under
the contact's advisory lock (by the database's clock) and acts on the decision.

NO LIMIT LIVES HERE (owner's rule, 2026-12-16): every number is in `ProtectionLimits`,
which has no default value and is built from the settings (`limits_from_settings`). A
test passes its own.

THE ORDER, each check a stop unless said, and stops before the wait:
 2. the business's daily spend cap (it exists since T315): `budget_exhausted`;
 3. the contact's own spend, a share of that cap: `contact_budget`;
 4. the contact's outbound PARTS in the roll, with room left for the largest reply
    (`parts + reply_max_parts > parts_per_day`): `contact_parts`. This is the check that
    bounds what Meta bills; it comes before the replies' count;
 5. the contact's replies in the roll: `contact_cap`;
 7. the same typed text again, after the contact's last `duplicate_repeats` replies that
    were sent all answered that very text, within the window: a DUPLICATE, no model
    call, no reply. So the first repeat is answered once more (a customer whose answer
    did not help, or never arrived, must be heard) and the next one in a row is not.
    It costs nothing, so it is decided before the wait (the plan lists it after: the
    same outcome, sooner);
 6. the turns in the short window: a WAIT (`contact_throttled`), never a stop.
(Checks 1 and 8 are not here: 1 is T321; 8, a message that is not text, is answered by
the claim once this function allows the turn.)

THE CONTACT LINE. A stop of check 3, 4 or 5 says `notify` once per roll: the claim
writes the polite line only when this contact has not been told in the roll. It is the
only fixed line that may go past `parts_per_day` (by one). Every other fixed line is one
part and must fit inside it: the cap line of check 2 says `notify` only while one more
part fits, and the others (a non-text line, the apology) are sent only after check 4
left room for a whole reply."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from aibos_api.core.settings import Settings

__all__ = [
    "BUDGET_EXHAUSTED",
    "CONTACT_CODES",
    "DUPLICATE",
    "NOT_ANSWERED",
    "PAUSED",
    "Allow",
    "ContactCounts",
    "Decision",
    "Duplicate",
    "ProtectionLimits",
    "Stop",
    "Wait",
    "limits_from_settings",
    "protect",
]

# The turn codes a decision carries (also written to the audit event's `reason`).
BUDGET_EXHAUSTED: Final = "budget_exhausted"
CONTACT_BUDGET: Final = "contact_budget"
CONTACT_PARTS: Final = "contact_parts"
CONTACT_CAP: Final = "contact_cap"
CONTACT_THROTTLED: Final = "contact_throttled"
DUPLICATE: Final = "duplicate"
# T309 (ADR-042): the chat is paused (a handoff and no resume); the batch is taken as a
# silent record. Not a limit, and decided before every limit, but it is an ending that
# did not answer, so it is counted with the others here.
PAUSED: Final = "paused"
# The stops that carry the contact line, and every ending that is not an answer (the
# short window and the replies' count look at turns that answered).
CONTACT_CODES: Final = (CONTACT_BUDGET, CONTACT_PARTS, CONTACT_CAP)
NOT_ANSWERED: Final = (
    "interrupted",
    DUPLICATE,
    PAUSED,
    BUDGET_EXHAUSTED,
    *CONTACT_CODES,
)
# A wait is never shorter than this: the job comes back after it, so zero would spin.
# (An implementation detail of the wait, not a protection limit.)
_MIN_WAIT_SECONDS: Final = 1.0


@dataclass(frozen=True)
class ProtectionLimits:
    """Every limit of the decision. No default on purpose: built from the settings.

    `day_seconds` is the roll of the per-day counts (parts, replies, spend, the contact
    line): `protect` does not read it, the claim's counts do, so that one value is the
    roll of every one of them."""

    business_cap_usd: Decimal
    contact_spend_share: Decimal
    parts_per_day: int
    replies_per_day: int
    turns_per_window: int
    window_seconds: float
    day_seconds: float
    reply_max_parts: int
    duplicate_window_seconds: float
    duplicate_min_chars: int
    duplicate_repeats: int


def limits_from_settings(settings: Settings) -> ProtectionLimits:
    """The limits the worker runs with. Floats from the settings become exact decimals
    through their text, so 0.25 is 0.25."""
    return ProtectionLimits(
        business_cap_usd=Decimal(str(settings.whatsapp_daily_cap_usd)),
        contact_spend_share=Decimal(str(settings.whatsapp_contact_spend_share)),
        parts_per_day=settings.whatsapp_contact_parts_per_day,
        replies_per_day=settings.whatsapp_contact_replies_per_day,
        turns_per_window=settings.whatsapp_contact_turns_per_window,
        window_seconds=settings.whatsapp_contact_window_seconds,
        day_seconds=settings.whatsapp_contact_day_seconds,
        reply_max_parts=settings.whatsapp_reply_max_parts,
        duplicate_window_seconds=settings.whatsapp_duplicate_window_seconds,
        duplicate_min_chars=settings.whatsapp_duplicate_min_chars,
        duplicate_repeats=settings.whatsapp_duplicate_repeats,
    )


@dataclass(frozen=True)
class ContactCounts:
    """What the claim read, under the contact's lock, by the database's clock.

    - `business_spent_usd`, `cap_told`: the business's WhatsApp spend in the roll, and
      whether this chat was already told today that she is not available;
    - `contact_spent_usd`: the model spend of this contact's chats in the roll;
    - `parts`: the contact's outbound rows in the roll whose status is not `failed`;
    - `replies`: the contact's distinct answered turns (a model reply or a fixed line)
      in the roll;
    - `turns_in_window`, `oldest_turn_age_seconds`: the contact's answered turns in the
      short window, and the age of the oldest of them (None when there are none);
    - `contact_line_told`: a contact line was already sent to her in the roll, in any of
      her chats;
    - `typed_text`: the folded text when the customer TYPED it, else None (a tap, a
      bare number, a message that is not text: a repeat of those is always answered,
      owner's Q2); `last_reply_texts`: the customer's text of the contact's latest turns
      whose reply was sent within the repeated-text window, newest first, at most
      `duplicate_repeats` of them."""

    business_spent_usd: Decimal
    cap_told: bool
    contact_spent_usd: Decimal
    parts: int
    replies: int
    turns_in_window: int
    oldest_turn_age_seconds: float | None
    contact_line_told: bool
    typed_text: str | None
    last_reply_texts: tuple[str, ...]


@dataclass(frozen=True)
class Allow:
    """The turn may go on (the model, or the fixed line for a message that is not
    text)."""


@dataclass(frozen=True)
class Wait:
    """Not now: the job comes back after `seconds`, and nothing is lost."""

    seconds: float
    code: str = CONTACT_THROTTLED


@dataclass(frozen=True)
class Stop:
    """No model call and no answer to these messages; they are taken once, as a closed
    turn that failed with `code`. `notify`: write the one fixed line for it."""

    code: str
    notify: bool


@dataclass(frozen=True)
class Duplicate:
    """The same text again: no model call, no reply, the messages taken."""

    code: str = DUPLICATE


type Decision = Allow | Wait | Stop | Duplicate


def _normal(value: str) -> str:
    """The text with every run of spaces and line breaks one space, ends trimmed."""
    return " ".join(value.split())


def _is_duplicate(counts: ContactCounts, limits: ProtectionLimits) -> bool:
    """Typed text of enough characters that each of the last `duplicate_repeats` sent
    replies answered: the same words again, and again."""
    if counts.typed_text is None:
        return False
    text = _normal(counts.typed_text)
    last = counts.last_reply_texts[: limits.duplicate_repeats]
    return (
        len(text) >= limits.duplicate_min_chars
        and len(last) == limits.duplicate_repeats
        and all(_normal(said) == text for said in last)
    )


def protect(counts: ContactCounts, limits: ProtectionLimits) -> Decision:
    # 2: the business's cap. Its line is one part: told only while it still fits.
    if counts.business_spent_usd >= limits.business_cap_usd:
        fits = counts.parts + 1 <= limits.parts_per_day
        return Stop(BUDGET_EXHAUSTED, notify=not counts.cap_told and fits)
    new = not counts.contact_line_told
    # 3: this contact's share of it.
    if counts.contact_spent_usd >= limits.business_cap_usd * limits.contact_spend_share:
        return Stop(CONTACT_BUDGET, notify=new)
    # 4: parts, with room for the largest reply.
    if counts.parts + limits.reply_max_parts > limits.parts_per_day:
        return Stop(CONTACT_PARTS, notify=new)
    # 5: replies.
    if counts.replies >= limits.replies_per_day:
        return Stop(CONTACT_CAP, notify=new)
    # 7: the same typed text again. Costs nothing, so before the wait.
    if _is_duplicate(counts, limits):
        return Duplicate()
    # 6: the short window: wait until the oldest counted turn leaves it.
    if counts.turns_in_window >= limits.turns_per_window:
        oldest = counts.oldest_turn_age_seconds or 0.0
        return Wait(max(_MIN_WAIT_SECONDS, limits.window_seconds - oldest))
    return Allow()
