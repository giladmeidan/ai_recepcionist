"""Settling a disagreement (T209 step 1): the same fact found twice, a near name, the
link ("זה אותו שירות"), the settle of a set of suggestions about one fact, and the
count, through HTTP on a throwaway database.

The pure rules (`duplicates`, `similar_names`, the amounts) are proved in
`apps/api/tests/test_suggestion_rules.py` and `test_similar_names.py`; the table's own
checks are `test_proposals.py`'s; a wrong business is also the tenant-isolation suite's.
Here: what the routes answer, what is written together, and that a refusal writes
nothing."""

import datetime
from collections.abc import Iterator, Sequence
from typing import Any, Literal

import httpx
import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.audit.service import record
from aibos_api.modules.proposals import review

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Json, Salon, http, refused, salon
from tests.integration.test_businesses import AuthUsers, throwaway
from tests.integration.test_owner_changes import everything, fill, proposals
from tests.integration.test_suggestions import (
    FILE,
    add,
    add_one,
    bulk,
    count,
    fact,
    price,
    reasons,
    stored,
    waiting,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t209c_"
CSV = {"source": "file", "source_name": "מחירון.csv", "source_place": "שורה 4"}
Seen = str | None | Literal["shown"]


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t209c_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


# --- helpers --------------------------------------------------------------------------


async def decide(
    salon: Salon,
    proposal: Any,
    also: Sequence[Any] = (),
    *,
    seen: Seen = "shown",
    edited: tuple[str, Json] | None = None,
    ok: int | None = None,
) -> httpx.Response:
    """Approve `proposal` and close `also`, with what the list shows now (or `seen`)."""
    if seen == "shown":
        before = (await waiting(salon))[str(proposal)]["before"]
        seen = before and before["updated_at"]
    query = httpx.QueryParams(
        [("seen_updated_at", seen or "none"), *[("also_close", str(i)) for i in also]]
    )
    path = f"/proposals/{proposal}/approve" + (f"/{edited[0]}" if edited else "")
    return await salon.call(
        "POST", f"{path}?{query}", edited[1] if edited else None, ok=ok
    )


async def keep_brain(
    salon: Salon,
    proposal: Any,
    also: list[Any],
    *,
    seen: Seen = "shown",
    ok: Any = None,
) -> httpx.Response:
    """Reject all of them: "keep what is in the Brain"."""
    if seen == "shown":
        before = (await waiting(salon))[str(proposal)]["before"]
        seen = before and before["updated_at"]
    query = httpx.QueryParams(
        [("seen_updated_at", seen or "none"), *[("also_close", str(i)) for i in also]]
    )
    return await salon.call("POST", f"/proposals/{proposal}/reject?{query}", ok=ok)


async def link(salon: Salon, proposal: Any, **to: Any) -> httpx.Response:
    body = {name: str(one) for name, one in to.items()}
    return await salon.call("POST", f"/proposals/{proposal}/link", body)


def statuses(salon: Salon) -> dict[str, str]:
    return {
        row["id"]: row["status"] for row in proposals(salon) if row["source"] != "owner"
    }


def names(salon: Salon, ids: dict[str, Any]) -> dict[str, str]:
    """Each suggestion's status by the name this test gave it."""
    now = statuses(salon)
    return {name: now[str(one)] for name, one in ids.items()}


def audit(salon: Salon, action: str) -> list[Json]:
    return [payload for found, payload in salon.events() if found == action]


async def disagreement(salon: Salon, sessions: SessionFactory) -> dict[str, Any]:
    """The Brain says "תספורת" 120 (`fill`); three sources say 140, 150, 140 again."""
    fill(salon)
    one, other, again = (
        await add(
            salon,
            sessions,
            fact("service", price("תספורת", 140)),
            fact("service", price("תספורת", 150), **FILE),
            fact("service", price("תספורת", 140), **CSV),
        )
    ).added
    return {"a": one, "b": other, "dup": again}


# --- the same fact twice ----------------------------------------------------------


async def test_the_same_fact_from_three_places_is_one_line_decided_together(
    salon: Salon, sessions: SessionFactory
) -> None:
    pdf = fact("service", price("צבע", 300), **FILE)
    site = fact("service", price("צבע", 300))
    csv = fact("service", price("צבע", 300), **CSV)
    other = fact("service", price("פן", 100))
    a, b, c, lone = (await add(salon, sessions, pdf, site, csv, other)).added
    shown = await waiting(salon)
    assert {i: set(one["same_as"]) for i, one in shown.items()} == {
        str(a): {str(b), str(c)},
        str(b): {str(a), str(c)},
        str(c): {str(a), str(b)},
        str(lone): set(),
    }
    assert all(one["disagrees_with"] == [] for one in shown.values())
    # Four waiting, three facts.
    assert await count(salon) == 2
    # Alone: approving one of them with the others it was shown with.
    events = len(salon.events())
    await decide(salon, a, [b, c], ok=204)
    assert [s["name"] for s in (await salon.brain())["services"]] == ["צבע"]
    assert names(salon, {"a": a, "b": b, "c": c, "lone": lone}) == {
        "a": "approved",
        "b": "approved",
        "c": "approved",
        "lone": "proposed",
    }
    made = [found for found, _ in salon.events()[events:]]
    assert made.count("brain_entry.created") == 1
    assert made.count("proposal.approved") == 3
    # The second and third changed nothing: they say what the entry says.
    for one in (b, c):
        row = stored(salon, str(one))
        assert row["before"] == row["after"] == stored(salon, str(a))["after"]
    assert [one["changed"] for one in audit(salon, "proposal.approved")] == [
        True,
        False,
        False,
    ]
    assert await count(salon) == 1


async def test_the_same_fact_in_bulk_leaves_one_entry_and_a_rejection_closes_all(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    a, b = (
        await add(
            salon,
            sessions,
            fact("service", price("צבע", 300), **FILE),
            fact("service", price("צבע", 300), **CSV),
        )
    ).added
    answer = await bulk(salon, a, b)
    assert (answer["approved"], answer["not_approved"]) == ([str(a), str(b)], [])
    assert [s["name"] for s in (await salon.brain())["services"]] == ["צבע", "תספורת"]
    # Rejecting one line rejects every source of it, and the Brain is not touched.
    c, d = (
        await add(
            salon,
            sessions,
            fact("service", price("פן", 100), **FILE),
            fact("service", price("פן", 100), **CSV),
        )
    ).added
    left = (await salon.brain())["services"]
    await keep_brain(salon, c, [d], seen=None, ok=204)
    assert names(salon, {"c": c, "d": d}) == {"c": "rejected", "d": "rejected"}
    assert (await salon.brain())["services"] == left
    assert {row["decided_by"] for row in proposals(salon)[-2:]} == {str(salon.user.id)}
    assert [one["chosen"] for one in audit(salon, "proposal.rejected")] == ["none"] * 2
    assert await count(salon) == 0


# --- near names -----------------------------------------------------------------------


async def test_a_near_name_is_asked_about_and_is_never_approved_in_bulk(
    salon: Salon, sessions: SessionFactory
) -> None:
    fill(salon)
    men = (
        await salon.call("POST", "/brain/services", price("תספורת גבר", 90), ok=201)
    ).json()
    near, far, hue, hues = (
        await add(
            salon,
            sessions,
            fact("service", price("תספורת גברים", 80)),
            fact("service", price("תספורת ילדים", 60)),
            fact("service", price("גוון", 200)),
            fact("service", price("גוונים", 200), **FILE),
        )
    ).added
    shown = await waiting(salon)
    similar = {
        i: [(s["type"], s["id"], s["name"]) for s in v["similar"]]
        for i, v in shown.items()
    }
    assert similar == {
        str(near): [("entry", men["id"], "תספורת גבר")],
        str(far): [],
        str(hue): [("suggestion", str(hues), "גוונים")],
        str(hues): [("suggestion", str(hue), "גוון")],
    }
    assert [shown[str(i)]["blocks"] for i in (near, far, hue, hues)] == [
        ["similar_name"],
        [],
        ["similar_name"],
        ["similar_name"],
    ]
    # Near is not the same: the entry is not what the suggestion is about.
    assert shown[str(near)]["entry_id"] is None and shown[str(near)]["before"] is None
    answer = await bulk(salon, near, far, hue, hues)
    assert answer["approved"] == [str(far)]
    assert reasons(answer) == {
        str(near): "similar_name",
        str(hue): "similar_name",
        str(hues): "similar_name",
    }
    assert {s["name"] for s in (await salon.brain())["services"]} >= {
        "תספורת גבר",
        "תספורת ילדים",
    }
    assert "תספורת גברים" not in {s["name"] for s in (await salon.brain())["services"]}
    # Alone, it is decided by a person: as a new entry.
    await decide(salon, near, ok=204)
    assert "תספורת גברים" in {s["name"] for s in (await salon.brain())["services"]}


async def test_a_name_near_one_is_asked_only_of_a_service_or_an_employee(
    salon: Salon, sessions: SessionFactory
) -> None:
    salon.target.sql(
        "insert into public.faqs (business_id, source, question, answer) "
        f"values ('{salon.id}', 'owner', 'יש חניה?', 'כן')"
    )
    ask, ruth, ruths = (
        await add(
            salon,
            sessions,
            fact("faq", {"question": "יש חניה", "answer": "לא"}),
            fact("employee", {"name": "רות", "role": "צבעית"}),
            fact("employee", {"name": "הרות", "role": "צבעית"}, **FILE),
        )
    ).added
    shown = await waiting(salon)
    assert shown[str(ask)]["similar"] == []
    assert [s["id"] for s in shown[str(ruth)]["similar"]] == [str(ruths)]
    assert shown[str(ask)]["blocks"] == []


# --- the link -------------------------------------------------------------------------


async def test_linking_a_near_suggestion_to_an_entry_makes_it_a_conflict_about_it(
    salon: Salon, sessions: SessionFactory
) -> None:
    men = (
        await salon.call("POST", "/brain/services", price("תספורת גבר", 90), ok=201)
    ).json()
    made = await add_one(salon, sessions, fact("service", price("תספורת גברים", 80)))
    events = len(salon.events())
    await salon.call("POST", f"/proposals/{made}/link", {"entry_id": men["id"]}, ok=204)
    row = stored(salon, made)
    assert (row["entry_id"], row["match_key"], row["status"]) == (
        men["id"],
        "תספורת גבר",
        "proposed",
    )
    assert row["suggested"] == fact("service", price("תספורת גברים", 80)).fields
    ((action, payload),) = salon.events()[events:]
    assert (action, payload) == (
        "proposal.linked",
        {"kind": "service", "to": "entry", "target_id": men["id"]},
    )
    shown = (await waiting(salon))[made]
    assert (shown["entry_id"], shown["similar"]) == (men["id"], [])
    assert shown["before"]["name"] == "תספורת גבר"
    assert shown["after"]["name"] == "תספורת גבר"
    assert shown["after"]["price_amount"] == "80.00"
    assert shown["blocks"] == ["replaces_value"]
    # It never renames.
    await decide(salon, made, ok=204)
    (service,) = (await salon.brain())["services"]
    assert (service["id"], service["name"], service["price_amount"]) == (
        men["id"],
        "תספורת גבר",
        "80.00",
    )
    assert [found for found, _ in salon.events()[events:]] == [
        "proposal.linked",
        "brain_entry.updated",
        "proposal.approved",
    ]


async def test_linking_to_another_suggestion_moves_it_onto_that_key(
    salon: Salon, sessions: SessionFactory
) -> None:
    one, other, same = (
        await add(
            salon,
            sessions,
            fact("employee", {"name": "דנה", "role": "מעצבת"}),
            fact("employee", {"name": "דנית", "role": "צבעית"}, **FILE),
            fact("employee", {"name": "דנה", "role": "מעצבת"}, **FILE),
        )
    ).added
    # Not near; the person says so anyway, and "same" is a duplicate of "one".
    assert (await waiting(salon))[str(other)]["similar"] == []
    await link(salon, other, proposal_id=str(one))
    (payload,) = audit(salon, "proposal.linked")
    assert payload == {"kind": "employee", "to": "suggestion", "target_id": str(one)}
    assert stored(salon, str(other))["match_key"] == "דנה"
    shown = await waiting(salon)
    assert set(shown[str(other)]["disagrees_with"]) == {str(one), str(same)}
    assert shown[str(one)]["same_as"] == [str(same)]
    assert shown[str(one)]["blocks"] == ["suggestions_differ"]
    assert await count(salon) == 2


@pytest.mark.parametrize(
    ("kind", "fields"),
    [
        ("hours", {"weekday": 2, "is_closed": True}),
        ("policy", {"topic": "pets", "statement": "x"}),
        ("faq", {"question": "יש חניה?", "answer": "כן"}),
        ("location", {"street": "הרצל 1"}),
        ("preferences", {"greeting": "שלום!"}),
    ],
)
async def test_only_a_service_or_an_employee_can_be_linked(
    kind: str, fields: Json, salon: Salon, sessions: SessionFactory
) -> None:
    source = "interview" if kind == "preferences" else "website"
    made = await add_one(salon, sessions, fact(kind, fields, source=source))
    left = everything(salon)
    answer = await link(salon, made, entry_id="00000000-0000-4000-8000-000000000001")
    assert refused(answer)[:2] == (422, "validation_error")
    assert everything(salon) == left


async def test_a_link_that_is_refused_writes_nothing(
    salon: Salon, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    stranger = Salon(salon.http, salon.target, auth_users[1], "owner")
    ours, other, decided, a_day = (
        await add(
            salon,
            sessions,
            fact("service", price("תספורת גברים", 80)),
            fact("service", price("צבע", 300)),
            fact("service", price("פן", 100)),
            fact("hours", {"weekday": 2, "is_closed": True}),
        )
    ).added
    theirs = await add_one(stranger, sessions, fact("service", price("צבע", 1)))
    mine = (
        await salon.call("POST", "/brain/services", price("תספורת גבר", 90), ok=201)
    ).json()
    worker = (
        await salon.call("POST", "/brain/employees", {"name": "דנה"}, ok=201)
    ).json()
    foreign = (
        await stranger.call("POST", "/brain/services", price("תספורת גבר", 90), ok=201)
    ).json()
    await salon.call("POST", f"/proposals/{decided}/reject", ok=204)
    left = everything(salon), everything(stranger)
    none = "00000000-0000-4000-8000-000000000001"

    async def refusal(body: Json, proposal: Any = ours) -> tuple[int, str]:
        return refused(await link(salon, proposal, **body))[:2]

    not_found = (404, "not_found")
    # An entry or suggestion that is not of the kind, not here, or not there.
    assert await refusal({"entry_id": none}) == not_found
    assert await refusal({"entry_id": worker["id"]}) == not_found
    assert await refusal({"entry_id": foreign["id"]}) == not_found
    assert await refusal({"proposal_id": none}) == not_found
    assert await refusal({"proposal_id": theirs}) == not_found
    assert await refusal({"proposal_id": a_day}) == not_found
    assert await refusal({"entry_id": mine["id"]}, proposal=none) == not_found
    assert await refusal({"entry_id": mine["id"]}, proposal=theirs) == not_found
    # An owner's change is not a suggestion.
    (changed,) = [r["id"] for r in proposals(salon) if r["source"] == "owner"][:1]
    assert await refusal({"entry_id": mine["id"]}, proposal=changed) == not_found
    # Decided: the suggestion, or the one it would be linked onto.
    decided_error = refused(await link(salon, decided, entry_id=mine["id"]))
    assert decided_error == (409, "proposal_decided", [([], "rejected")])
    assert await refusal({"proposal_id": decided}) == (409, "proposal_decided")
    # Both, neither, itself.
    both = {"entry_id": mine["id"], "proposal_id": str(other)}
    assert await refusal(both) == (422, "validation_error")
    assert await refusal({}) == (422, "validation_error")
    assert await refusal({"proposal_id": str(ours)}) == (422, "validation_error")
    assert (everything(salon), everything(stranger)) == left
    # A viewer reads and does not link; a stranger finds nothing.
    salon.target.sql(
        "insert into public.business_members (business_id, user_id, role) "
        f"values ('{salon.id}', '{auth_users[1].id}', 'viewer')"
    )
    salon.user = auth_users[1]
    assert await refusal({"entry_id": mine["id"]}) == (403, "forbidden")
    assert (everything(salon), everything(stranger)) == left


# --- settling -------------------------------------------------------------------------


async def test_picking_a_suggestion_approves_it_and_closes_the_others_it_was_shown(
    salon: Salon, sessions: SessionFactory
) -> None:
    ids = await disagreement(salon, sessions)
    late = await add_one(
        salon,
        sessions,
        fact("service", price("תספורת", 160), **FILE | {"source_place": "עמוד 9"}),
    )
    shown = await waiting(salon)
    assert set(shown[str(ids["a"])]["same_as"]) == {str(ids["dup"])}
    assert set(shown[str(ids["a"])]["disagrees_with"]) >= {str(ids["b"])}
    events = len(salon.events())
    await decide(salon, ids["b"], [ids["a"], ids["dup"]], ok=204)
    (service,) = [s for s in (await salon.brain())["services"] if s["name"] == "תספורת"]
    assert (service["price_amount"], service["source"]) == ("150.00", "file")
    assert names(salon, {**ids, "late": late}) == {
        "a": "rejected",
        "b": "approved",
        "dup": "rejected",
        "late": "proposed",  # it arrived after the page was drawn: not named
    }
    rows = {r["id"]: r for r in proposals(salon)}
    for one in (ids["a"], ids["dup"]):
        assert rows[str(one)]["decided_by"] == str(salon.user.id)
        assert rows[str(one)]["after"] is None
    settled = salon.events()[events:]
    assert [found for found, _ in settled] == [
        "brain_entry.updated",
        "proposal.approved",
        "proposal.rejected",
        "proposal.rejected",
    ]
    assert [payload.get("chosen") for found, payload in settled[1:]] == [
        str(ids["b"])
    ] * 3
    assert await count(salon) == 1


async def test_picking_a_value_that_others_state_too_approves_those_without_a_change(
    salon: Salon, sessions: SessionFactory
) -> None:
    ids = await disagreement(salon, sessions)
    await decide(salon, ids["a"], [ids["b"], ids["dup"]], ok=204)
    assert names(salon, ids) == {"a": "approved", "b": "rejected", "dup": "approved"}
    row = stored(salon, str(ids["dup"]))
    assert row["before"] == row["after"] == stored(salon, str(ids["a"]))["after"]
    assert row["after"]["price_amount"] == "140.00"
    assert [p["changed"] for p in audit(salon, "proposal.approved")] == [True, False]


async def test_keeping_what_is_in_the_brain_rejects_them_all_if_the_entry_is_as_shown(
    salon: Salon, sessions: SessionFactory
) -> None:
    ids = await disagreement(salon, sessions)
    brain, left = await salon.brain(), everything(salon)
    (service,) = [s for s in brain["services"] if s["name"] == "תספורת"]
    # The entry changed since the page was drawn.
    await salon.call(
        "PUT", f"/brain/services/{service['id']}", price("תספורת", 125), ok=200
    )
    left = everything(salon)
    stale = await keep_brain(
        salon, ids["a"], [ids["b"], ids["dup"]], seen=service["updated_at"]
    )
    assert refused(stale) == (409, "proposal_changed", [])
    assert everything(salon) == left
    await keep_brain(salon, ids["a"], [ids["b"], ids["dup"]], ok=204)
    assert set(names(salon, ids).values()) == {"rejected"}
    assert [p["chosen"] for p in audit(salon, "proposal.rejected")] == ["none"] * 3
    (now,) = [s for s in (await salon.brain())["services"] if s["name"] == "תספורת"]
    assert now["price_amount"] == "125.00"


async def test_another_value_edited_by_the_owner_settles_the_set_the_same_way(
    salon: Salon, sessions: SessionFactory
) -> None:
    ids = await disagreement(salon, sessions)
    agrees = await add_one(
        salon, sessions, fact("service", price("תספורת", 160), source="interview")
    )
    typed = price("תספורת", 160)
    await decide(
        salon,
        ids["a"],
        [ids["b"], ids["dup"], agrees],
        edited=("service", typed),
        ok=204,
    )
    (service,) = [s for s in (await salon.brain())["services"] if s["name"] == "תספורת"]
    assert (service["price_amount"], service["source"]) == ("160.00", "owner")
    assert names(salon, {**ids, "agrees": agrees}) == {
        "a": "approved",  # the one the edit page was opened from
        "b": "rejected",
        "dup": "rejected",
        "agrees": "approved",  # it says what the entry says now
    }
    assert [p.get("chosen") for p in audit(salon, "proposal.rejected")] == [
        str(ids["a"])
    ] * 2


async def test_a_settle_that_is_refused_writes_nothing(
    salon: Salon, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    ids = await disagreement(salon, sessions)
    stranger = Salon(salon.http, salon.target, auth_users[1], "owner")
    theirs = await add_one(stranger, sessions, fact("service", price("תספורת", 1)))
    day = await add_one(
        salon, sessions, fact("hours", {"weekday": 2, "is_closed": True})
    )
    gone = await add_one(salon, sessions, fact("service", price("פן", 100)))
    await salon.call("POST", f"/proposals/{gone}/reject", ok=204)
    await salon.call("PUT", "/brain/location", {"city": "חיפה"}, ok=200)
    (owners,) = [r["id"] for r in proposals(salon) if r["source"] == "owner"][:1]
    left = everything(salon), everything(stranger)
    a, b = ids["a"], ids["b"]
    none = "00000000-0000-4000-8000-000000000001"

    async def refusal(also: list[Any], **more: Any) -> Any:
        return refused(await decide(salon, a, also, **more))

    for also in ([theirs], [none], [owners], [day]):
        assert (await refusal([b, *also]))[:2] == (404, "not_found")
    assert await refusal([b, gone]) == (409, "proposal_decided", [([], "rejected")])
    assert (await refusal([b], seen="2020-01-01T00:00:00+00:00"))[:2] == (
        409,
        "proposal_changed",
    )
    assert (await refusal([b], seen=None))[:2] == (409, "proposal_changed")
    # Itself, twice, and a decided one that is chosen: its own errors.
    assert refused(await decide(salon, gone, [b], seen=None))[:2] == (
        409,
        "proposal_decided",
    )
    assert refused(await decide(salon, none, [b], seen=None))[:2] == (404, "not_found")
    assert refused(await keep_brain(salon, a, [theirs]))[:2] == (404, "not_found")
    assert (everything(salon), everything(stranger)) == left
    # A viewer sees the suggestions and decides nothing.
    salon.target.sql(
        "insert into public.business_members (business_id, user_id, role) "
        f"values ('{salon.id}', '{auth_users[1].id}', 'viewer')"
    )
    salon.user = auth_users[1]
    assert (await refusal([b]))[:2] == (403, "forbidden")
    assert refused(await keep_brain(salon, a, [b]))[:2] == (403, "forbidden")
    assert (everything(salon), everything(stranger)) == left


async def test_a_settle_that_fails_part_way_keeps_nothing(
    salon: Salon, sessions: SessionFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = await disagreement(salon, sessions)
    (service,) = [s for s in (await salon.brain())["services"] if s["name"] == "תספורת"]
    seen = datetime.datetime.fromisoformat(service["updated_at"])
    left = everything(salon)
    calls = 0

    async def third_fails(*args: Any, **more: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("the audit write failed")
        await record(*args, **more)

    monkeypatch.setattr(review, "record", third_fails)
    async with scope(sessions, salon.user.id) as session:
        with pytest.raises(RuntimeError, match="audit"):
            await review.approve(
                session, salon.id, ids["b"], seen, settle=[ids["a"], ids["dup"]]
            )
    assert calls == 3
    assert everything(salon) == left


async def test_a_set_that_differs_is_never_approved_in_bulk(
    salon: Salon, sessions: SessionFactory
) -> None:
    a, b, c = (
        await add(
            salon,
            sessions,
            fact("service", price("צבע", 300)),
            fact("service", price("צבע", 350), **FILE),
            fact("service", price("צבע", 350), **CSV),
        )
    ).added
    left = everything(salon)
    answer = await bulk(salon, a, b, c)
    assert answer["approved"] == []
    assert reasons(answer) == dict.fromkeys(map(str, (a, b, c)), "suggestions_differ")
    assert everything(salon) == left
    assert await count(salon) == 2  # 350 twice is one line


# --- a description that says another price (retro P2) ------------------------------


async def test_a_description_with_another_amount_is_a_warning_and_never_a_block(
    salon: Salon, sessions: SessionFactory
) -> None:
    said = fact("service", price("תספורת", 80, description="כולל פן בתוספת 50 ש״ח"))
    agrees = fact("service", price("פן", 80, description="במחיר 80 ש״ח"))
    quiet = fact("service", {"name": "צבע", "description": "בתוספת 50 ש״ח"})
    a, b, c = (await add(salon, sessions, said, agrees, quiet)).added
    shown = await waiting(salon)
    assert shown[str(a)]["price_warning"] == {"described": "50", "price": "80.00"}
    assert shown[str(b)]["price_warning"] is None
    assert shown[str(c)]["price_warning"] is None
    assert shown[str(a)]["blocks"] == []
    answer = await bulk(salon, a, b)
    assert answer["approved"] == [str(a), str(b)]
