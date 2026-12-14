"""What the v2 setup agent is shown besides the Brain (T233 step 3, design 4.1, 8.1a):
the recent turns, the open items and the rows this turn recorded, as text blocks that
CODE builds from rows.

PURE: no SQL, no model, no `proposals.owner` or `review` (the reply stage imports this
file, and `owner-path` follows indirect imports). The reads that fill these types are
`messages.read_recent`, `proposals.reads.read_pending` and `messages.read_recorded`; the
agent hands their results here.

NONE OF THESE IS EVIDENCE (design 6.2). A window, an open item and a recorded row only
tell the model what to talk about. What the owner said is read from THIS turn's message
by `said.plan` and nothing else; nothing here is ever passed to it. A block is DATA:
every text in it is `<` escaped (`prompts.escape`), on one line (a value cannot start a
fake line), and clipped. Page text (a waiting suggestion's quote and fields) has each
link replaced by "[קישור]" first (`said.mask_links`): a page can plant an address, and
a reply may hold a link only when the owner or the Brain gave it (`said.grounded`).

TWO WINDOWS FROM ONE READ. The reply call sees both sides of each exchange. The extract
call sees the owner's messages and, for each reply, only "(question about <topic>)": the
agent's wording may echo a page's quote, and a fact is read from the owner's own words
only. No requirement id or vertical word is written here: the catalog gives each topic.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from aibos_api.modules.brain.catalog import Catalog, Check, CheckIs
from aibos_api.modules.brain.models import Brain
from aibos_api.modules.onboarding.prompts import WEEKDAYS, escape
from aibos_api.modules.onboarding.said import (
    Row,
    RowClass,
    SetAside,
    entry_words,
    mask_links,
    row_of,
    words_of,
)
from aibos_api.modules.proposals.reads import Pending, PendingItem

RECENT_EXCHANGES = 8
RECENT_CHARS = 6000
OWNER_CLIP = 600
REPLY_CLIP = 400
CLIP_MARK = " […]"
ITEM_CLIP = 120
QUESTION_CLIP = 200
CONFIRM_CLIP = 320
OPEN_ITEMS_CHARS = 1500
RECORDED_ROWS = 20
RECORDED_VALUE_CLIP = 120
# What a link in a page's text is shown as (a draft, O4).
LINK_MARK = "[קישור]"
# The ids of put-off and passed requirements shown at most.
IDS_SHOWN = 15

_META_KEYS = frozenset(
    {
        "id",
        "entry_id",
        "business_id",
        "source",
        "updated_at",
        "created_at",
        "sort_order",
    }
)


def clip(text: str, limit: int) -> str:
    """At most `limit` characters; a longer text is cut and ends with `CLIP_MARK`."""
    if len(text) <= limit:
        return text
    return text[: limit - len(CLIP_MARK)].rstrip() + CLIP_MARK


def _flat(text: str) -> str:
    return " ".join(text.split())


def _safe(text: str, limit: int) -> str:
    """Text we did not write, for a block: one line, clipped, `<` escaped."""
    return escape(clip(_flat(text), limit))


def _page(text: str, limit: int = ITEM_CLIP) -> str:
    """Page text for a block: its links replaced, then as `_safe`."""
    return _safe(mask_links(text, LINK_MARK), limit)


# --- the recent turns ----------------------------------------------------------------


@dataclass(frozen=True)
class Exchange:
    """One turn as the window shows it. `owner` and `reply` are already clipped (and
    marked), so the window's size is known when it is read. `processed` is False for a
    turn that failed or never ended: the owner said it and nothing was recorded.
    `reply` is None for a failed turn and for a fallback (a fixed question, no text);
    `asked` is the requirement the reply asked, None when it asked nothing."""

    turn: int
    owner: str
    processed: bool
    reply: str | None = None
    asked: str | None = None
    fallback: str | None = None
    failure_code: str | None = None
    refused: int = 0

    @property
    def size(self) -> int:
        return len(self.owner) + (0 if self.reply is None else len(self.reply))


def fit(exchanges: Sequence[Exchange], chars: int = RECENT_CHARS) -> list[Exchange]:
    """The newest exchanges whose texts total at most `chars`, in the order given
    (oldest first). The oldest are dropped whole, never cut: a window never holds half
    of a turn."""
    kept: list[Exchange] = []
    total = 0
    for exchange in reversed(exchanges):
        if total + exchange.size > chars:
            break
        kept.append(exchange)
        total += exchange.size
    return kept[::-1]


def _topic(catalog: Catalog, requirement_id: str | None) -> str | None:
    if requirement_id is None:
        return None
    found = next((r for r in catalog.requirements if r.id == requirement_id), None)
    return None if found is None or found.topic is None else found.topic


def question_about(catalog: Catalog, requirement_id: str | None) -> str | None:
    """ "(a question about <topic>)": what the extract call is told of the question the
    owner answers, never the agent's own words; None when nothing is asked."""
    if requirement_id is None:
        return None
    topic = _topic(catalog, requirement_id)
    return f"(a question about {escape(topic) if topic else 'an earlier topic'})"


def question_words(text: str | None) -> str | None:
    """The sentence of the agent's last reply that asks: what a bare yes or no answers,
    and the only agent wording an extract call ever holds (a yes to "אין לכם חניה,
    נכון?" has no meaning without it; v1 sends the whole reply). One line, links
    replaced, at most `QUESTION_CLIP` characters. None when the reply has no text."""
    if not text:
        return None
    flat = _flat(mask_links(text, LINK_MARK))
    sentences = re.split(r"(?<=[.!?؟])\s+", flat)
    asking = [one for one in sentences if "?" in one or "؟" in one]
    return clip(asking[-1] if asking else sentences[-1], QUESTION_CLIP)


def _owner_line(exchange: Exchange) -> str:
    note = "" if exchange.processed else ", not processed"
    return f"owner (turn {exchange.turn}{note}): {escape(_flat(exchange.owner))}"


def reply_window(exchanges: Sequence[Exchange], catalog: Catalog) -> str:
    """The recent turns for the reply call: both sides of each exchange."""
    if not exchanges:
        return "(no earlier turns)"
    lines: list[str] = []
    for e in exchanges:
        lines.append(_owner_line(e))
        if e.reply is not None:
            lines.append(f"agent: {escape(_flat(e.reply))}")
        elif e.processed:
            about = question_about(catalog, e.asked)
            lines.append(f"agent: {about or '(no question)'}")
    return "\n".join(lines)


def extract_window(exchanges: Sequence[Exchange], catalog: Catalog) -> str:
    """The recent turns for the extract call: the owner's messages, and of each reply
    only the topic it asked. The agent's wording never reaches this call."""
    if not exchanges:
        return "(no earlier turns)"
    lines: list[str] = []
    for e in exchanges:
        lines.append(_owner_line(e))
        if e.processed:
            about = question_about(catalog, e.asked)
            lines.append(f"agent: {about or '(no question)'}")
    return "\n".join(lines)


def owner_window(exchanges: Sequence[Exchange]) -> list[str]:
    """The owner's messages of the window, as they were clipped: what `said.grounded`
    takes a link from (a link the owner gave is the owner's to repeat) and what
    `agent.drop_window_numbers` compares a number against."""
    return [e.owner for e in exchanges]


# --- the open items ------------------------------------------------------------------


def waiting_values(pending: Pending) -> list[str]:
    """The values of the waiting suggestions as text, for `said.grounded(waiting=)`: a
    sentence that names its source may repeat them, nothing else may."""
    return [
        text
        for item in pending.items
        for text in (_value_text(v) for v in item.fields.values())
        if text
    ]


def _fields_text(fields: Mapping[str, Any]) -> str:
    parts = []
    for name, value in fields.items():
        text = _value_text(value)
        if text:
            parts.append(f"{_safe(str(name), 40)}={_page(text)}")
    return ", ".join(parts)


def _item_line(item: PendingItem) -> str:
    head = f"- {_safe(item.kind, 40)}"
    if item.key:
        head += f" {_page(item.key)}"
    where = (
        item.source
        if item.source_name is None
        else f"{item.source} {_page(item.source_name)}"
    )
    line = f"{head}: {_fields_text(item.fields)} | from {where}"
    if item.quote:
        line += f' | quote: "{_page(item.quote)}"'
    return line


def _ids(label: str, ids: Sequence[str]) -> str | None:
    if not ids:
        return None
    shown = ", ".join(_safe(i, 60) for i in ids[:IDS_SHOWN])
    more = "" if len(ids) <= IDS_SHOWN else f" (+{len(ids) - IDS_SHOWN} more)"
    return f"{label}: {shown}{more}"


def open_items(
    pending: Pending,
    *,
    skipped: Sequence[str],
    passed: Sequence[str],
    missing_critical: int,
    previous: Exchange | None,
    chars: int = OPEN_ITEMS_CHARS,
    confirm: tuple[str, str] | None = None,
) -> str:
    """The `<open_items>` block: what code knows is open, never what the owner said.
    Waiting suggestions (page text: links replaced, each text clipped), conflicts by
    field names only, what the owner put off or passed, how many important items are
    still missing and what the previous turn did. At most `chars` characters: the
    newest suggestions are dropped first. `confirm` (T235, rule C) is the one
    suggestion the reply may offer, `(alias, the line code would write)`, as a
    `<confirm_target>` after the block: its text is page text (links replaced, one
    line, `<` escaped), never an id."""
    tail: list[str] = []
    for conflict in pending.conflicts:
        about = "" if conflict.about is None else f" {_safe(conflict.about, 40)}"
        names = ", ".join(_safe(f, 40) for f in conflict.fields)
        tail.append(f"- {_safe(conflict.kind, 40)}{about}: {names}")
    if tail:
        tail.insert(0, "conflicts (two values for one thing; field names only):")
    for line in (
        _ids("put off by the owner", skipped),
        _ids("passed by the owner", passed),
        f"important items still missing: {missing_critical}",
    ):
        if line is not None:
            tail.append(line)
    if previous is not None:
        did = [
            f"asked {_safe(previous.asked, 60)}" if previous.asked else "asked nothing"
        ]
        if previous.fallback:
            did.append(f"fallback {_safe(previous.fallback, 40)}")
        if previous.failure_code:
            did.append(f"failed {_safe(previous.failure_code, 40)}")
        if previous.refused:
            did.append(f"refused {previous.refused} facts")
        tail.append("previous turn: " + "; ".join(did))
    items = [_item_line(i) for i in pending.items]

    def build(count: int) -> str:
        head = []
        if pending.total:
            shown = "" if count == pending.total else f", {count} shown"
            head.append(f"waiting for the owner's review ({pending.total}{shown}):")
            head += items[:count]
        return "\n".join([*head, *tail]) or "(nothing open)"

    count = len(items)
    block = build(count)
    while len(block) > chars and count > 0:
        count -= 1
        block = build(count)
    block = clip(block, chars)
    if confirm is not None:
        alias, line = confirm
        target = f'<confirm_target alias="{alias}">{_page(line, CONFIRM_CLIP)}'
        block = f"{block}\n{target}</confirm_target>"
    return block


# --- the rows this turn recorded -----------------------------------------------------


@dataclass(frozen=True)
class RecordedRow:
    """One row this turn wrote, for the reply: an owner's change (`after` the entry as
    it is now, `before` as it was; None for a new entry) or a none (`none` the field it
    says there is none of, the kind's when `field` is None) or, of class `set_aside`
    (T234), a topic the owner declined or put off: `kind` is the template's topic,
    `why` `declined` or `later`, `quote` the owner's words. `cls` is the row's class
    for `said.grounded`."""

    alias: str
    cls: RowClass
    kind: str
    after: Mapping[str, Any] | None = None
    before: Mapping[str, Any] | None = None
    none: bool = False
    field: str | None = None
    why: str | None = None
    quote: str | None = None
    # `set_aside` only (T234 fix pass): the Hebrew words of the requirement's own topic
    # (the template's `topic_words`) and the topic phrases of every other requirement
    words: tuple[str, ...] = ()
    foreign: tuple[str, ...] = ()


def grounding_rows(rows: Sequence[RecordedRow]) -> list[Row]:
    """The rows as `said.grounded` takes them: each with the numbers of its values and
    of its `before`."""
    return [_grounding_row(r) for r in rows]


def _grounding_row(row: RecordedRow) -> Row:
    if row.cls == "set_aside":
        # nothing was written to the Brain: no number is the row's. The topic is named
        # by the template's Hebrew words for it and, for a weekday's requirement, by
        # the day's name ("דילגתי על שישי" is grounded by the row of Friday's hours even
        # when the owner's words did not say the day). The owner's quote is NOT among
        # the words: what the owner said grounds nothing the reply claims (R1)
        words = {
            *(w for phrase in row.words for w in words_of(phrase)),
            *entry_words(row.after),
        }
        return Row(
            row.alias,
            row.cls,
            frozenset(),
            frozenset(words),
            tuple(tuple(words_of(p)) for p in row.foreign),
        )
    return row_of(
        row.alias, row.cls, None if row.none else row.after, row.before, named=True
    )


def set_aside_rows(
    items: Sequence[SetAside], catalog: Catalog, first: int
) -> list[RecordedRow]:
    """The set-asides this turn wrote as rows of class `set_aside`, aliased from
    `r<first>` on (after the turn's `said` rows)."""
    return [
        RecordedRow(
            f"r{first + i}",
            "set_aside",
            catalog.topic_of(item.requirement),
            after=_weekday_of(catalog, item.requirement),
            why=item.why,
            quote=item.quote,
            words=catalog.requirement(item.requirement).topic_words,
            foreign=tuple(
                w
                for r in catalog.requirements
                if r.id != item.requirement
                for w in r.topic_words
            ),
        )
        for i, item in enumerate(items)
    ]


def _weekday_of(catalog: Catalog, rid: str) -> Mapping[str, Any] | None:
    """`{"weekday": n}` when the requirement is about one day of the week (the catalog's
    check), so the day's name is among the words of its row; else None."""
    check = catalog.requirement(rid).satisfied_by
    if (
        isinstance(check, CheckIs)
        and check.check == Check.WEEKDAY_KNOWN
        and isinstance(check.arg, int)
    ):
        return {"weekday": check.arg}
    return None


def other_entries(brain: Brain, pending: Pending) -> list[str]:
    """The names of the entries that exist besides this turn's rows, for `said.grounded`
    (`others`): the services and the employees of the Brain and the keys of the
    suggestions that wait. Policies, questions and the place have no name a reply says,
    so a claim about them is judged by its rows and numbers only."""
    names = [s.name for s in brain.services] + [e.name for e in brain.employees]
    # a key no reply says (a weekday's or a topic's id) is never found in one
    names += [i.key for i in pending.items if i.key]
    return [n for n in dict.fromkeys(names) if n]


def _value_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list | tuple):
        return ", ".join(t for t in (_value_text(v) for v in value) if t)
    text = str(value)
    try:
        if "." in text and Decimal(text) == Decimal(text).to_integral_value():
            return str(Decimal(text).to_integral_value())
    except InvalidOperation:
        pass
    return text


def _shown(name: str, value: Any) -> str:
    if name == "weekday" and isinstance(value, int) and 0 <= value < len(WEEKDAYS):
        return WEEKDAYS[value]
    return _value_text(value)


def _row_text(row: RecordedRow) -> str:
    if row.cls == "set_aside":
        said = f' | the owner said: "{_safe(row.quote, 120)}"' if row.quote else ""
        return f"set aside ({_safe(row.why or '', 20)}): {_safe(row.kind, 120)}{said}"
    if row.none:
        about = row.kind if row.field is None else f"{row.kind}.{row.field}"
        return f"none of {_safe(about, 80)}"
    if row.after is None:
        return f"{_safe(row.kind, 40)} removed"
    parts = []
    for name, value in row.after.items():
        if name in _META_KEYS:
            continue
        now = _shown(name, value)
        if not now:
            continue
        was = None if row.before is None else _shown(name, row.before.get(name))
        change = (
            f" (was: {_safe(was, RECORDED_VALUE_CLIP)})" if was and was != now else ""
        )
        parts.append(f"{_safe(name, 40)}: {_safe(now, RECORDED_VALUE_CLIP)}{change}")
    return f"{_safe(row.kind, 40)} | " + " | ".join(parts)


def recorded_block(
    rows: Sequence[RecordedRow], *, hedged: int, refused: int, waiting: int
) -> str:
    """The `<recorded>` block: each row this turn wrote with its alias and class, then
    the counts of what was NOT recorded (an unsure answer, a refused fact, a suggestion
    waiting for review). A suggestion is never a row: it is only counted."""
    # A row of class `confirmed` is code's own (T235): the model is not shown it, so it
    # has nothing to repeat ("נרשם: ...", seen on Haiku twice running when it was
    # listed); code's sentence says what was approved and the guard still holds the row.
    recorded = [r for r in rows if r.cls not in ("set_aside", "confirmed")]
    approved = any(r.cls == "confirmed" for r in rows)
    if recorded:
        lines = ["rows written this turn (the only things that were recorded):"]
    elif approved:
        # T237 (E5): the owner's yes did write something; "nothing is saved" would be
        # false and contradict the line below
        lines = [
            (
                "no row of the owner's own words was written this turn. The owner's "
                "yes approved a suggestion and code said so in its own sentence: say "
                "nothing of it, with no word of recording or approving."
            )
        ]
    else:
        lines = [
            (
                "no row was written this turn. Use no word of recording: nothing "
                "was recorded, nothing is saved."
            )
        ]
    for row in rows[:RECORDED_ROWS]:
        if row.cls != "confirmed":
            lines.append(f"{row.alias} ({row.cls}): {_row_text(row)}")
    if any(r.cls == "set_aside" for r in rows):
        lines.append(
            "a set_aside row is not a record: it says only that the owner set the "
            "topic aside, so say it with no word of recording"
        )
    if approved and recorded:
        lines.append(
            "the owner's yes approved the suggestion and code said so in its own "
            "sentence: say nothing of it, with no word of recording or approving"
        )
    if len(rows) > RECORDED_ROWS:
        lines.append(f"(+{len(rows) - RECORDED_ROWS} more rows)")
    lines.append(
        f"not recorded: unsure answers {hedged}; refused {refused}; "
        f"waiting for the owner's review {waiting}"
    )
    if hedged:
        lines.append(
            "an unsure answer waits for the owner's check: say only that, naming the "
            'item ("המחיר של <שירות> ימתין לבדיקה שלכם"), never its number, never '
            '"זה", never the person the owner will check with'
        )
    return "\n".join(lines)


def aliases(count: int) -> list[str]:
    """`r1`, `r2` ... for the rows of a turn."""
    return [f"r{i}" for i in range(1, count + 1)]


__all__ = [
    "Exchange",
    "RecordedRow",
    "aliases",
    "clip",
    "extract_window",
    "fit",
    "grounding_rows",
    "open_items",
    "other_entries",
    "owner_window",
    "question_about",
    "question_words",
    "recorded_block",
    "reply_window",
    "set_aside_rows",
    "waiting_values",
]
