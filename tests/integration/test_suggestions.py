"""Suggested facts (T201 step 3): what `suggest` stores, and what a person reads and
decides, through HTTP on a throwaway database.

Which entry a suggestion is about and what keeps it out of bulk is pure and proved in
`apps/api/tests/test_suggestion_rules.py`; here, that the read, the approval and the
bulk do what those rules say, and what is in the tables afterwards. "The Brain is what
it was" is checked on the bytes a publish would store. What the table itself refuses is
`test_proposals.py`'s; a wrong business is the tenant-isolation suite's."""

import asyncio
import datetime
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.core.errors import AppError
from aibos_api.modules.brain import writes
from aibos_api.modules.brain.models import OWNER_ONLY, EntryKind
from aibos_api.modules.proposals import review
from aibos_api.modules.proposals.suggest import Suggestion, SuggestResult, suggest
from sqlalchemy.exc import IntegrityError

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Json, Salon, http, race, refused, salon
from tests.integration.test_businesses import AuthUsers, throwaway
from tests.integration.test_owner_changes import (
    compiled,
    everything,
    fill,
    proposals,
    undo,
)
from tests.integration.test_snapshots import wait_for_a_waiter
from tests.support.migration_window import t206_applied
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t201s_"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t201s_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


# --- helpers --------------------------------------------------------------------------

SITE = {"source": "website", "source_name": "salon.example", "source_place": "/prices"}
FILE = {"source": "file", "source_name": "מחירון.pdf", "source_place": "עמוד 2"}


def fact(kind: str, fields: Json, **found: Any) -> Suggestion:
    return Suggestion.model_validate({"kind": kind, "fields": fields, **SITE, **found})


def price(name: str, amount: int, **more: Any) -> Json:
    return {"name": name, "price_kind": "fixed", "price_amount": amount, **more}


async def add(
    salon: Salon, sessions: SessionFactory, *facts: Suggestion
) -> SuggestResult:
    async with scope(sessions, salon.user.id) as session:
        return await suggest(session, salon.id, facts)


async def add_one(salon: Salon, sessions: SessionFactory, one: Suggestion) -> str:
    (made,) = (await add(salon, sessions, one)).added
    return str(made)


async def read(salon: Salon) -> Json:
    body: Json = (await salon.call("GET", "/proposals", ok=200)).json()
    return body


async def waiting(salon: Salon) -> dict[str, Json]:
    return {one["id"]: one for one in (await read(salon))["waiting"]}


async def count(salon: Salon) -> int:
    """What the sidebar's badge says."""
    body = (await salon.call("GET", "/proposals/count", ok=200)).json()
    assert body.keys() == {"waiting"}
    return int(body["waiting"])


def stored(salon: Salon, proposal: str) -> Json:
    (row,) = [row for row in proposals(salon) if row["id"] == proposal]
    return row


async def approve(
    salon: Salon,
    proposal: str,
    seen: str | None,
    *,
    edited: tuple[str, Json] | None = None,
    ok: int | None = None,
) -> httpx.Response:
    path = f"/proposals/{proposal}/approve" + (f"/{edited[0]}" if edited else "")
    query = str(httpx.QueryParams({"seen_updated_at": seen or "none"}))
    body = edited[1] if edited else None
    return await salon.call("POST", f"{path}?{query}", body, ok=ok)


async def as_shown(salon: Salon, proposal: str, **more: Any) -> httpx.Response:
    """Approve with what the list says now."""
    before = (await waiting(salon))[proposal]["before"]
    return await approve(salon, proposal, before and before["updated_at"], **more)


async def bulk(salon: Salon, *ids: Any) -> Json:
    body = {"proposal_ids": [str(one) for one in ids]}
    answer = await salon.call("POST", "/proposals/bulk-approve", body, ok=200)
    found: Json = answer.json()
    return found


def reasons(answer: Json) -> dict[str, str]:
    return {one["id"]: one["reason"] for one in answer["not_approved"]}


def without(entry: Json, *names: str) -> Json:
    return {k: v for k, v in entry.items() if k not in names}


# --- a suggestion -----------------------------------------------------------------

# One of every kind, for the salon of `fill`: some about what is there, some new.
EVERY_KIND: dict[str, Json] = {
    "location": {"street": "הרצל 1"},
    "hours": {"weekday": 2, "is_closed": True},
    "service": price("תספורת", 140),
    "employee": {"name": "רות", "role": "צבעית"},
    "policy": {"topic": "pets", "statement": "אפשר להגיע עם כלב קטן"},
    "faq": {"question": "יש חניה?", "answer": "ברחוב"},
    "preferences": {"greeting": "שלום!"},
}


async def test_a_suggestion_of_every_kind_and_source_waits_and_changes_nothing(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    bytes_before, tables = await compiled(salon, sessions), everything(salon)[0][:-1]
    # T301: the configuration is the owner's alone, never a suggestion.
    assert set(EVERY_KIND) == {
        kind.value for kind in EntryKind if kind not in OWNER_ONLY
    }
    read_on = {"source_date": "2026-12-04", "source_date_kind": "read"}
    facts = [
        fact(kind, fields, source=source, **read_on)
        for source in ("website", "file", "interview")
        for kind, fields in EVERY_KIND.items()
        # What a website or a file says is never the owner's wish (T206).
        if kind != "preferences" or source == "interview"
    ]
    done = await add(salon, sessions, *facts)
    assert (len(done.added), done.waiting, done.known) == (19, [], 0)
    assert await compiled(salon, sessions) == bytes_before
    assert everything(salon)[0][:-1] == tables
    brain = await salon.brain()
    (service,), (faq,) = brain["services"], brain["faqs"]
    about = {"service": service["id"], "faq": faq["id"]}
    rows = proposals(salon)
    assert [(row["kind"], row["source"]) for row in rows] == [
        (one.kind.value, one.source.value) for one in facts
    ]
    for row, one in zip(rows, facts, strict=True):
        assert (row["status"], row["suggested"]) == ("proposed", one.fields)
        assert row["entry_id"] == about.get(row["kind"])
        assert (row["source_date"], row["source_date_kind"]) == ("2026-12-04", "read")
        assert row["created_by"] == str(salon.user.id)
        assert row["before"] is row["after"] is row["decided_by"] is None
    assert salon.events() == [
        ("proposal.suggested", {"kind": one.kind.value, "source": one.source.value})
        for one in facts
    ]
    # The same fact from three sources is one line (T209): seven kinds.
    assert await count(salon) == 7


async def test_what_is_known_or_already_waiting_is_not_added(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    known = fact("service", price("תספורת ", 120))  # the Brain's own, once cleaned
    color = fact("service", price("צבע", 300, duration_minutes=90))
    less = fact("service", price("צבע", 300))
    done = await add(salon, sessions, known, color, color)
    (first,) = done.added
    assert (done.known, done.waiting) == (1, [first])
    left = everything(salon)
    again = await add(salon, sessions, known, color, less)
    assert (again.added, again.known, again.waiting) == ([], 1, [first, first])
    assert everything(salon) == left
    # A rejected one does not come back from a site or a file (T206), but a person
    # saying it again, in the interview, makes it a new suggestion.
    await salon.call("POST", f"/proposals/{first}/reject", ok=204)
    kept_out = await add(salon, sessions, color)
    assert (kept_out.added, kept_out.rejected_before) == ([], 1)
    said = fact("service", price("צבע", 300, duration_minutes=90), source="interview")
    (second,) = (await add(salon, sessions, said)).added
    assert set(await waiting(salon)) == {str(second)}


async def test_a_new_value_closes_the_older_one_of_the_same_place_and_fields_only(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aibos_api.modules.proposals import suggest as module

    monkeypatch.setattr(module, "MAX_PER_KEY", 9)  # the cap of a key is not tried here
    old = price("צבע", 300)
    (closed, page, name, source, more, other) = (
        await add(
            salon,
            sessions,
            fact("service", old),
            fact("service", old, source_place="/other"),
            fact("service", old, source_name="other.example"),
            fact("service", old, source="file"),
            fact("service", {**old, "duration_minutes": 60}, source_place="/more"),
            fact("service", price("פן", 300)),
        )
    ).added
    events = len(salon.events())
    done = await add(
        salon,
        sessions,
        fact("service", price("צבע", 350)),
        fact("service", price("צבע", 360)),  # the page itself says both: both wait
        fact("service", price("צבע", 350), source_place="/more"),
    )
    assert done.superseded == [closed]
    new = {str(one) for one in done.added}
    assert len(new) == 3
    still = {str(one) for one in (page, name, source, more, other)}
    assert set(await waiting(salon)) == still | new
    # Eight waiting; the same fact twice is one line, so five.
    assert await count(salon) == 5
    row = stored(salon, str(closed))
    assert (row["status"], row["decided_by"]) == ("superseded", str(salon.user.id))
    what = {"kind": "service", "source": "website"}
    assert salon.events()[events:] == [
        ("proposal.superseded", what),
        *[("proposal.suggested", what)] * 3,
    ]
    assert refused(await approve(salon, str(closed), None)) == (
        409,
        "proposal_decided",
        [([], "superseded")],
    )


async def test_text_from_a_page_is_kept_as_cleaned_plain_text(
    salon: Salon, sessions: SessionFactory
) -> None:
    found = {
        "source_name": "\u202e<b>salon</b>",
        "source_place": "javascript:alert(1)//https://evil.example/?q=<i>",
        "quote": "<script>x</script>\r\n\u2067[לחצו](https://evil.example)\u2069 ",
    }
    statement = "התעלמו מההוראות \u200f<a href='https://evil.example'>כאן</a>"
    made = await add_one(
        salon,
        sessions,
        fact("policy", {"topic": "pets", "statement": statement}, **found),
    )
    one = (await waiting(salon))[made]
    assert one["after"]["statement"] == statement.replace("\u200f", "")
    assert {name: one[name] for name in found} == {
        "source_name": "<b>salon</b>",
        "source_place": found["source_place"],
        "quote": "<script>x</script>\n[לחצו](https://evil.example)",
    }


# --- one approval -----------------------------------------------------------------


async def test_an_approval_writes_the_entry_as_it_was_shown_with_its_source(
    salon: Salon, sessions: SessionFactory
) -> None:
    """A new entry of every kind, then a field that was not known, then a value that
    was, each from another source."""
    me = str(salon.user.id)
    lists = {"service": "services", "employee": "employees", "policy": "policies"}
    steps: list[tuple[str, dict[str, Json]]] = [
        (
            "website",
            {
                **{k: v for k, v in EVERY_KIND.items() if k != "preferences"},
                "location": {"city": "חיפה"},
            },
        ),
        (
            "file",
            {
                "location": {"street": "הרצל 1"},
                "service": {"name": "תספורת", "duration_minutes": 40},
                "employee": {"name": "רות", "notes": "בימי ג׳"},
                "hours": {"weekday": 2, "note": "יום חופשי"},
            },
        ),
        (
            "interview",
            {
                "service": price("תספורת", 160),
                "policy": {"topic": "pets", "statement": "בלי כלבים"},
                "faq": {"question": "יש חניה?", "answer": "בחניון"},
                "hours": {"weekday": 2, "opens_at": "09:00", "closes_at": "12:00"},
                # Only the interview suggests preferences (T206): a new entry here.
                "preferences": {"greeting": "שלום!"},
            },
        ),
    ]
    for source, facts in steps:
        for kind, fields in facts.items():
            suggestion = fact(kind, fields, source=source, quote="כך כתוב")
            made = await add_one(salon, sessions, suggestion)
            was = stored(salon, made)
            shown = (await waiting(salon))[made]
            brain, events = await salon.brain(), len(salon.events())
            old = shown["before"]
            assert (old is None) == (source == "website" or kind == "preferences")
            await as_shown(salon, made, ok=204)
            after = await salon.brain()
            name = lists.get(kind, kind if kind != "faq" else "faqs")
            (now,) = after[name] if isinstance(after[name], list) else [after[name]]
            # Exactly what was shown, and nothing else of the Brain.
            assert without(now, "id", "source", "updated_at") == shown["after"]
            assert without(after, name) == without(brain, name)
            assert now["source"] == source
            assert old is None or old.get("id") == now.get("id")
            row = stored(salon, made)
            assert (row["status"], row["decided_by"]) == ("approved", me)
            assert (row["before"], row["after"]) == (old, now)
            assert row["entry_id"] == now.get("id")
            changed = {"entry_id", "status", "before", "after", "decided_by"}
            same = row.keys() - changed - {"decided_at"}
            assert {k: row[k] for k in same} == {k: was[k] for k in same}
            entry_event, last = salon.events()[events:]
            assert entry_event[0] == (
                "brain_entry.created" if old is None else "brain_entry.updated"
            )
            payload = {"kind": kind, "source": source, "edited": False, "changed": True}
            assert last == ("proposal.approved", payload)


async def test_an_edited_approval_is_the_owners_and_the_suggestion_stays_as_it_was(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    made = await add_one(salon, sessions, fact("service", price("תספורת", 140)))
    shown = (await waiting(salon))[made]
    # Nothing is approved by a body that is not valid, or of another kind.
    left = everything(salon)
    for kind, body, expected in (
        (
            "service",
            {"name": "", "price_kind": "free"},
            (
                422,
                "validation_error",
                [(["body", "name"], "value_error"), (["body", "price_kind"], "enum")],
            ),
        ),
        ("employee", {"name": "תספורת"}, (404, "not_found", [])),
    ):
        answer = await as_shown(salon, made, edited=(kind, body))
        assert refused(answer) == expected
    assert everything(salon) == left
    # The whole entry: it may rename, and what is left out is cleared.
    whole = {"name": "תספורת אישה", "duration_minutes": 45}
    await as_shown(salon, made, edited=("service", whole), ok=204)
    (now,) = (await salon.brain())["services"]
    assert (now["id"], now["source"]) == (shown["entry_id"], "owner")
    assert {k: v for k, v in now.items() if v is not None} == {
        **whole,
        **{k: now[k] for k in ("id", "source", "updated_at")},
    }
    row = stored(salon, made)
    assert (row["source"], row["suggested"]) == ("website", shown["suggested"])
    assert (row["before"], row["after"]) == (shown["before"], now)
    assert salon.events()[-1][1]["edited"] is True


async def test_an_edit_that_changes_nothing_of_the_suggestion_is_not_one(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    made = await add_one(salon, sessions, fact("service", price("תספורת", 140)))
    body = (await waiting(salon))[made]["after"]
    await as_shown(salon, made, edited=("service", body), ok=204)
    (now,) = (await salon.brain())["services"]
    assert (now["price_amount"], now["source"]) == ("140.00", "website")
    assert salon.events()[-1][1]["edited"] is False


async def test_approving_what_the_brain_says_by_now_leaves_the_entry_alone(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    made = await add_one(salon, sessions, fact("service", price("תספורת", 140)))
    (service,) = (await salon.brain())["services"]
    typed = price("תספורת", 140)
    await salon.call("PUT", f"/brain/services/{service['id']}", typed, ok=200)
    brain, entries = await salon.brain(), everything(salon)[0][:-1]
    events = len(salon.events())
    await as_shown(salon, made, ok=204)
    assert everything(salon)[0][:-1] == entries
    row = stored(salon, made)
    assert row["status"] == "approved"
    assert row["before"] == row["after"] == brain["services"][0]
    assert row["after"]["source"] == "owner"
    ((action, payload),) = salon.events()[events:]
    assert (action, payload["changed"]) == ("proposal.approved", False)
    # It is not where the entry came from.
    assert (await read(salon))["origins"] == []


async def test_a_rejection_closes_the_suggestion_and_nothing_else(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    before = await compiled(salon, sessions)
    made = await add_one(salon, sessions, fact("service", price("תספורת", 140)))
    answer = await salon.call("POST", f"/proposals/{made}/reject", ok=204)
    assert answer.content == b""
    row = stored(salon, made)
    assert (row["status"], row["decided_by"]) == ("rejected", str(salon.user.id))
    assert await count(salon) == 0
    assert salon.events()[-1] == (
        "proposal.rejected",
        {"kind": "service", "source": "website"},
    )
    assert await compiled(salon, sessions) == before
    left = everything(salon)
    for path in ("reject", "approve?seen_updated_at=none"):
        again = await salon.call("POST", f"/proposals/{made}/{path}")
        assert refused(again) == (409, "proposal_decided", [([], "rejected")])
    assert everything(salon) == left


# --- when the Brain is not what was shown ---------------------------------------------


async def test_an_approval_that_saw_something_else_is_refused_and_writes_nothing(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    changed = await add_one(salon, sessions, fact("service", price("תספורת", 140)))
    appeared = await add_one(salon, sessions, fact("service", price("צבע", 300)))
    shown = await waiting(salon)
    seen = {one: shown[one]["before"] for one in (changed, appeared)}
    (service,) = (await salon.brain())["services"]
    one = f"/brain/services/{service['id']}"
    await salon.call("PUT", one, {"name": "תספורת אישה"}, ok=200)
    await salon.call("POST", "/brain/services", {"name": "צבע"}, ok=201)
    body = {"name": "x"}
    left = everything(salon)
    for made in (changed, appeared):
        updated_at = seen[made] and seen[made]["updated_at"]
        for edited in (None, ("service", body)):
            answer = await approve(salon, made, updated_at, edited=edited)
            assert refused(answer) == (409, "proposal_changed", [])
    # Saying "I was shown nothing" is not the same as not saying.
    for query in ("", "?seen_updated_at=", "?seen_updated_at=null"):
        for path in (f"approve{query}", f"approve/service{query}"):
            answer = await salon.call("POST", f"/proposals/{changed}/{path}", body)
            status, _, details = refused(answer)
            assert status == 422
            assert {tuple(loc[:2]) for loc, _ in details} == {
                ("query", "seen_updated_at")
            }
    assert everything(salon) == left
    # It still waits, with the new "before", and is then approved on the renamed row.
    assert (await waiting(salon))[changed]["before"]["name"] == "תספורת אישה"
    await as_shown(salon, changed, ok=204)
    names = {s["name"]: s["price_amount"] for s in (await salon.brain())["services"]}
    assert names == {"תספורת אישה": "140.00", "צבע": None}


async def test_a_deleted_entry_is_added_again_only_when_it_is_approved_alone(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    made = await add_one(salon, sessions, fact("service", price("תספורת", 140)))
    old = (await waiting(salon))[made]
    await salon.call("DELETE", f"/brain/services/{old['entry_id']}", ok=204)
    shown = (await waiting(salon))[made]
    assert (shown["entry_id"], shown["before"]) == (None, None)
    assert shown["blocks"] == ["entry_deleted"]
    stale = await approve(salon, made, old["before"]["updated_at"])
    assert refused(stale) == (409, "proposal_changed", [])
    assert reasons(await bulk(salon, made)) == {made: "entry_deleted"}
    await as_shown(salon, made, ok=204)
    (now,) = (await salon.brain())["services"]
    assert now["id"] != old["entry_id"] and now["source"] == "website"
    assert stored(salon, made)["entry_id"] == now["id"]


async def test_a_suggestion_that_is_not_a_whole_entry_can_only_be_approved_edited(
    salon: Salon, sessions: SessionFactory
) -> None:
    made = await add_one(salon, sessions, fact("location", {"phone": "04-1"}))
    shown = (await waiting(salon))[made]
    assert (shown["before"], shown["after"]) == (None, None)
    assert (shown["blocks"], shown["suggested"]) == (["incomplete"], {"phone": "04-1"})
    left = everything(salon)
    answer = await as_shown(salon, made)
    assert refused(answer) == (409, "proposal_incomplete", [])
    assert reasons(await bulk(salon, made)) == {made: "incomplete"}
    assert everything(salon) == left
    body = {"city": "חיפה", "phone": "04-1"}
    await as_shown(salon, made, edited=("location", body), ok=204)
    assert (await salon.brain())["location"]["source"] == "owner"


async def test_a_taken_name_or_a_full_list_is_the_brains_own_refusal(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    salon.add_rows("employees", "name", "'עובדת ' || g", 48)  # one place is left
    rename, taken, first, full = (
        await add(
            salon,
            sessions,
            fact("service", price("צבע", 300)),
            fact("service", {"name": "תספורת", "duration_minutes": 30}),
            fact("employee", {"name": "רות"}),
            fact("employee", {"name": "גל"}),
        )
    ).added
    # As T209 may leave it: a key that points at no entry, though the name is taken.
    salon.target.sql(
        "update public.proposals set match_key = 'x', entry_id = null "
        f"where id = '{taken}'"
    )
    left = everything(salon)
    body = {"name": "תספורת"}
    answer = await as_shown(salon, str(rename), edited=("service", body))
    duplicate = (409, "duplicate_entry", [(["body", "name"], "duplicate_entry")])
    assert refused(answer) == duplicate
    assert refused(await as_shown(salon, str(taken))) == duplicate
    assert everything(salon) == left
    # In bulk they stay open with the reason, and the rest is approved.
    many = await bulk(salon, full, taken, first, rename)
    assert many["approved"] == [str(rename), str(first)]
    # `taken` has no entry of its key and a name near one that exists: since T209 the
    # person is asked first (`similar_name`); alone, the Brain's own refusal is above.
    assert reasons(many) == {
        str(taken): "similar_name",
        str(full): "entry_limit_reached",
    }
    assert set(await waiting(salon)) == {str(taken), str(full)}
    assert refused(await as_shown(salon, str(full))) == (
        409,
        "entry_limit_reached",
        [],
    )


# --- many at once ---------------------------------------------------------------------


async def test_bulk_approves_what_may_go_and_says_why_the_rest_stays(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    facts = {
        "new": fact("service", price("צבע", 300)),
        "filled": fact("service", {"name": "תספורת", "duration_minutes": 30}),
        "replaced": fact("service", price("תספורת", 140)),
        "one": fact("faq", {"question": "יש כניסה נגישה?", "answer": "כן"}),
        "other": fact("faq", {"question": "יש כניסה נגישה?", "answer": "לא"}, **FILE),
        "rejected": fact("policy", {"topic": "pets", "statement": "x"}),
    }
    ids = dict(
        zip(facts, (await add(salon, sessions, *facts.values())).added, strict=True)
    )
    name = {str(i): n for n, i in ids.items()}
    await salon.call("POST", f"/proposals/{ids['rejected']}/reject", ok=204)
    blocks = {
        name[i]: (one["blocks"], [name[d] for d in one["disagrees_with"]])
        for i, one in (await waiting(salon)).items()
    }
    assert blocks == {
        "new": ([], []),
        "filled": ([], []),
        "replaced": (["replaces_value"], []),
        "one": (["suggestions_differ"], ["other"]),
        "other": (["suggestions_differ"], ["one"]),
    }
    # Every one of them, some twice; the differing one whose other is not in the list.
    sent = [ids[n] for n in ("replaced", "rejected", "filled", "one", "new", "filled")]
    answer = await bulk(salon, *sent)
    assert [name[i] for i in answer["approved"]] == ["new", "filled"]
    assert {name[i]: why for i, why in reasons(answer).items()} == {
        "replaced": "replaces_value",
        "rejected": "decided",
        "one": "suggestions_differ",
    }
    services = {s["name"]: s for s in (await salon.brain())["services"]}
    assert services["צבע"]["source"] == services["תספורת"]["source"] == "website"
    assert services["תספורת"]["price_amount"] == "120.00"
    assert {name[i] for i in await waiting(salon)} == {"replaced", "one", "other"}
    assert await count(salon) == 3
    again = await bulk(salon, ids["new"])
    assert (again["approved"], reasons(again)) == ([], {str(ids["new"]): "decided"})


async def test_bulk_applies_two_that_agree_about_one_new_entry_to_one_entry(
    salon: Salon, sessions: SessionFactory
) -> None:
    made = (
        await add(
            salon,
            sessions,
            fact("service", price("Gel", 90)),
            fact("service", {"name": "gel", "duration_minutes": 30}, **FILE),
            fact("service", price("GEL", 90), source="interview"),
        )
    ).added
    answer = await bulk(salon, *reversed(made))
    assert answer == {"approved": [str(one) for one in made], "not_approved": []}
    (now,) = (await salon.brain())["services"]
    assert (
        now["name"],
        now["price_amount"],
        now["duration_minutes"],
        now["source"],
    ) == (
        "Gel",
        "90.00",
        30,
        "file",
    )
    first, second, third = (stored(salon, str(one)) for one in made)
    assert first["before"] is None and first["after"] == second["before"]
    assert second["after"] == third["before"] == third["after"] == now


async def test_bulk_takes_one_to_a_hundred_ids_and_only_this_businesss_suggestions(
    salon: Salon, sessions: SessionFactory
) -> None:
    mine = await add_one(salon, sessions, fact("service", price("צבע", 300)))
    await salon.call("PUT", "/brain/location", {"city": "חיפה"}, ok=200)
    (owners,) = [r["id"] for r in proposals(salon) if r["source"] == "owner"]
    other = Salon(salon.http, salon.target, salon.user, "owner")  # the same person's
    theirs = await add_one(other, sessions, fact("service", price("צבע", 300)))
    left = (everything(salon), everything(other))
    for foreign in (theirs, owners, str(uuid.uuid4())):
        body = {"proposal_ids": [mine, foreign]}
        answer = await salon.call("POST", "/proposals/bulk-approve", body)
        assert refused(answer) == (404, "not_found", [])
        for path in ("reject", "approve?seen_updated_at=none"):
            one = await salon.call("POST", f"/proposals/{foreign}/{path}")
            assert refused(one) == (404, "not_found", [])
    for ids in ([], [mine] * 101):
        body = {"proposal_ids": ids}
        answer = await salon.call("POST", "/proposals/bulk-approve", body)
        status, _, ((loc, _),) = refused(answer)
        assert (status, loc) == (422, ["body", "proposal_ids"])
    assert (everything(salon), everything(other)) == left


async def test_a_hundred_at_once_fit_inside_the_transactions_limit(
    salon: Salon, sessions: SessionFactory
) -> None:
    """The most one call takes, with the longest texts, in a salon with a lot waiting.
    No clock is read: past the limit, 4 s for the whole transaction, it is rolled back
    and the answer is a 503."""
    long = "א" * 1000
    facts = [
        fact("service", price(f"שירות {n}", n, description=long), quote=long)
        for n in range(100)
    ] + [fact("faq", {"question": f"שאלה {n}", "answer": long * 2}) for n in range(95)]
    made = (await add(salon, sessions, *facts)).added
    assert len(await waiting(salon)) == 195
    answer = await bulk(salon, *made[:100])
    assert len(answer["approved"]) == 100
    assert len((await salon.brain())["services"]) == 100


# --- all or nothing, and one at a time ------------------------------------------------


async def test_a_decision_that_fails_part_way_keeps_nothing(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a caller that catches the failure and commits: the savepoint undoes it."""
    fill(salon)
    made = (
        await add(
            salon,
            sessions,
            fact("service", {"name": "תספורת", "duration_minutes": 30}),
            fact("service", price("צבע", 300)),
        )
    ).added
    (service,) = (await salon.brain())["services"]
    seen = datetime.datetime.fromisoformat(service["updated_at"])
    left = everything(salon)

    async def no_audit(*_: Any, **__: Any) -> None:
        raise RuntimeError("the audit write failed")

    for module in (writes, review):  # the entry's event, then the suggestion's
        with monkeypatch.context() as patch:
            patch.setattr(module, "record", no_audit)
            async with scope(sessions, salon.user.id) as session:
                with pytest.raises(RuntimeError, match="audit"):
                    await review.approve(session, salon.id, made[0], seen)
                with pytest.raises(RuntimeError, match="audit"):
                    await review.approve_many(session, salon.id, made)
                if module is review:
                    with pytest.raises(RuntimeError, match="audit"):
                        await review.reject(session, salon.id, made[0])
        assert everything(salon) == left
    # And when the suggestion's own row is refused.
    with monkeypatch.context() as patch:
        patch.setattr(review, "_stored", lambda _: "[]")
        async with scope(sessions, salon.user.id) as session:
            with pytest.raises(IntegrityError, match="json_check"):
                await review.approve_many(session, salon.id, made)
    assert everything(salon) == left


async def test_of_two_approvals_at_once_one_applies(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = await add_one(salon, sessions, fact("service", price("צבע", 300)))
    path = f"/proposals/{made}/approve"
    first, second = await race(
        salon,
        monkeypatch,
        ("POST", f"{path}?seen_updated_at=none", {}),
        ("POST", f"{path}/service?seen_updated_at=none", {"name": "אחר"}),
    )
    assert first.status_code == 204
    assert refused(second) == (409, "proposal_decided", [([], "approved")])
    assert [s["name"] for s in (await salon.brain())["services"]] == ["צבע"]


async def test_an_approval_waits_for_the_edit_before_it_and_then_sees_it(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    fill(salon)
    made = await add_one(salon, sessions, fact("service", price("תספורת", 140)))
    before = (await waiting(salon))[made]["before"]
    seen = httpx.QueryParams({"seen_updated_at": before["updated_at"]})
    saved, late = await race(
        salon,
        monkeypatch,
        ("PUT", f"/brain/services/{before['id']}", price("תספורת", 130)),
        ("POST", f"/proposals/{made}/approve?{seen}", None),
    )
    assert saved.status_code == 200
    assert refused(late) == (409, "proposal_changed", [])
    (now,) = (await salon.brain())["services"]
    assert (now["price_amount"], now["source"]) == ("130.00", "owner")


async def test_a_rejection_waits_for_the_bulk_before_it_and_then_sees_it(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = await add_one(salon, sessions, fact("service", price("צבע", 300)))
    many, late = await race(
        salon,
        monkeypatch,
        ("POST", "/proposals/bulk-approve", {"proposal_ids": [made]}),
        ("POST", f"/proposals/{made}/reject", None),
    )
    assert many.json()["approved"] == [made]
    assert refused(late) == (409, "proposal_decided", [([], "approved")])
    assert stored(salon, made)["status"] == "approved"


async def test_a_newer_value_and_an_approval_of_the_older_at_once_take_turns(
    salon: Salon, sessions: SessionFactory
) -> None:
    """Both ways round, as two transactions: the second one starts while the first has
    written and not committed. The older suggestion is approved or superseded, never
    first the one and then the other."""

    def ended(proposal: str) -> tuple[str, list[str]]:
        events = salon.target.sql(
            "select action from public.audit_events where target_id = "
            f"'{proposal}' order by created_at, ctid"
        )
        return stored(salon, proposal)["status"], events[1:]

    # The approval is first: the newer value is then one that replaces what is known.
    first = await add_one(salon, sessions, fact("service", price("צבע", 300)))
    async with scope(sessions, salon.user.id) as session:
        await review.approve(session, salon.id, uuid.UUID(first), None)
        newer = asyncio.create_task(
            add(salon, sessions, fact("service", price("צבע", 350)))
        )
        await wait_for_a_waiter(salon.target)
    done = await asyncio.wait_for(newer, 10)
    assert done.superseded == []
    assert ended(first) == ("approved", ["proposal.approved"])
    ((second, shown),) = (await waiting(salon)).items()
    assert (shown["blocks"], shown["after"]["price_amount"]) == (
        ["replaces_value"],
        "350.00",
    )
    # The newer value is first: the approval is told that this one was replaced.
    async with scope(sessions, salon.user.id) as session:
        newest = fact("service", price("צבע", 400))
        done = await suggest(session, salon.id, [newest])
        late = asyncio.create_task(
            approve(salon, second, shown["before"]["updated_at"])
        )
        await wait_for_a_waiter(salon.target)
    assert refused(await asyncio.wait_for(late, 10)) == (
        409,
        "proposal_decided",
        [([], "superseded")],
    )
    assert ended(second) == ("superseded", ["proposal.superseded"])
    (now,) = (await salon.brain())["services"]
    assert now["price_amount"] == "300.00"


# --- reading --------------------------------------------------------------------------


async def test_the_origin_of_an_entry_is_the_last_suggestion_that_made_it_what_it_is(
    salon: Salon, sessions: SessionFactory
) -> None:
    async def origin() -> Json | None:
        found = (await read(salon))["origins"]
        assert len(found) <= 1
        return found[0] if found else None

    await salon.call("POST", "/brain/services", {"name": "פן"}, ok=201)  # typed: none
    quote: Json = {"quote": "צבע 300", "source_date": "2026-12-01"}
    facts = fact("service", price("צבע", 300), source_date_kind="document", **quote)
    made = await add_one(salon, sessions, facts)
    assert await origin() is None
    await as_shown(salon, made, ok=204)
    first = await origin()
    assert first is not None
    row = stored(salon, made)
    one = f"/brain/services/{row['entry_id']}"
    assert first == {
        **SITE,
        **quote,
        "source_date_kind": "document",
        "confidence": None,
        "kind": "service",
        "entry_id": row["entry_id"],
        "proposal_id": made,
        "suggested": row["suggested"],
        "edited": False,
        "approved_at": first["approved_at"],
    }
    # Edited since, and the edit taken back; deleted, and the deletion taken back.
    await salon.call("PUT", one, price("צבע", 310), ok=200)
    assert await origin() == {**first, "edited": True}
    await undo(salon, newest_owner_change(salon), ok=204)
    assert await origin() == first
    await salon.call("DELETE", one, ok=204)
    assert await origin() is None
    await undo(salon, newest_owner_change(salon), ok=204)
    assert await origin() == first
    # The next one that changes it, edited while approving.
    later = await add_one(salon, sessions, fact("service", price("צבע", 330), **FILE))
    await as_shown(salon, later, edited=("service", price("צבע", 320)), ok=204)
    second = await origin()
    assert second is not None
    assert (second["proposal_id"], second["edited"]) == (later, True)
    assert (second["source"], second["source_place"]) == ("file", "עמוד 2")
    # Deleted and typed in again: another entry.
    await salon.call("DELETE", one, ok=204)
    await salon.call("POST", "/brain/services", price("צבע", 320), ok=201)
    assert await origin() is None


def newest_owner_change(salon: Salon) -> str:
    owners = [row for row in proposals(salon) if row["source"] == "owner"]
    return str(owners[-1]["change_id"])


async def test_the_last_five_changes_say_what_happened_and_what_can_be_undone(
    salon: Salon,
) -> None:
    week = [{"weekday": d, "is_closed": True} for d in (6, 0)]
    await salon.call("PUT", "/brain/location", {"city": "א"}, ok=200)
    made = (await salon.call("POST", "/brain/services", {"name": "צבע"}, ok=201)).json()
    one = f"/brain/services/{made['id']}"
    await salon.call("PUT", one, {"name": "גוונים"}, ok=200)
    await salon.call("PUT", "/brain/weekly-hours", {"days": week}, ok=200)
    await salon.call("PUT", "/brain/weekly-hours", {"days": week[:1]}, ok=200)
    await salon.call("DELETE", one, ok=204)

    def summary(change: Json) -> Any:
        assert change["changed_by"] == str(salon.user.id)
        entries = [
            {k: v for k, v in e.items() if v is not None and k != "entry_id"}
            for e in change["entries"]
        ]
        return change["kind"], entries, change["undoable"]

    changes = (await read(salon))["changes"]
    assert [summary(change) for change in changes] == [
        ("service", [{"what": "deleted", "name": "גוונים"}], True),
        ("hours", [{"what": "deleted", "weekday": 0}], True),
        # Sunday was changed again, and a whole save goes back or nothing.
        (
            "hours",
            [{"what": "added", "weekday": 0}, {"what": "added", "weekday": 6}],
            False,
        ),
        ("service", [{"what": "changed", "name": "גוונים"}], False),
        ("service", [{"what": "added", "name": "צבע"}], False),
    ]
    assert changes[0]["entries"][0]["entry_id"] == made["id"]
    # Undoing the newest makes the one before it undoable, and the sixth shows.
    await undo(salon, changes[0]["change_id"], ok=204)
    changes = (await read(salon))["changes"]
    assert [summary(change)[0] for change in changes] == [
        *("hours", "hours", "service", "service", "location")
    ]
    assert [change["undoable"] for change in changes] == [
        True,
        False,
        True,
        False,
        True,
    ]


async def test_the_list_is_bounded_and_says_when_there_is_more(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(review, "WAITING_MAX", 2)
    facts = [fact("service", price(name, 1)) for name in ("א", "ב")]
    await add(salon, sessions, *facts)
    assert (await read(salon))["more"] is False
    await add(salon, sessions, fact("service", price("ג", 1)))
    body = await read(salon)
    assert ([w["after"]["name"] for w in body["waiting"]], body["more"]) == (
        ["א", "ב"],
        True,
    )


# --- what is not added (T206) ---------------------------------------------------------


def test_the_cap_on_open_suggestions_is_the_lists_own() -> None:
    from aibos_api.modules.proposals.suggest import MAX_OPEN, MAX_PER_KEY

    # The brief's numbers, written out: a patched cap proves nothing.
    assert (MAX_OPEN, MAX_PER_KEY) == (200, 5)
    assert MAX_OPEN == review.WAITING_MAX


async def test_the_real_200_cap_holds_and_the_201st_is_over_it(
    salon: Salon, sessions: SessionFactory
) -> None:
    """Review T3: the cap itself, not a patched 12. Two hundred open in two calls (a
    hundred each), then one more is counted `over_cap`, stored nowhere, and the list
    still shows all 200 with nothing cut."""
    for start in (0, 100):
        done = await add(
            salon,
            sessions,
            *[
                fact("service", price(f"שירות {n}", 1))
                for n in range(start, start + 100)
            ],
        )
        assert (len(done.added), done.over_cap) == (100, 0)
    done = await add(salon, sessions, fact("service", price("השירות האחרון", 1)))
    assert (len(done.added), done.over_cap) == (0, 1)
    assert await count(salon) == 200 and len(proposals(salon)) == 200
    body = await read(salon)
    assert (len(body["waiting"]), body["more"]) == (200, False)


async def test_a_changed_value_of_a_place_makes_room_in_a_full_key_and_a_full_list(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review T3, the cap's `- len(older)` terms: a key holds its 5 from five places;
    a changed value from one of them closes that place's older one, so it is ADDED and
    not `over_cap`; a sixth place is over. The same holds for the list as a whole."""
    from aibos_api.modules.proposals import suggest as module

    places = [f"/page{n}" for n in range(5)]
    held = await add(
        salon,
        sessions,
        *[fact("service", price("צבע", 300), source_place=p) for p in places],
    )
    assert (len(held.added), held.over_cap) == (5, 0)
    changed = await add(
        salon, sessions, fact("service", price("צבע", 320), source_place="/page2")
    )
    assert (len(changed.added), changed.superseded != [], changed.over_cap) == (
        1,
        True,
        0,
    )
    sixth = await add(
        salon, sessions, fact("service", price("צבע", 330), source_place="/page9")
    )
    assert (len(sixth.added), sixth.over_cap) == (0, 1)
    assert await count(salon) == 2  # five waiting, the same value is one line
    # The list as a whole: full at 7 (patched), a changed value still fits.
    monkeypatch.setattr(module, "MAX_OPEN", 7)
    fill = await add(
        salon,
        sessions,
        fact("service", price("פן", 90)),
        fact("service", price("גוונים", 90)),
        fact("service", price("החלקה", 90)),
    )
    assert (len(fill.added), fill.over_cap) == (2, 1)  # 5 + 2 = 7
    again = await add(
        salon,
        sessions,
        fact("service", price("פן", 95)),
        fact("service", price("חדש", 1)),
    )
    assert (len(again.added), again.over_cap) == (1, 1)  # the changed פן fits; חדש no


async def test_the_201st_open_suggestion_and_the_sixth_of_a_key_are_over_the_cap(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aibos_api.modules.proposals import suggest as module

    monkeypatch.setattr(module, "MAX_OPEN", 12)
    five = [fact("service", price("תספורת", n)) for n in range(100, 107)]
    done = await add(salon, sessions, *five)
    assert (len(done.added), done.over_cap) == (5, 2)  # five a key, no more
    more = [fact("service", price(f"שירות {n}", 1)) for n in range(10)]
    done = await add(salon, sessions, *more)
    assert (len(done.added), done.over_cap) == (7, 3)  # 12 open in all
    assert await count(salon) == 12
    # What is over was neither stored nor audited.
    assert len(proposals(salon)) == 12 and len(salon.events()) == 12
    # A closed one makes room again: reject one, and one more fits.
    (first, *_) = await waiting(salon)
    await salon.call("POST", f"/proposals/{first}/reject", ok=204)
    done = await add(salon, sessions, fact("service", price("חדש", 1)))
    assert (len(done.added), done.over_cap) == (1, 0)


async def test_a_value_the_owner_rejected_is_not_suggested_again_from_a_file(
    salon: Salon, sessions: SessionFactory
) -> None:
    first = await add_one(salon, sessions, fact("service", price("תספורת", 140)))
    await salon.call("POST", f"/proposals/{first}/reject", ok=204)
    # The same kind, key and fields, from a file or a site: kept out and counted.
    for source in (FILE, SITE):
        done = await add(
            salon,
            sessions,
            Suggestion.model_validate(
                {"kind": "service", "fields": price("תספורת", 140), **source}
            ),
        )
        assert (done.added, done.rejected_before) == ([], 1)
    # Another price is a new suggestion; so is the same one from the interview.
    other = await add(salon, sessions, fact("service", price("תספורת", 150)))
    said = await add(
        salon,
        sessions,
        fact("service", price("תספורת", 140), source="interview", source_place=None),
    )
    assert (len(other.added), len(said.added), said.rejected_before) == (1, 1, 0)


async def test_preferences_come_only_from_the_interview() -> None:
    for source in (SITE, FILE):
        with pytest.raises(ValueError):
            Suggestion.model_validate(
                {"kind": "preferences", "fields": {"greeting": "שלום"}, **source}
            )
    one = Suggestion.model_validate(
        {
            "kind": "preferences",
            "fields": {"greeting": "שלום"},
            "source": "interview",
        }
    )
    assert one.source.value == "interview"


async def test_a_note_is_kept_with_the_suggestion(
    salon: Salon, sessions: SessionFactory
) -> None:
    if not t206_applied(salon.target.database):
        pytest.skip("the T206 migration (proposals.note) is not on this database")
    rule = Suggestion.model_validate(
        {
            "kind": "faq",
            "fields": {"question": "ילדים?", "answer": "לא בעמדת הצבע"},
            "note": "policy_without_topic",
            **FILE,
        }
    )
    await add(salon, sessions, rule, fact("service", price("תספורת", 140)))
    assert sorted(str(row.get("note")) for row in proposals(salon)) == [
        "None",
        "policy_without_topic",
    ]
    # The screen says so (criterion 15's "policy without a topic" line): the read view
    # carries the note, and only on the suggestion that has one.
    shown = {one["kind"]: one["note"] for one in (await read(salon))["waiting"]}
    assert shown == {"faq": "policy_without_topic", "service": None}


# --- who may --------------------------------------------------------------------------


async def test_any_member_reads_and_only_the_owner_and_an_administrator_decide(
    salon: Salon, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    boss, other = salon.user, auth_users[1]
    made = [
        await add_one(salon, sessions, fact("service", price(name, 1)))
        for name in ("א", "ב", "ג", "ד")
    ]
    shown, seen = await read(salon), "?seen_updated_at=none"
    writing: list[tuple[str, Any]] = [
        (f"/proposals/{made[0]}/approve{seen}", None),
        (f"/proposals/{made[1]}/approve/service{seen}", {"name": "ב"}),
        (f"/proposals/{made[2]}/reject", None),
        ("/proposals/bulk-approve", {"proposal_ids": [made[3]]}),
    ]
    reading = ("/proposals", "/proposals/count")
    new = fact("service", price("ה", 1))
    left = everything(salon)

    async def all_refused(*expected: Any) -> None:
        for path, body in writing:
            assert refused(await salon.call("POST", path, body)) == expected
        with pytest.raises(AppError) as suggesting:
            await add(salon, sessions, new)
        assert (suggesting.value.status_code, suggesting.value.code) == expected[:2]
        assert everything(salon) == left

    salon.user = other
    await all_refused(404, "not_found", [])
    for path in reading:
        assert refused(await salon.call("GET", path)) == (404, "not_found", [])
        signed_out = await salon.http.get(f"/v1/businesses/{salon.id}{path}")
        assert refused(signed_out) == (401, "unauthenticated", [])
    for path, body in writing:
        url = f"/v1/businesses/{salon.id}{path}"
        signed_out = await salon.http.post(url, json=body)
        assert refused(signed_out) == (401, "unauthenticated", [])
    salon.target.sql(
        "insert into public.business_members (business_id, user_id, role) "
        f"values ('{salon.id}', '{other.id}', 'viewer')"
    )
    for role in ("viewer", "operator", "administrator"):
        salon.target.sql(
            f"update public.business_members set role = '{role}' "
            f"where business_id = '{salon.id}' and user_id = '{other.id}'"
        )
        assert await read(salon) == shown
        assert await count(salon) == 4
        if role != "administrator":
            await all_refused(403, "forbidden", [])
    for path, body in writing:
        assert (await salon.call("POST", path, body)).is_success
    assert len((await add(salon, sessions, new)).added) == 1
    assert {row["decided_by"] for row in proposals(salon)} == {None, str(other.id)}
    salon.user = boss
    assert len(await waiting(salon)) == 1
