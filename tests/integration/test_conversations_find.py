# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""Find a customer and call her (T367): the newest name she gave in "שיחות", the search
over every customer (`POST .../conversations/search`), the full number an owner or an
administrator opens (`POST .../conversations/{chat}/phone`) and the numbers she left.
The real app over HTTP on a throwaway database, as `test_conversations_inbox.py`.

The criteria are the brief's: 1 found beyond the first page, 2 no full WhatsApp number
in a list, search or chat body, 3 the phone route by role and its audit event, 4 no
number search beyond the last four and no left number for an operator or a viewer, 5
only this business and safe words, 6 blocked and pages, 7 nothing typed and no number in
a log."""

import json
import uuid
from typing import Any

import pytest

from tests.integration.test_businesses import AuthUser
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_conversations_inbox import (
    Api,
    Json,
    Seeder,
    api,  # noqa: F401
)
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    api_engine,
    chat,
    engine,
)

pytestmark = pytest.mark.anyio

TARGET_PHONE = "+972529876543"
LEFT_PHONE = "+972541112233"
ROLES = ("owner", "administrator", "operator", "viewer")
MANAGERS = ("owner", "administrator")


def named(
    s: Seeder,
    chat_id: str,
    table: str,
    name: str,
    *,
    phone: str = TARGET_PHONE,
    minutes_ago: int = 0,
) -> None:
    """A message taken, a lead or a booking of this chat, under `name`."""
    at = f"now() - interval '{minutes_ago} minutes'"
    head = f"'{s.api.business}', '{chat_id}'"
    if table == "messages_taken":
        s.sql(
            "insert into public.messages_taken (business_id, conversation_id, "
            "customer_name, phone, message, created_at) values "
            f"({head}, $n${name}$n$, '{phone}', 'תחזרו אליי', {at})"
        )
    elif table == "leads":
        s.sql(
            "insert into public.leads (business_id, conversation_id, customer_name, "
            f"phone, note, created_at) values ({head}, $n${name}$n$, '{phone}', "
            f"'רוצה צבע', {at})"
        )
    else:
        s.n += 1
        simulated = table == "simulated_booking"
        contact = (
            "null"
            if simulated
            else f"(select contact_id from public.conversations where id = '{chat_id}')"
        )
        s.sql(
            "insert into public.bookings (business_id, conversation_id, booking_key, "
            "event_id, calendar_provider, service_id, service_name, starts_at, "
            "ends_at, customer_name, phone, simulated, contact_id, created_at) values "
            f"({head}, 'fk{s.n}', 'fev{s.n}abc', 'demo', '{uuid.uuid4()}', 'תספורת', "
            "now() + interval '2 days', now() + interval '2 days 1 hour', "
            f"$n${name}$n$, '{phone}', {simulated}, {contact}, {at})"
        )


def customer(
    s: Seeder,
    phone: str | None,
    said: str = "שלום",
    *,
    minutes: float = 0,
) -> tuple[uuid.UUID, str]:
    contact = s.contact(phone)
    chat_id = s.chat(contact)
    s.turn(chat_id, 1, "answered")
    s.message_in(contact, said, minutes=minutes)
    return contact, chat_id


async def search(
    api: Api,
    query: str,
    *,
    filter_: str = "all",
    cursor: str | None = None,
    **who: Any,
) -> Json:
    body: Json = {"query": query, "filter": filter_}
    if cursor is not None:
        body["cursor"] = cursor
    answer = await api.call("POST", "/conversations/search", body, **who)
    assert answer.status_code == 200, answer.text
    page: Json = answer.json()
    return page


async def found(api: Api, query: str, **kw: Any) -> list[str]:
    """The chats a search answers, in its order."""
    return [r["conversation_id"] for r in (await search(api, query, **kw))["rows"]]


def page_size(api: Api, size: int) -> None:
    api.app.state.settings = api.app.state.settings.model_copy(
        update={"inbox_page_size": size}
    )


def full_forms(phone: str) -> list[str]:
    """The ways a full number could show in a body: E.164, without the plus, local."""
    return [phone, phone[1:], "0" + phone[4:]]


# --- the name -------------------------------------------------------------------------


async def test_a_row_and_a_chat_carry_the_newest_name_she_gave(api: Api) -> None:
    s = Seeder(api)
    contact, chat_id = customer(s, TARGET_PHONE)
    older = s.chat(contact, hours_ago=100)
    _, no_name = customer(s, "+972501110000", minutes=5)

    async def names() -> tuple[str | None, str | None]:
        page = (await api.call("GET", "/conversations")).json()
        by_chat = {r["conversation_id"]: r["customer_name"] for r in page["rows"]}
        assert by_chat[no_name] is None
        detail = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
        return by_chat[chat_id], detail["customer_name"]

    assert await names() == (None, None)
    named(s, older, "leads", "ליד ישן", minutes_ago=60)
    assert await names() == ("ליד ישן", "ליד ישן")
    named(s, older, "bookings", "הזמנה", minutes_ago=30)  # an older chat counts
    assert await names() == ("הזמנה", "הזמנה")
    named(s, chat_id, "messages_taken", "הודעה אחרונה", minutes_ago=10)
    named(s, chat_id, "leads", "ליד באמצע", minutes_ago=20)
    assert await names() == ("הודעה אחרונה", "הודעה אחרונה")

    # A simulated booking's name is never hers (a simulation chat has no contact).
    (snapshot,) = s.sql(
        f"select snapshot_id from public.conversations where id = '{chat_id}'"
    )
    (simulation,) = s.sql(
        "insert into public.conversations (business_id, snapshot_id, channel) values "
        f"('{api.business}', '{snapshot}', 'simulation') returning id"
    )
    named(s, simulation, "simulated_booking", "סימולציה")
    assert await names() == ("הודעה אחרונה", "הודעה אחרונה")
    assert await found(api, "סימולציה") == []
    # Every name she gave finds her, not only the newest.
    assert await found(api, "ליד ישן") == [chat_id]
    assert await found(api, "הזמ") == [chat_id]


# --- criterion 1 and 6: beyond the first page, blocked, pages -------------------------


async def test_a_customer_beyond_the_first_page_is_found_by_name_and_number(
    api: Api,
) -> None:
    page_size(api, 10)
    s = Seeder(api)
    for i in range(23):
        customer(s, f"+97250000{i:04d}", f"הודעה {i}", minutes=i)
    _, hers = customer(s, TARGET_PHONE, "יש תור ביום חמישי?\n\nתודה", minutes=500)
    named(s, hers, "leads", "Noa Levi")

    first = (await api.call("GET", "/conversations")).json()
    assert hers not in [r["conversation_id"] for r in first["rows"]]
    assert first["next_cursor"]

    for query in (
        "a lev",  # part of a name, case-insensitive
        "NOA",
        "  Noa  ",  # trimmed
        "ביום חמישי",  # words of her last message
        "חמישי? תודה",  # whitespace as the row shows it
        "6543",  # the last four
        "654",
        "052-987-6543",
        "052 987 6543",
        "(052) 987-6543",
        "+972 52-987-6543",
        "+972529876543",
        "972529876543",
        "529876",  # any run of her digits
        "\u202a+972\u00a052-987-6543\u202c",  # pasted
    ):
        page = await search(api, query)
        assert [r["conversation_id"] for r in page["rows"]] == [hers], query
        assert page["next_cursor"] is None
        assert page["totals"] == first["totals"], "the totals stay the unfiltered ones"
    (row,) = (await search(api, "6543"))["rows"]
    assert row["customer_name"] == "Noa Levi" and row["phone_last4"] == "6543"
    assert await found(api, "אין כזה דבר") == []
    # A word with digits is words, not a number.
    assert await found(api, "a 6543") == []


async def test_the_words_of_her_last_message_are_found_in_any_case(api: Api) -> None:
    s = Seeder(api)
    _, hers = customer(s, TARGET_PHONE, "Hello THERE, any Time today?")

    for query in ("there", "HELLO", "hello THeRe", "any time"):
        assert await found(api, query) == [hers], query


async def test_a_number_she_left_finds_her(api: Api) -> None:
    s = Seeder(api)
    _, by_message = customer(s, None)
    named(s, by_message, "messages_taken", "רוני", phone=LEFT_PHONE)
    _, by_lead = customer(s, TARGET_PHONE)
    named(s, by_lead, "leads", "דנה", phone="+972533334444")

    assert await found(api, "054-111-2233") == [by_message]
    assert await found(api, "2233") == [by_message]
    assert await found(api, "+972 53 333 4444") == [by_lead]
    api.role("operator")
    assert await found(api, "2233") == [by_message]  # the last four, as she sees them
    assert await found(api, "4444") == [by_lead]
    assert await found(api, "11122") == []


async def test_a_blocked_customer_is_found_under_blocked_only(api: Api) -> None:
    s = Seeder(api)
    _, hers = customer(s, TARGET_PHONE)
    named(s, hers, "leads", "Noa")
    assert (
        await api.call("POST", f"/conversations/{hers}/block", {})
    ).status_code == 200

    for other in ("all", "paused", "unanswered"):
        assert await found(api, "Noa", filter_=other) == [], other
        assert await found(api, "6543", filter_=other) == [], other
    assert await found(api, "Noa", filter_="blocked") == [hers]
    assert await found(api, "0529876543", filter_="blocked") == [hers]


async def test_pages_of_a_search_have_no_repeat_and_no_gap_in_the_lists_order(
    api: Api,
) -> None:
    page_size(api, 10)
    s = Seeder(api)
    wanted: list[str] = []
    for i in range(30):
        _, chat_id = customer(
            s, f"+97250000{i:04d}", "תור" if i % 5 else "אחר", minutes=i
        )
        if i % 5:
            wanted.append(chat_id)  # newest first
        if i == 27:
            s.handoff(chat_id)  # she waits: first, however old her message is

    seen: list[str] = []
    cursor: str | None = None
    sizes: list[int] = []
    while True:
        page = await search(api, "תור", cursor=cursor)
        seen += [r["conversation_id"] for r in page["rows"]]
        sizes.append(len(page["rows"]))
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert sizes == [10, 10, 4]
    assert len(seen) == len(set(seen)) == 24
    listed: list[str] = []
    cursor = None
    while True:
        query = "" if cursor is None else f"?cursor={cursor}"
        page = (await api.call("GET", f"/conversations{query}")).json()
        listed += [r["conversation_id"] for r in page["rows"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == [c for c in listed if c in set(wanted)]
    assert await found(api, "תור", filter_="paused") == seen[:1]


# --- criterion 2 and 4: numbers by role -----------------------------------------------


async def test_no_body_holds_a_full_whatsapp_number_and_left_numbers_are_by_role(
    api: Api,
) -> None:
    s = Seeder(api)
    _, hers = customer(s, TARGET_PHONE)
    # On WhatsApp the tools store her own number; another one is one she typed.
    named(s, hers, "messages_taken", "Noa", phone=TARGET_PHONE)
    named(s, hers, "leads", "Noa", phone=LEFT_PHONE)
    named(s, hers, "bookings", "Noa", phone=TARGET_PHONE)

    for role in ROLES:
        api.role(role)
        manager = role in MANAGERS
        answers = [
            await api.call("GET", "/conversations"),
            await api.call("POST", "/conversations/search", {"query": "Noa"}),
            await api.call("POST", "/conversations/search", {"query": "6543"}),
            await api.call("GET", f"/conversations/{hers}/inbox"),
        ]
        for answer in answers:
            assert answer.status_code == 200, answer.text
            for form in full_forms(TARGET_PHONE):
                assert form not in answer.text, (role, form)
        detail = answers[-1].json()
        (taken,), (lead,) = detail["messages_taken"], detail["leads"]
        assert (taken["phone_last4"], lead["phone_last4"]) == ("6543", "2233")
        assert taken["phone"] is None  # her WhatsApp number: the phone route opens it
        assert lead["phone"] == (LEFT_PHONE if manager else None), role
        if not manager:
            for answer in answers:
                for form in full_forms(LEFT_PHONE):
                    assert form not in answer.text, (role, form)


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_a_short_run_outside_the_last_four_finds_nobody_for_an_operator_or_viewer(
    api: Api, role: str
) -> None:
    # Four digits or fewer are asked of the last four ONLY: were they looked for
    # anywhere, overlapping searches would rebuild the whole number.
    s = Seeder(api)
    _, hers = customer(s, TARGET_PHONE)  # ...6543
    named(s, hers, "leads", "Noa", phone=LEFT_PHONE)  # ...2233
    api.role(role)

    for query in (
        "972",  # the start, of both numbers
        "9725",
        "97",
        "5298",
        "9876",
        "987",
        "876",
        "29",
        "052",
        "5411",
        "1112",
        "9",
        "8",
    ):
        assert await found(api, query) == [], query
    # Her own, and the left one's, last four still find her.
    assert await found(api, "543") == [hers]
    assert await found(api, "223") == [hers]


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_five_digits_or_more_find_nobody_by_number_for_an_operator_or_viewer(
    api: Api, role: str
) -> None:
    s = Seeder(api)
    _, hers = customer(s, TARGET_PHONE)
    named(s, hers, "leads", "Noa", phone=LEFT_PHONE)
    api.role(role)

    assert await found(api, "6543") == [hers]
    assert await found(api, "+ (65) 43") == [hers]  # four digits, however written
    assert await found(api, "2233") == [hers]
    for query in (
        "76543",
        "9876543",
        "529876",  # not in the last four
        "0529876543",
        "+972529876543",
        "972529876543",
        "052-987-6543",
        "7 6 5 4 3",
        "(7)(6)(5)(4)(3)",
        "+7+6+5+4+3",
        "12233",
        "0541112233",
        "7\u00a06\u00a05\u00a04\u00a03",
        "7\u200e6543",
        # Digits that are not ASCII are words, never a number: Arabic-Indic and
        # full-width.
        "\u0667\u0666\u0665\u0664\u0663",
        "\u0666\u0665\u0664\u0663",
        "\uff17\uff16\uff15\uff14\uff13",
        "\uff16\uff15\uff14\uff13",
        "76543.",
        "tel:76543",
    ):
        assert await found(api, query) == [], query
    # Digits she wrote in her last message are words every member reads.
    _, wrote = customer(s, "+972500000001", "המספר שלי 76543")
    assert await found(api, "76543") == [wrote]


@pytest.mark.parametrize("role", MANAGERS)
async def test_a_managers_non_ascii_digits_are_words_too(api: Api, role: str) -> None:
    s = Seeder(api)
    customer(s, TARGET_PHONE)
    api.role(role)
    assert await found(api, "\uff16\uff15\uff14\uff13") == []
    assert await found(api, "+") == []  # no digit: no number
    assert await found(api, "()") == []


# --- criterion 5: this business only, and safe words ----------------------------------


async def test_a_search_never_answers_another_business_and_takes_any_words(
    api: Api,
) -> None:
    s = Seeder(api)
    _, plain = customer(s, TARGET_PHONE, "שלום", minutes=1)
    _, percent = customer(s, "+972500000002", "הנחה של 10% על a_b", minutes=2)
    _, quoted = customer(s, "+972500000003", 'ג\'ל ו"לק" \\ ועוד', minutes=3)
    named(s, quoted, "leads", "O'Brien", phone=LEFT_PHONE)
    # Business B's customer, same number and same words.
    (snapshot,) = api.target.sql(
        "insert into public.snapshots (business_id, schema_version, document, "
        "content_hash, size_chars, published_by) values "
        f"('{api.other}', 1, '{{}}'::jsonb, repeat('a', 64), 2, '{api.b.id}') "
        "returning id"
    )
    (contact_b,) = s.sql(
        "insert into public.contacts (business_id, phone, phone_verified) values "
        f"('{api.other}', '{TARGET_PHONE}', true) returning id"
    )
    (chat_b,) = s.sql(
        "insert into public.conversations (business_id, snapshot_id, channel, "
        f"contact_id) values ('{api.other}', '{snapshot}', 'whatsapp', '{contact_b}') "
        "returning id"
    )
    s.sql(
        "insert into public.leads (business_id, conversation_id, customer_name, phone, "
        f"note) values ('{api.other}', '{chat_b}', 'Only Theirs', "
        f"'{TARGET_PHONE}', 'x')"
    )

    assert await found(api, "6543") == [plain]
    assert await found(api, "Only Theirs") == []
    assert await found(api, "%") == [percent]
    assert await found(api, "_") == [percent]
    assert await found(api, "a_b") == [percent]
    assert await found(api, "a%b") == []
    assert await found(api, "'") == [quoted]
    assert await found(api, '"לק"') == [quoted]
    assert await found(api, "\\") == [quoted]
    assert await found(api, "o'brien") == [quoted]
    assert await found(api, "'; drop table public.contacts; --") == []
    assert await found(api, "x" * 100) == []
    assert await found(api, "  " + "x" * 100 + "  ") == []  # trimmed, then counted

    stranger = await api.call(
        "POST", "/conversations/search", {"query": "Noa"}, user=api.b
    )
    assert stranger.status_code == 404
    other = await api.call(
        "POST", "/conversations/search", {"query": "Noa"}, business=api.other
    )
    assert other.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"query": "מילה" + "x" * 97},
        {"query": "   \n "},
        {"query": ""},
        {"query": "private\u0000words"},
        {"query": "private\ud800words"},
        {"query": "private words", "filter": "zzz"},
        {"query": "private words", "cursor": "nonsense"},
        {"query": "private words", "extra": 1},
        {"query": ["private words"]},
        {},
    ],
)
async def test_a_bad_search_is_422_and_the_answer_never_repeats_the_words(
    api: Api, body: Json
) -> None:
    # Sent as text, so a lone surrogate reaches the server as JSON allows it.
    answer = await api.client.post(
        f"/v1/businesses/{api.business}/conversations/search",
        content=json.dumps(body),
        headers={
            "Authorization": f"Bearer {api.a.token}",
            "Content-Type": "application/json",
        },
    )
    assert answer.status_code == 422, answer.text
    assert answer.json()["error"]["code"] == "validation_error"
    assert "private" not in answer.text and "xxxx" not in answer.text


async def test_any_member_may_search(api: Api) -> None:
    s = Seeder(api)
    _, hers = customer(s, TARGET_PHONE)
    for role in ROLES:
        api.role(role)
        assert await found(api, "שלום") == [hers], role


# --- criterion 3: the full number -----------------------------------------------------


def viewed(api: Api) -> list[str]:
    return api.rows(
        "select actor_user_id::text || ' ' || target_type || ' ' || target_id::text "
        "|| ' ' || payload::text from public.audit_events where business_id = "
        f"'{api.business}' and action = 'contact.phone_viewed' order by created_at"
    )


@pytest.mark.parametrize("role", MANAGERS)
async def test_an_owner_or_administrator_opens_the_number_and_it_is_recorded(
    api: Api, role: str
) -> None:
    s = Seeder(api)
    contact, hers = customer(s, TARGET_PHONE)
    api.role(role)

    answer = await api.call("POST", f"/conversations/{hers}/phone")

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"phone": TARGET_PHONE}
    assert answer.headers["cache-control"] == "no-store"
    (event,) = viewed(api)
    assert event == (f'{api.a.id} conversation {hers} {{"contact_id": "{contact}"}}')
    for form in (*full_forms(TARGET_PHONE), TARGET_PHONE[-7:]):
        assert form not in event
    # Each opening is one more event.
    await api.call("POST", f"/conversations/{hers}/phone")
    assert len(viewed(api)) == 2


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_an_operator_or_viewer_is_refused_the_number(api: Api, role: str) -> None:
    s = Seeder(api)
    _, hers = customer(s, TARGET_PHONE)
    api.role(role)
    # The same refusal for a chat that is not there: the role is checked first.
    for chat_id in (hers, str(uuid.uuid4())):
        answer = await api.call("POST", f"/conversations/{chat_id}/phone")
        assert answer.status_code == 403, answer.text
        assert answer.json()["error"]["code"] == "forbidden"
        assert TARGET_PHONE not in answer.text
    assert viewed(api) == []


async def test_the_number_of_a_chat_that_is_not_hers_to_open_is_404(api: Api) -> None:
    s = Seeder(api)
    _, hers = customer(s, TARGET_PHONE)
    _, numberless = customer(s, None)
    (snapshot,) = s.sql(
        f"select snapshot_id from public.conversations where id = '{hers}'"
    )
    others = s.sql(
        "insert into public.conversations (business_id, snapshot_id, channel) values "
        f"('{api.business}', '{snapshot}', 'playground'), "
        f"('{api.business}', '{snapshot}', 'simulation') returning id"
    )

    async def refused(
        chat_id: str,
        user: AuthUser | None = None,
        business: uuid.UUID | None = None,
    ) -> str:
        answer = await api.call(
            "POST",
            f"/conversations/{chat_id}/phone",
            user=user,
            business=business,
        )
        assert answer.status_code == 404, answer.text
        assert TARGET_PHONE not in answer.text
        code: str = answer.json()["error"]["code"]
        return code

    assert await refused(hers, user=api.b) == "not_found"  # a stranger
    assert await refused(hers, user=api.b, business=api.other) == "not_found"
    assert await refused(hers, business=api.other) == "not_found"
    for chat_id in (*others, str(uuid.uuid4())):
        assert await refused(chat_id) == "not_found"
    assert await refused(numberless) == "no_phone"
    assert viewed(api) == []
    assert api.count("audit_events", "action = 'contact.phone_viewed'") == 0


async def test_an_opening_whose_record_fails_answers_no_number(api: Api) -> None:
    s = Seeder(api)
    _, hers = customer(s, TARGET_PHONE)
    s.sql(
        "alter table public.audit_events add constraint t367_refuse "
        "check (action <> 'contact.phone_viewed') not valid"
    )
    try:
        answer = await api.call("POST", f"/conversations/{hers}/phone")
        assert answer.status_code == 500, answer.text
        assert TARGET_PHONE not in answer.text
    finally:
        s.sql("alter table public.audit_events drop constraint t367_refuse")


# --- criterion 7: nothing typed and no number in a log --------------------------------


async def test_no_search_word_and_no_number_reaches_a_log(
    api: Api, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    s = Seeder(api)
    _, hers = customer(s, TARGET_PHONE)
    named(s, hers, "leads", "Zebulunit", phone=LEFT_PHONE)
    caplog.set_level("DEBUG")

    await search(api, "Zebulunit")
    await search(api, "052-987-6543")
    await api.call("POST", "/conversations/search", {"query": "Zebulunit" * 20})
    await api.call("GET", f"/conversations/{hers}/inbox")
    assert (await api.call("POST", f"/conversations/{hers}/phone")).status_code == 200

    written = caplog.text + capsys.readouterr().out
    private = ["Zebulunit", "052-987-6543", *full_forms(TARGET_PHONE)]
    for secret in [*private, *full_forms(LEFT_PHONE)]:
        assert secret not in written
    assert "/conversations/search" in written  # the access line is there to be read
