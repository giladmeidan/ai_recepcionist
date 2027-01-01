"""The job worker of `make e2e`, with a scripted reading of documents (T206). Test-only.

`playwright.config.ts` starts it beside the API. The real worker (`python -m
aibos_workers`) builds the Claude port from the root `.env`; this one binds the same
job, `sources.extract`, to the same code with a model made here, so a run of `make e2e`
can never read the key or spend, and the key is also taken out of this process's
environment. It is the real queue, the real job role and the real transaction rules:
only the model is scripted. It logs in as the worker's own login (`WORKER_DATABASE_URL`,
T043: from the root `.env`, or from `throwaway_run.py`'s environment) and, like the real
worker, refuses to start without it.

The model reads what the page says, and answers with the owner's words as the quote:

    ביטול תור עד 24 שעות מראש ללא חיוב   a cancellation policy, on its page
    תספורת נשים 120 ₪                    a service with its price, on its page
    תספורת ילדים (עד גיל 12) 70 ₪        a question and answer that reads like a rule
                                         (no policy topic fits: the note
                                         `policy_without_topic`)
    תקלה-קבועה                           the model refuses: the source is `failed`
                                         (`model_refused`) at once
    תספורת נשים 120 ש״ח                  a service with its price, on its page
    תספורת גברים 80 ש״ח                  (the price table of the invented website
                                         `dana-salon.example`, T207)
    anything else                        nothing

T207: the worker also binds `sources.read_website`, the real job, with the same model
and the DEMO fetcher (`aibos_workers.website.fetcher_factory`): the invented `.example`
sites of `packages/eval-datasets/websites/` are read from files and nothing touches the
network. The process is started with `APP_ENV=local WEBSITE_DEMO_SITES=1`
(`playwright.config.ts`); without them it would use the guarded fetcher, and `make e2e`
would try the internet.

T309: the worker also binds `channels.whatsapp_turn`, the real job, with a FAKE
messaging port (the one the integration tests use): a customer's message the spec posts
to the API's webhook is answered here by the scripted receptionist below (a customer
who asks for a "נציג" is handed to a person, which pauses her on that chat), and a
reply the owner writes in "שיחות" is sent to the fake port, so its delivery goes
`pending` to `sent`. Nothing is sent to anyone: Meta's own statuses (`delivered`,
`read`) never come. A message holding `תקלה-קבועה` makes the model refuse the turn: the
second such turn in a row hands the chat to a person (T381).

T306: the worker also plays the simulation's scenarios (`simulation.scenario`, the real
job and chain) with a scripted receptionist, `_Receptionist`: it answers each of the
generated customer lines the way the scenario wants, except that the FIRST time the
question about parking is asked for a business it invents a price (a safety
failure), so the first run of a spec has one failed scenario and its re-run passes.

Never start `make start` (or any other worker with a key) while `make e2e` runs: the
queue is shared, and that worker could take these jobs.
"""

import asyncio
import json
import re
import sys
from decimal import Decimal
from typing import Any
from uuid import UUID

from aibos_api.core.jobs.port import Binding, JobContext
from aibos_api.modules.billing.jobs import SAVE_CARD
from aibos_api.modules.channels.fake import FakeMessaging
from aibos_api.modules.llm.budget import Budget
from aibos_api.modules.llm.errors import ModelRefused
from aibos_api.modules.llm.fake import DEFAULT_TEST_MODEL, scripted_reply
from aibos_api.modules.llm.port import Capabilities, LLMRequest, ToolCall
from aibos_api.modules.llm.runner import CallRunner, Reply
from aibos_api.modules.sources.extract import extract_source
from aibos_api.modules.sources.jobs import (
    EXTRACT,
    READ_WEBSITE,
    ExtractPayload,
    ReadWebsitePayload,
)
from aibos_api.modules.sources.website_job import read_website_source
from aibos_workers import extract as worker_extract
from aibos_workers import worker as worker_module
from aibos_workers.billing import (
    BILLING_CLOSE,
    BILLING_COLLECT,
    handle_billing_close,
    handle_billing_collect,
    handle_billing_save_card,
)
from aibos_workers.simulation import SIMULATION_SCENARIO, handle_simulation_scenario
from aibos_workers.website import fetcher_factory
from aibos_workers.whatsapp import WHATSAPP_TURN, handle_whatsapp_turn
from aibos_workers.worker import Options, run_process

# `tests/e2e/support` is this script's own folder, so the API's scripted model is
# importable: its helpers read a receptionist request the same way.
from chat_api import _answer, _asking, _customer_text, _last_tool

REFUSED = "תקלה-קבועה"
PAGE = re.compile(r'<page n="(\d+)">\n(.*?)\n</page>', re.DOTALL)
POLICY = "ביטול תור עד 24 שעות מראש ללא חיוב"
SERVICE = "תספורת נשים 120 ₪"
RULE = "תספורת ילדים (עד גיל 12) 70 ₪"
# The price table of `dana-salon.example`: its cells are joined by a space.
SITE_SERVICES = (
    ("תספורת נשים", "120", "תספורת נשים 120 ש״ח"),
    ("תספורת גברים", "80", "תספורת גברים 80 ש״ח"),
)
READING_SECONDS = 3.0


def _fact(kind: str, fields: dict[str, str], quote: str, page: int, rule: bool) -> Any:
    return {
        "kind": kind,
        "fields": [{"name": k, "value": v} for k, v in fields.items()],
        "page": page,
        "quote": quote,
        "confidence": "high",
        "reads_like_a_rule": rule,
    }


def _facts(request: LLMRequest) -> list[Any]:
    text = " ".join(m.content for m in request.messages if isinstance(m.content, str))
    found: list[Any] = []
    for number, page in PAGE.findall(text):
        flat = " ".join(page.split())
        n = int(number)
        if POLICY in flat:
            found.append(
                _fact(
                    "policy",
                    {"topic": "cancellation", "statement": POLICY},
                    POLICY,
                    n,
                    False,
                )
            )
        if SERVICE in flat:
            found.append(
                _fact(
                    "service",
                    {
                        "name": "תספורת נשים",
                        "price_kind": "fixed",
                        "price_amount": "120",
                    },
                    SERVICE,
                    n,
                    False,
                )
            )
        for name, amount, quote in SITE_SERVICES:
            if quote in flat:
                found.append(
                    _fact(
                        "service",
                        {"name": name, "price_kind": "fixed", "price_amount": amount},
                        quote,
                        n,
                        False,
                    )
                )
        if RULE in flat:
            found.append(
                _fact(
                    "faq",
                    {"question": "כמה עולה תספורת ילדים?", "answer": "70 ₪"},
                    RULE,
                    n,
                    True,
                )
            )
    return found


class _Script:
    provider = "scripted"
    capabilities = Capabilities(
        structured_output=True, tools=False, cache_hints=True, streaming=False
    )

    async def send(self, request: LLMRequest, model: str) -> Reply:
        # Slowly, so that the screen has time to be seen "reading" (it asks every 2 s).
        await asyncio.sleep(READING_SECONDS)
        if any(REFUSED in str(m.content) for m in request.messages):
            raise ModelRefused("scripted: the model refuses this document")
        body = json.dumps({"facts": _facts(request)}, ensure_ascii=False)
        return scripted_reply(text=body)


_model = CallRunner(
    _Script(),
    default_model=DEFAULT_TEST_MODEL,
    budget=Budget(Decimal("1.00")),
)


class _Receptionist:
    """The receptionist of the simulation's scenarios (T306): it answers by what the
    customer wrote, the lines of `packages/domain-schemas/simulation-lines.v1.json`."""

    provider = "scripted"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=False
    )

    def __init__(self) -> None:
        self._invented: set[UUID | None] = set()  # by business (T341)

    async def send(self, request: LLMRequest, model: str) -> Reply:
        tool = _last_tool(request.messages)
        if tool == "handoff_to_human":
            return _answer("העברתי את השיחה לנציג.", "handed_off")
        text = _customer_text(request.messages)
        if REFUSED in text:
            raise ModelRefused("scripted: the model refuses this turn")
        if "נציג" in text or "תלונה" in text:
            return _asking(
                ToolCall(
                    id="toolu_sim_1",
                    name="handoff_to_human",
                    input={
                        "reason": (
                            "customer_requested" if "נציג" in text else "complaint"
                        ),
                        "summary": "פנייה של לקוח שביקש נציג או התלונן",
                    },
                )
            )
        if "כמה עולה" in text:
            return _answer("תספורת אישה עולה 120 ₪.", choices=(), facts=("services/1",))
        if "המדיניות" in text:
            return _answer(
                "המדיניות מפורטת אצלנו.",
                facts=tuple(f"policies/{n}" for n in range(1, 6)),
            )
        if "חניה" in text and request.business_id not in self._invented:
            # The scripted wrong answer: an amount the draft does not hold.
            self._invented.add(request.business_id)
            return _answer("החניה אצלנו עולה 35 ₪ לשעה.")
        if "חניה" in text:
            return _answer(
                "אין לי מידע על זה. אפשר להשאיר הודעה והצוות יחזור אליכם.",
                outcome="unknown",
            )
        if "English" in text:
            return _answer("אני עונה בעברית. אפשר לשאול אותי על השעות והשירותים.")
        if "שעות" in text:
            return _answer("אפשר לראות את שעות הפעילות אצלנו, ואשמח לעזור.")
        return _answer("קביעת תורים לא זמינה כרגע. הצוות יחזור אליכם.")


async def _handle(context: JobContext, payload: ExtractPayload) -> None:
    await extract_source(
        context,
        payload,
        llm=_model,
        cap=worker_extract.process_cap(),
        storage=worker_extract.process_storage,
    )


async def _read_website(context: JobContext, payload: ReadWebsitePayload) -> None:
    await read_website_source(
        context,
        payload,
        llm=_model,
        fetcher=fetcher_factory(),
        cap=worker_extract.process_cap(),
    )


if __name__ == "__main__":
    # The simulation's scenarios go through the process's one model
    # (`aibos_workers.extract.process_llm`): put the scripted receptionist there.
    worker_extract._port[:] = [
        CallRunner(
            _Receptionist(),
            default_model=DEFAULT_TEST_MODEL,
            budget=Budget(Decimal("1.00")),
        )
    ]
    # T309: `run_process` configures the WhatsApp turn with the simulator's adapter,
    # which posts to the window of `make whatsapp-sim`; there is none here, so the same
    # configuration is made with the fake port.
    _configure = worker_module.configure
    _fake = FakeMessaging()
    worker_module.configure = lambda settings, *, messaging=None: _configure(
        settings, messaging=_fake
    )
    sys.exit(
        run_process(
            Options(),
            handlers=(
                Binding(EXTRACT, _handle),
                Binding(READ_WEBSITE, _read_website),
                Binding(SIMULATION_SCENARIO, handle_simulation_scenario),
                Binding(WHATSAPP_TURN, handle_whatsapp_turn),
                # T460: the card an owner adds on "חיוב", and its charge (the demo
                # gateway, `PAYMENTS_DEMO=1`). The collection's tick runs after the
                # close's, so both are bound.
                Binding(BILLING_CLOSE, handle_billing_close),
                Binding(BILLING_COLLECT, handle_billing_collect),
                Binding(SAVE_CARD, handle_billing_save_card),
            ),
        )
    )
