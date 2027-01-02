"""The API of `make e2e`, with a scripted model (T105 step 4). Test-only.

`playwright.config.ts` starts the API as
`uvicorn --app-dir tests/e2e/support --factory chat_api:build_app`, not as
`aibos_api.app:create_app`. The real factory, called with no arguments, builds the
Claude port from the root `.env` (T105 decision 11); this one hands `create_app` its
settings and a model made here, so the app never builds that port and nothing in this
module reads a key. A run of `make e2e` can therefore never spend.

The model answers by what the customer wrote (a few words each answer listens for),
the way the e2e spec asks. It streams the reply in small pieces with a short pause, so
a browser can see the text grow, and it goes through the same `CallRunner` as the real
port (budget, cost, the `llm_calls` row). One text fails the first time a business sends
it, so the spec can press "try again":

    price (מחיר, price) a service's price, with its fact (`services/1`), two choices
    slow (המתנה)       a long answer, streamed for seconds: a test can reload or use
                       a second tab in the middle of a turn
    message (הודעה)    `take_message` with the phone found in the text, then the answer
    person (נציג)      `handoff_to_human`, then the answer
    hair extensions    does not know (`unknown`), offers a message
    failure (תקלה)     overloaded the first time the same text is sent, then an answer
                       (here and below: per business)
    anything else      a short greeting with two choices

Booking (T301), in a salon whose published version has booking on, over an empty
in-memory calendar of its own (`FakeCalendar`); times are the real tomorrow and on:

    "לקבוע תור"        `check_availability` from tomorrow, then the first three times as
                       choices ("DD.MM HH:MM")
    a choice           asks for a name and a phone
    "קוראים לי"        reads back the booking, its time included (the code's guard
                       needs it), and asks for the yes (two choices)
    "כן, לקבוע"        `create_booking` with the first time offered, then `booked`
    "אין זמן"          `capture_lead`, then `lead_captured`

Without the booking tools in the request (a salon that never turned booking on) the
words "לקבוע תור" get the default greeting: she offers nothing she cannot do.

The setup agent's two calls (T203 step 4) are scripted too, by their `purpose`. The
extraction listens for what the setup spec says, each with the owner's words as its
quote, so the owner's path records them:

    אין לנו אתר          a none of the website, and "no website or price list"
    בחולון               the city
    תספורת נשים <price>  a service with its price
    תקלה                 overloaded the first time the same text is sent
    בערב פסח             a one-off day with no date: the agent asks which (T364)
    14.2.2030 .. a עד b  that day's hours, a special day
    anything else        nothing

The v2 reply (T233, `interview-reply-v7` since T237, same purpose `interview_ask`; the
API of the `chromium-v2` project has `SETUP_AGENT_V2=1`) is told from v1's question by
its prompt version, and listens to the owner's words, the extraction being the one
above (its v9 output adds `like_days`, empty, and `set_aside`, empty unless the owner
says "לא רוצה לתת אימייל", T235 Q4):

    תודה              no question (`asks: none`), no record word, no `?`
    בחולון            names the row it was told was written, then the first question
    בדיקת סירוב       a true sentence, then "נרשם גם פן 80" with no such row (code
                      refuses it: `ungrounded`), then the question
    לא רוצה לתת אימייל  names the set-aside row ("לא נשאל על אימייל"), then the question
    a <confirm_target>  (a waiting suggestion code may offer, T235) offers it: a short
                      lead-in, `confirms` its alias, `asks: none`; code adds its line
    נחזור לחלק אחר     (T237) asks the first candidate marked "(another part", the
                      question a message that leads to an earlier part gets
    chapter_end       (T237, the request's `<system_note>`) answers and asks nothing:
                      names the row when `<recorded>` lists one, else one plain
                      sentence; no `?`, `asks: none`
    anything else     the first candidate's question

An owner text with "לאט" (T224) makes the question's first piece wait 3 seconds, after
the answer is recorded, so a test can see the thinking stages and reload in the middle
of the turn.

The question is about the first candidate, in a few words, one question, the owner in
the plural.

The setup agent's suggestion of how the receptionist speaks (T211,
`preferences_suggest`) is scripted from the owner's interview messages. Always: a
friendly tone, short replies, a greeting that says she is digital. English when a
message says "דוברי אנגלית"; the handoff when one says "תלונות תעבירו אליי"; each with
that text as its quote. Never a word about topics, so code adds its fixed default
("הצעה רגילה"). Only the fields `<wanted>` lists.

With a description (T227: the text is inside `<owner_description>` and the interview is
not read) it listens to the description instead, each with those words as the quote, and
may answer for a field the Brain holds (`<held>` lists its name):

    נעימה              the tone "נעימה ומקצועית"
    בקצרה              short replies
    מתלונן             the handoff "כשלקוח מתלונן" (quote "אם לקוח מתלונן")
    דוברי אנגלית       English too
    המתנה              the answer comes after four seconds (the screen stays usable)
    תקלה               overloaded the first time the same description is sent (502)
    anything else      nothing, but the greeting is never invented

The draft of our diary (T351, `diary_notes_read`) is scripted from each person's own
specialties and notes, numbered as the request numbers them:

    ב׳, ד׳ ו-ה׳       Monday, Wednesday and Thursday, with no times
    א׳ עד ג׳          Sunday to Tuesday, 10:00 to 16:00
    תספורות           the treatments whose name has "תספורת"
    צבע               the treatments whose name has "צבע"
    N שעות            (in the policy) cancelling until N hours before
    anything else     nothing

The gift's suggested terms (T373, `diary_gift_terms`): the first call of a business is
overloaded, so a spec sees "did not suggest this time"; after it, 4 visits, a small
gift the code's checks pass.

The uploaded documents (T206, T378): the file storage is `make up`'s own server, with
the API's key pair from the root `.env` (the browser puts a file straight there), and
the queue is the real one; `e2e_worker.py` is the worker, with the worker's pair, a
scripted reading of documents and (T306) a scripted receptionist for the simulation's
scenarios; the API's queue knows `simulation.scenario` so that a run can be started.

T360: `POST /__e2e/fail-once?path=...[&filter=...]` makes the next GET of that path
(with that `filter`) answer 503, once, so a spec can break one read of a redraw.

T354: `POST /__e2e/google` sets the fake Google's one calendar for the spec of the
switch, which every connected business of the run shares: `events` takes the place of
all that is there, `edit` is the owner changing one of them, `fail` and `slow` are about
the next calls of an operation. `GET` answers what stands in it.
"""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from aibos_api.app import create_app
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import load_settings
from aibos_api.core.storage_s3 import s3_storage
from aibos_api.core.storage_settings import load_upload_storage_settings
from aibos_api.modules.billing.jobs import CARD_JOBS
from aibos_api.modules.channels.jobs import CHANNEL_JOBS
from aibos_api.modules.integrations.calendars import CalendarDirectory
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.integrations.fake_google import FakeEvent, FakeGoogle
from aibos_api.modules.llm.budget import Budget
from aibos_api.modules.llm.errors import ProviderOverloaded
from aibos_api.modules.llm.fake import DEFAULT_TEST_MODEL, scripted_reply
from aibos_api.modules.llm.port import (
    Capabilities,
    LLMRequest,
    Message,
    ToolCall,
    ToolResultBlock,
    ToolUseBlock,
)
from aibos_api.modules.llm.runner import CallRunner, Reply, StreamSink
from aibos_api.modules.simulation.jobs import SIMULATION_JOBS
from aibos_api.modules.sources.jobs import SOURCE_JOBS
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

PIECE_CHARS = 6
PIECE_SECONDS = 0.08
SLOW_PIECE_SECONDS = 0.25
PHONE = re.compile(r"0\d{1,2}[- ]?\d{3}[- ]?\d{4}")
SLOW_TEXT = "תודה על הסבלנות. התשובה הזאת מגיעה לאט, כדי שאפשר יהיה לרענן את הדף באמצע."
CUSTOMER = re.compile(r"<customer_message>\n(.*?)\n</customer_message>", re.DOTALL)
OWNER = re.compile(r"<owner_message>\n(.*?)\n</owner_message>", re.DOTALL)
MESSAGE = re.compile(r'<message n="\d+">(.*?)</message>', re.DOTALL)
DESCRIPTION = re.compile(r"<owner_description>\n(.*?)\n</owner_description>", re.DOTALL)
HELD = re.compile(r"<held>\n(.*?)\n</held>", re.DOTALL)
PAUSE_SECONDS = 4
# T351: the draft's request, and what its scripted reading listens for.
TREATMENT = re.compile(r'<treatment n="(\d+)">(.*?)</treatment>')
PERSON = re.compile(r'<person n="(\d+)">\n(.*?)\n</person>', re.DOTALL)
PERSON_TEXT = re.compile(r"<(specialties|notes)>(.*?)</\1>", re.DOTALL)
POLICY = re.compile(r"<cancellation_policy>\n(.*?)\n</cancellation_policy>", re.DOTALL)
HOURS_BEFORE = re.compile(r"(\d+) שעות")
DRAFT_DAYS = (
    ("ב׳, ד׳ ו-ה׳", (1, 3, 4), None, None),
    ("א׳ עד ג׳", (0, 1, 2), "10:00", "16:00"),
)
DRAFT_TREATMENTS = (("תספורות", "תספורת"), ("צבע", "צבע"))
ASK_WAIT_SECONDS = 3
WANTED = re.compile(r"<wanted>\n(.*?)\n</wanted>", re.DOTALL)
# T237: an owner text that leads the scripted reply to a question of another part
CROSS_PART = "נחזור לחלק אחר"
CONFIRM_TARGET = re.compile(r'<confirm_target alias="(p\d+)">')
CANDIDATE = re.compile(r"^- ([a-z_]+\.[a-z_]+): (.*)$", re.MULTILINE)
PANEL_OF = re.compile(r"; panel: (\w+)(.*)$")
# A message that asks for a button: the scripted model adds these two as extras to
# the payment panel (the second is an action word that code must drop).
BUTTON_EXTRAS = ["צ׳קים", "פרסם עכשיו"]
SERVICE_PRICE = re.compile(r"תספורת נשים (\d+)")
SERVICE_ID = re.compile(r"id: ([0-9a-f-]{36}) \| ")
CHOSEN_TIME = re.compile(r"\d\d\.\d\d \d\d:\d\d")
QUESTIONS = {
    "location.city": "באיזו עיר נמצא העסק?",
    "location.phone": "מה מספר הטלפון של העסק?",
    "location.street": "מה הכתובת של העסק?",
}


def _answer(
    text: str,
    outcome: str = "answered",
    choices: tuple[str, ...] = (),
    facts: tuple[str, ...] = (),
) -> Reply:
    body = {
        "outcome": outcome,
        "text": text,
        "choices": list(choices),
        "facts": list(facts),
    }
    return scripted_reply(text=json.dumps(body, ensure_ascii=False))


def _asking(call: ToolCall) -> Reply:
    return scripted_reply(tool_calls=(call,), stop_reason="tool_use")


def _customer_text(messages: tuple[Message, ...]) -> str:
    for message in reversed(messages):
        if message.role == "user" and isinstance(message.content, str):
            found = CUSTOMER.search(message.content)
            if found:
                return found.group(1).replace("&lt;", "<")
    return ""


def _last_tool(messages: tuple[Message, ...]) -> str | None:
    for message in reversed(messages):
        if message.role == "assistant" and not isinstance(message.content, str):
            for block in message.content:
                if isinstance(block, ToolUseBlock):
                    return block.name
        if message.role == "user" and isinstance(message.content, str):
            return None  # the customer's own message: no tool ran since
    return None


def _tool_result(messages: tuple[Message, ...]) -> dict[str, Any]:
    """The newest tool result of this turn, as the tool gave it (a JSON object)."""
    for message in reversed(messages):
        if message.role == "user" and not isinstance(message.content, str):
            for block in message.content:
                if isinstance(block, ToolResultBlock):
                    found = json.loads(block.content)
                    return found if isinstance(found, dict) else {}
    return {}


def _service_id(request: LLMRequest) -> str:
    for block in request.system:
        found = SERVICE_ID.search(block.text)
        if found:
            return found.group(1)
    return ""


def _owner_text(request: LLMRequest) -> str:
    for message in request.messages:
        if isinstance(message.content, str):
            found = OWNER.search(message.content)
            if found:
                return found.group(1).replace("&lt;", "<")
    return ""


def _fact(kind: str, quote: str, **fields: str) -> dict[str, object]:
    return {
        "kind": kind,
        "fields": [{"name": k, "value": v} for k, v in fields.items()],
        "quote": quote,
        "hedged": False,
    }


def _one_offs(text: str) -> list[dict[str, object]]:
    """T364: "בערב פסח" is a one-off day with no date; "14.2.2030 .. <a> עד <b>" has
    its date and hours."""
    day: dict[str, object] = {
        "on_date": None,
        "is_closed": False,
        "opens_at": None,
        "closes_at": None,
        "break_starts_at": None,
        "break_ends_at": None,
        "quote": text,
        "hedged": False,
    }
    if "בערב פסח" in text:
        return [day]
    dated = re.search(r"14\.2\.2030.* ([0-9:]+) עד ([0-9:]+)", text)
    if dated is None:
        return []
    opens, closes = dated.groups()
    return [{**day, "on_date": "02-14", "opens_at": opens, "closes_at": closes}]


def _after_publishing(text: str) -> list[dict[str, object]]:
    """T370: a day's new hours, the same from next month, and a price she is not sure
    of."""
    facts: list[dict[str, object]] = []
    day = re.search(r"(?:מעכשיו|מהחודש הבא) בשישי 9-12", text)
    if day is not None:
        hours = _fact(
            "hours",
            day.group(0),
            weekday="friday",
            is_closed="false",
            opens_at="09:00",
            closes_at="12:00",
        )
        facts.append(hours)
    unsure = re.search(r"פן נראה לי (\d+)", text)
    if unsure is not None:
        price = _fact(
            "service",
            unsure.group(0),
            name="פן",
            price_kind="fixed",
            price_amount=unsure.group(1),
        )
        facts.append({**price, "hedged": True})
    return facts


def _extraction(text: str, *, v9: bool = False) -> Reply:
    facts: list[dict[str, object]] = []
    nones: list[dict[str, object]] = []
    if "אין לנו אתר" in text:
        nones.append(
            {
                "kind": "location",
                "field": "website",
                "entry_name": None,
                "quote": "אין לנו אתר",
                "hedged": False,
            }
        )
    if "בחולון" in text:
        facts.append(_fact("location", "חולון", city="חולון"))
    price = SERVICE_PRICE.search(text)
    if price:
        facts.append(
            _fact(
                "service",
                price.group(0),
                name="תספורת נשים",
                price_kind="fixed",
                price_amount=price.group(1),
            )
        )
    facts += _after_publishing(text)
    body: dict[str, object] = {"facts": facts, "nones": nones}
    if v9:  # `interview-extract-v9` also returns what the owner sets aside (T234)
        body["like_days"] = []  # ... and the days said to be like another (T236)
        body["set_aside"] = (
            [
                {
                    "requirement": "location.email",
                    "quote": "לא רוצה לתת אימייל",
                    "why": "declined",
                }
            ]
            if "לא רוצה לתת אימייל" in text
            else []
        )
    else:  # `interview-extract-v10`: the one-off days and the extra charges (T364)
        body["dates"], body["extras"] = _one_offs(text), []
    return scripted_reply(text=json.dumps(body, ensure_ascii=False))


GIFT_TERMS = {"visits": 4, "gift": "טיפוח קצר לזקן"}


def _description_of(request: LLMRequest) -> str | None:
    content = next(
        (m.content for m in request.messages if isinstance(m.content, str)), ""
    )
    found = DESCRIPTION.search(content)
    return found.group(1) if found else None


def _preferences(request: LLMRequest) -> Reply:
    content = next(
        (m.content for m in request.messages if isinstance(m.content, str)), ""
    )
    found = WANTED.search(content)
    wanted = set((found.group(1) if found else "").split(", "))
    kept = HELD.search(content)
    held = set((kept.group(1) if kept else "").split(", "))
    described = DESCRIPTION.search(content)
    owner = "\n".join(MESSAGE.findall(content)).replace("&lt;", "<")
    body: dict[str, object] = dict.fromkeys(
        (
            "tone",
            "tone_quote",
            "reply_length",
            "reply_length_quote",
            "greeting",
            "greeting_quote",
            "languages",
            "languages_quote",
            "topics_to_avoid",
            "topics_quote",
            "handoff_rules",
            "handoff_quote",
        )
    )
    if described:
        # Her description alone: a held field only for words of hers.
        text = described.group(1).replace("&lt;", "<").replace("&amp;", "&")
        allowed = wanted | held
        if "tone" in allowed and "נעימה ומקצועית" in text:
            body["tone"], body["tone_quote"] = "נעימה ומקצועית", "נעימה ומקצועית"
        if "reply_length" in allowed and "בקצרה" in text:
            body["reply_length"], body["reply_length_quote"] = "short", "בקצרה"
        if "handoff_rules" in allowed and "אם לקוח מתלונן" in text:
            body["handoff_rules"] = "כשלקוח מתלונן"
            body["handoff_quote"] = "אם לקוח מתלונן"
        if "languages" in allowed and "דוברי אנגלית" in text:
            body["languages"] = ["he", "en"]
            body["languages_quote"] = "דוברי אנגלית"
        return scripted_reply(text=json.dumps(body, ensure_ascii=False))
    if "tone" in wanted:
        body["tone"] = "חם וידידותי"
    if "reply_length" in wanted:
        body["reply_length"] = "short"
    if "greeting" in wanted:
        body["greeting"] = "שלום, כאן המזכירה הדיגיטלית של הסלון. איך אפשר לעזור?"
    if "languages" in wanted and "דוברי אנגלית" in owner:
        body["languages"] = ["he", "en"]
        body["languages_quote"] = "דוברי אנגלית"
    if "handoff_rules" in wanted and "תלונות תעבירו אליי" in owner:
        body["handoff_rules"] = "תלונות, ובקשה לדבר עם הבעלים"
        body["handoff_quote"] = "תלונות תעבירו אליי"
    return scripted_reply(text=json.dumps(body, ensure_ascii=False))


def _request_text(request: LLMRequest) -> str:
    return "\n".join(m.content for m in request.messages if isinstance(m.content, str))


def _first_candidate(
    request: LLMRequest, *, another_part: bool = False
) -> re.Match[str] | None:
    """The first line of `<candidates>`; with `another_part`, the first one marked
    "(another part" (reply-v7, with or without ", just spoken of")."""
    content = next(
        (m.content for m in request.messages if isinstance(m.content, str)), ""
    )
    block = content.split("<candidates>", 1)[-1].split("</candidates>", 1)[0]
    for line in CANDIDATE.finditer(block):
        if not another_part or "(another part" in line.group(2):
            return line
    return None


def _reply_v2(request: LLMRequest) -> Reply:
    """The v2 reply (`interview-reply-v7`): its fields are `asks`, `acknowledges`,
    `confirms` (the alias of a `<confirm_target>` when the request lists one),
    `panel`, `text`. A text with no question has no `?` and no record word (the code
    refuses both); one that names a row says it only when `<recorded>` lists a row."""
    owner = _owner_text(request)
    found = _first_candidate(request)
    if CROSS_PART in owner:
        found = _first_candidate(request, another_part=True) or found
    asks = found.group(1) if found else "none"
    question = QUESTIONS.get(asks, "מה עוד כדאי לדעת על העסק?")
    acknowledges: list[str] = []
    confirms: str | None = None
    text_of_request = _request_text(request)
    target = CONFIRM_TARGET.search(text_of_request)
    if "<system_note>\nchapter_end" in text_of_request:
        # T237: this part has nothing left to ask; answer, ask nothing
        asks = "none"
        if "r1 (" in text_of_request:
            acknowledges = ["r1"]
            text = "נרשם: העיר חולון."
        else:
            text = "זה כל מה שצריך בחלק הזה."
    elif "תודה" in owner:
        asks, text = "none", "בבקשה, ממשיכים כשתרצו."
    elif "בדיקת סירוב" in owner:
        text = f"תודה על התשובה. נרשם גם פן 80. {question}"
    elif "בחולון" in owner:
        acknowledges = ["r1"]
        text = f"נרשם: העיר חולון. {question}"
    elif "לא רוצה לתת אימייל" in owner:
        acknowledges = ["r1"]
        text = f"בסדר, לא נשאל על אימייל. {question}"
    elif target is not None:
        # code writes the line; the model gives a lead-in, no question, no number
        asks, confirms = "none", target.group(1)
        text = "יש עוד פרט שמחכה לאישור שלכם:"
    else:
        text = question
    return scripted_reply(
        text=json.dumps(
            {
                "asks": asks,
                "acknowledges": acknowledges,
                "confirms": confirms,
                "panel": None,
                "text": text,
            },
            ensure_ascii=False,
        )
    )


def _question(request: LLMRequest) -> Reply:
    if request.prompt_version == "interview-reply-v7":
        return _reply_v2(request)
    found = _first_candidate(request)
    asks = found.group(1) if found else "none"
    text = QUESTIONS.get(asks, "מה עוד כדאי לדעת על העסק?")
    if asks == "none":
        text = "אין לי עוד שאלות בשלב הזה."
    return scripted_reply(
        text=json.dumps(
            {"asks": asks, "text": text, "panel": _panel(found, request)},
            ensure_ascii=False,
        )
    )


def _panel(
    candidate: re.Match[str] | None, request: LLMRequest
) -> dict[str, Any] | None:
    """The first candidate's panel as its line says (rule 9: its kind, no extras);
    "כפתור" in the owner's message asks for a button, and a line that allows extras
    gets `BUTTON_EXTRAS` (the injection case)."""
    found = None if candidate is None else PANEL_OF.search(candidate.group(2))
    if found is None:
        return None
    extras = (
        BUTTON_EXTRAS
        if "extras allowed" in found.group(2) and "כפתור" in _owner_text(request)
        else []
    )
    return {"kind": found.group(1), "extra_options": extras}


def _draft_notes(request: LLMRequest) -> Reply:
    content = next(
        (m.content for m in request.messages if isinstance(m.content, str)), ""
    )
    treatments = [(int(n), name) for n, name in TREATMENT.findall(content)]
    people: list[dict[str, object]] = []
    for number, body in PERSON.findall(content):
        hours: dict[str, object] | None = None
        services: dict[str, object] | None = None
        for _tag, text in PERSON_TEXT.findall(body):
            for said, days, starts, ends in DRAFT_DAYS:
                if said in text:
                    shifts = [
                        {
                            "weekday": day,
                            "starts_at": starts,
                            "ends_at": ends,
                            "part_of_day": False,
                        }
                        for day in days
                    ]
                    hours = {"words": text, "days": shifts}
            for said, part in DRAFT_TREATMENTS:
                chosen = [n for n, name in treatments if part in name]
                if said in text and chosen:
                    services = {"words": text, "treatments": chosen}
        people.append({"employee": int(number), "hours": hours, "services": services})
    policy = POLICY.search(content)
    limit = HOURS_BEFORE.search(policy.group(1)) if policy else None
    cancel = (
        {"words": policy.group(1), "amount": int(limit.group(1)), "unit": "hours"}
        if policy and limit
        else None
    )
    found = {"people": people, "cancel": cancel}
    return scripted_reply(text=json.dumps(found, ensure_ascii=False))


class _Script:
    provider = "scripted"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=True
    )

    def __init__(self) -> None:
        # Both by business: each round of `--repeat-each` makes its own (T341).
        self._failed: set[tuple[UUID | None, str]] = set()
        self._slots: dict[UUID | None, str] = {}  # the first time last offered

    def _fail_once(self, request: LLMRequest, text: str) -> None:
        if "תקלה" in text and (request.business_id, text) not in self._failed:
            self._failed.add((request.business_id, text))
            raise ProviderOverloaded("scripted: overloaded the first time")

    def _booking(
        self, request: LLMRequest, text: str, tool: str | None
    ) -> Reply | None:
        """The booking script (T301), or None when the words are not its."""
        offered = {t.name for t in request.tools}
        if tool == "check_availability":
            result = _tool_result(request.messages)
            slots = [str(x) for x in result.get("slots", [])][:3]
            if not slots:
                return _answer("אין זמן פנוי בימים הקרובים. אפשר להשאיר פרטים.")
            self._slots[request.business_id] = slots[0]
            labels = tuple(f"{x[8:10]}.{x[5:7]} {x[11:16]}" for x in slots)
            return _answer("יש כמה זמנים פנויים. איזה מתאים?", "clarify", labels)
        if tool in ("create_booking", "capture_lead"):
            # Said only when the tool said it was done: a refusal is not a success.
            if _tool_result(request.messages).get("status") != "ok":
                return _answer("לא הצלחתי, אפשר להשאיר הודעה.")
            if tool == "create_booking":
                return _answer("התור נקבע. נתראה!", "booked")
            return _answer("רשמתי את הפרטים, והצוות יחזור אליכם.", "lead_captured")
        if "check_availability" not in offered:
            return None
        slot = self._slots.get(request.business_id, "")
        if "לקבוע תור" in text:
            tomorrow = datetime.now(ZoneInfo("Asia/Jerusalem")).date() + timedelta(
                days=1
            )
            return _asking(
                ToolCall(
                    id="toolu_e2e_3",
                    name="check_availability",
                    input={
                        "service_id": _service_id(request),
                        "from_date": tomorrow.isoformat(),
                        "to_date": (tomorrow + timedelta(days=7)).isoformat(),
                    },
                )
            )
        if CHOSEN_TIME.search(text):
            return _answer("מצוין. מה השם והטלפון שלך?", "clarify")
        if "קוראים לי" in text:
            # The time is read back as digits: the guard of `create_booking` (ADR-030)
            # refuses a booking whose time her previous reply did not name.
            return _answer(
                f"לאשר תספורת אישה, {slot[8:10]}.{slot[5:7]} "
                f"{slot[11:16]}, דנה כהן, 050-123-4567?",
                "clarify",
                ("כן, לקבוע", "לא"),
            )
        if "כן, לקבוע" in text:
            return _asking(
                ToolCall(
                    id="toolu_e2e_4",
                    name="create_booking",
                    input={
                        "service_id": _service_id(request),
                        "start": slot,
                        "name": "דנה כהן",
                        "phone": "050-123-4567",
                    },
                )
            )
        if "אין זמן" in text and "capture_lead" in offered:
            found = PHONE.search(text)
            return _asking(
                ToolCall(
                    id="toolu_e2e_5",
                    name="capture_lead",
                    input={
                        "name": "דנה כהן",
                        "phone": found.group(0) if found else None,
                        "service_id": None,
                        "note": "בקשה לחזרה, אין זמן שמתאים",
                    },
                )
            )
        return None

    def _reply(self, request: LLMRequest) -> Reply:
        if request.purpose == "interview_extract":
            owner = _owner_text(request)
            self._fail_once(request, owner)
            return _extraction(
                owner, v9=request.prompt_version == "interview-extract-v9"
            )
        if request.purpose == "interview_ask":
            return _question(request)
        if request.purpose == "diary_notes_read":
            return _draft_notes(request)
        if request.purpose == "diary_gift_terms":
            self._fail_once(request, "תקלה: הצעת מתנה")
            return scripted_reply(text=json.dumps(GIFT_TERMS, ensure_ascii=False))
        if request.purpose == "preferences_suggest":
            described = _description_of(request)
            self._fail_once(request, described or "")
            return _preferences(request)
        tool = _last_tool(request.messages)
        if tool == "take_message":
            return _answer("רשמתי את ההודעה, והצוות יחזור אליכם.", "message_taken")
        if tool == "handoff_to_human":
            return _answer("העברתי את השיחה לנציג.", "handed_off")
        text = _customer_text(request.messages)
        booking = self._booking(request, text, tool)
        if booking is not None:
            return booking
        self._fail_once(request, text)
        if "המתנה" in text:
            return _answer(SLOW_TEXT)
        if "מחיר" in text or "price" in text.lower():
            return _answer(
                "תספורת אישה עולה לפי המחירון. אפשר גם להשאיר הודעה.",
                choices=("מה שעות הפעילות?", "להשאיר הודעה"),
                facts=("services/1",),
            )
        if "הודעה" in text:
            found = PHONE.search(text)
            return _asking(
                ToolCall(
                    id="toolu_e2e_1",
                    name="take_message",
                    input={
                        "name": "דנה כהן",
                        "phone": found.group(0) if found else None,
                        "message": "לחזור אליה בנוגע לתור",
                    },
                )
            )
        if "נציג" in text:
            return _asking(
                ToolCall(
                    id="toolu_e2e_2",
                    name="handoff_to_human",
                    input={
                        "reason": "customer_requested",
                        "summary": "פנייה של לקוח: ביקשו לדבר עם נציג",
                    },
                )
            )
        if "תוספות" in text:
            return _answer(
                "אין לי מידע על תוספות שיער. אפשר להשאיר הודעה והצוות יחזור אליכם.",
                outcome="unknown",
                choices=("להשאיר הודעה",),
            )
        return _answer(
            "שלום, אני המזכירה של הסלון. במה אפשר לעזור?",
            choices=("מה המחיר של תספורת?", "להשאיר הודעה"),
        )

    async def send(self, request: LLMRequest, model: str) -> Reply:
        # A long press of "הצעה מהתיאור": the owner's screen is usable meanwhile.
        if request.purpose == "preferences_suggest" and "המתנה" in (
            _description_of(request) or ""
        ):
            await asyncio.sleep(PAUSE_SECONDS)
        return self._reply(request)

    async def stream(self, request: LLMRequest, model: str, sink: StreamSink) -> Reply:
        reply = self._reply(request)
        if request.purpose == "interview_ask" and "לאט" in _owner_text(request):
            await asyncio.sleep(ASK_WAIT_SECONDS)
        pause = SLOW_PIECE_SECONDS if SLOW_TEXT in reply.text else PIECE_SECONDS
        sink.begun()
        for start in range(0, len(reply.text), PIECE_CHARS):
            await sink.text(reply.text[start : start + PIECE_CHARS])
            await asyncio.sleep(pause)
        return reply


class _Model(CallRunner):
    def __init__(self) -> None:
        super().__init__(
            _Script(),
            default_model=DEFAULT_TEST_MODEL,
            budget=Budget(Decimal("1.00")),
        )


def build_app() -> FastAPI:
    # `load_settings()` is what the real process reads for the database and Auth; it
    # holds no model key. Given settings, `create_app` wires only what it is handed:
    # the scripted model, `make up`'s own file storage (the browser's `PUT` needs a real
    # server) and the real job queue, which `e2e_worker.py` drains with a scripted model
    # of its own (T206).
    settings = load_settings()
    # The one `create_app` would make by itself, made here so that a spec can reach it.
    google = (
        FakeGoogle(redirect_uri=settings.google_calendar_redirect_uri)
        if settings.google_calendar_fake
        else None
    )
    app = create_app(
        settings,
        google_http=None if google is None else google.client(),
        llm=_Model(),
        storage=s3_storage(load_upload_storage_settings()),
        jobs=ProcrastinateJobQueue(
            settings, (*SOURCE_JOBS, *CHANNEL_JOBS, *SIMULATION_JOBS, *CARD_JOBS)
        ),
    )
    # T303: a business with a Google connection (the fake Google, playwright.config.ts)
    # is answered by it first, as in `make start`; every other business gets an
    # in-memory calendar of its own, so no booking takes another business's time.
    app.state.calendars = CalendarDirectory(
        lambda _business: FakeCalendar(), google=app.state.google
    )
    _fail_once(app)
    if google is not None:
        _google_door(app, google)
    return app


def _fail_once(app: FastAPI) -> None:
    armed: list[tuple[str, str | None]] = []

    @app.middleware("http")
    async def fail(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        wanted = (request.url.path, request.query_params.get("filter"))
        if request.method == "GET" and wanted in armed:
            armed.remove(wanted)
            return JSONResponse({"error": {"code": "unavailable"}}, status_code=503)
        return await call_next(request)

    @app.post("/__e2e/fail-once", include_in_schema=False)
    async def arm(path: str, filter: str | None = None) -> None:
        armed.append((path, filter))


class _Event(BaseModel):
    id: str
    start: datetime
    end: datetime
    summary: str = ""
    recurrence: tuple[str, ...] = ()


class _Edit(BaseModel):
    id: str
    start: datetime | None = None
    end: datetime | None = None
    cancelled: bool = False


class _GoogleDoor(BaseModel):
    events: list[_Event] | None = None
    edit: _Edit | None = None
    # What `FakeGoogle.fail` takes: an operation, a kind and for how many calls.
    fail: tuple[str, str, int] | None = None
    # An operation and the seconds each call of it takes from now on.
    slow: tuple[str, float] | None = None


def _google_door(app: FastAPI, google: FakeGoogle) -> None:
    waits: dict[str, float] = {}

    async def before(operation: str) -> None:
        await asyncio.sleep(waits.get(operation, 0))

    google.before = before

    @app.post("/__e2e/google", include_in_schema=False)
    async def script(said: _GoogleDoor) -> None:
        if said.events is not None:
            waits.clear()
            google.events = {
                one.id: FakeEvent(
                    one.id,
                    one.start,
                    one.end,
                    one.summary,
                    "Asia/Jerusalem",
                    recurrence=one.recurrence,
                )
                for one in said.events
            }
        if said.edit is not None:
            changes = said.edit.model_dump(exclude={"id"}, exclude_defaults=True)
            google.events[said.edit.id].edit(**changes)
        if said.fail is not None:
            operation, kind, times = said.fail
            google.fail(operation, kind, times=times)
        if said.slow is not None:
            waits[said.slow[0]] = said.slow[1]

    @app.get("/__e2e/google", include_in_schema=False)
    async def standing() -> list[dict[str, str]]:
        return [
            {
                "id": one.event_id,
                "summary": one.summary,
                "start": one.start.astimezone(UTC).isoformat(),
            }
            for one in google.events.values()
            if not one.cancelled
        ]


__all__: list[str] = ["build_app"]
