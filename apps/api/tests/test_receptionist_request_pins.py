"""T386, criterion 8: a turn on our own diary, one of the second receptionist's and one
with no calendar send the same bytes as before the Google summary and the language
check. The digests were computed on commit 631b1a2, before either. What the tools
answer there is pinned by the recorded chats of `test_whatsapp_diary_cassettes.py` and
`test_receptionist_simple_cassettes.py`, which replay only a request that is the same.

A wanted change of such a turn's prompt puts its new digest here."""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from aibos_api.modules.diary.calendar_adapter import DiaryCalendar
from aibos_api.modules.integrations.calendar_port import PeopleRules
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.receptionist.models import TurnView
from aibos_api.modules.receptionist.prompt import Prompt, build_prompt
from aibos_api.modules.receptionist.simple_prompt import build_simple_prompt
from aibos_api.modules.tools import EarlierBooking, PresentAppointment

from tests.support.booking_world import HAIRCUT, document, employee

NOW = datetime(2037, 1, 11, 6, 0, tzinfo=UTC)
TEN = datetime(2037, 1, 12, 8, 0, tzinfo=UTC)
SALON = document(employees=[employee(1, "נועה", "תספורות")], greeting="שלום")
ENGLISH = "Hi, is Tuesday at 10 free?"
PEOPLE = PeopleRules(customer_picks=False, questions=("יש רגישות?",))
HISTORY = [TurnView(turn=1, customer_text="שלום", state="failed")]
EARLIER = EarlierBooking(
    booking_id=uuid.UUID(int=3),
    service_name="צבע",
    customer_name="אורית",
    start=TEN,
    booked_start=TEN,
    held=True,
)
AHEAD = PresentAppointment(
    number=1,
    booking_id=uuid.UUID(int=1),
    event_id="event00001",
    name="אורית",
    service_id=HAIRCUT,
    service="תספורת",
    start=TEN,
    end=TEN,
    person_id=uuid.UUID(int=5),
    person="נועה",
    changeable=True,
)


def never() -> Any:
    raise AssertionError("building a prompt reads no diary")


DIARY = DiaryCalendar(never, uuid.UUID(int=9), as_job=True)


def sent(prompt: Prompt) -> str:
    body = {
        "version": prompt.version,
        "system": [block.model_dump(mode="json") for block in prompt.system],
        "tools": [tool.model_dump(mode="json") for tool in prompt.tools],
        "messages": [m.model_dump(mode="json") for m in prompt.messages],
    }
    written = json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(written.encode()).hexdigest()


REQUESTS = {
    "diary": build_prompt(
        SALON, HISTORY, ENGLISH, now=NOW, calendar=DIARY, people=PEOPLE, agreed="x"
    ),
    "diary_returning": build_prompt(
        SALON, [], "כן", now=NOW, calendar=DIARY, phone_known=True, earlier=[EARLIER]
    ),
    "diary_change": build_prompt(
        SALON, [], "כן", now=NOW, calendar=DIARY, appointments=[AHEAD]
    ),
    "diary_gone": build_prompt(SALON, [], "כן", now=NOW, calendar=DIARY, gone=True),
    "no_calendar": build_prompt(SALON, HISTORY, ENGLISH, now=NOW),
    "second": build_simple_prompt(
        SALON,
        HISTORY,
        ENGLISH,
        now=NOW,
        calendar=FakeCalendar(),
        phone_known=False,
        earlier=[],
        more_earlier=False,
        appointments="<appointments>\nnone\n</appointments>",
    ),
}
BEFORE = {
    "diary": ("4e84c3846b4663a619704a8426644c75265987b092084587b27fa81434db4ac3"),
    "diary_change": (
        "c2c8d748d34b0de78d7772a904f6ae81bdb10bd8a91a20db0552f33f5aaee168"
    ),
    "diary_gone": ("2559928b9ffc44a5b82e4a84e83b2a425d77d6d1ea1441aa057f353409b284d4"),
    "diary_returning": (
        "ff11d750e7ef51f12182af319093e8ae287bc71f39fa0c45f53b3585b5d711b3"
    ),
    "no_calendar": ("706eef58afbd2f9b620abb276752779c730c8ee1a3a04272a50ee6f4013441dd"),
    "second": ("dbf2830b53397f87433652a4c87e758b66c8ef0f16600ecb8dd221ad35aa2539"),
}


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_the_request_is_as_it_was(name: str) -> None:
    assert sent(REQUESTS[name]) == BEFORE[name]
