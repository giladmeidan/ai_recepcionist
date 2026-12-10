"""What a draft changes from the live version (T307): the pure diff of two documents."""

import copy
from typing import Any

from aibos_api.modules.snapshots.changes import Change, ChangeKind, diff_documents

Doc = dict[str, Any]

CUT = "00000000-0000-4000-8000-0000000000a1"
FRIDAY = "00000000-0000-4000-8000-0000000000b1"
FAQ = "00000000-0000-4000-8000-0000000000c1"


def live() -> Doc:
    return {
        "schema_version": 1,
        "business": {"name": "Salon", "category": "hair_salon", "time_zone": "UTC"},
        "location": {"source": "owner", "city": "Haifa", "phone": "04-1"},
        "hours": {
            "weekly": [
                {
                    "id": FRIDAY,
                    "source": "owner",
                    "day": "friday",
                    "is_closed": False,
                    "opens_at": "09:00",
                    "closes_at": "14:00",
                }
            ],
            "dates": [],
        },
        "services": [
            {
                "id": CUT,
                "source": "owner",
                "name": "Cut",
                "price": {"kind": "fixed", "amount": "100.00", "currency": "ILS"},
                "duration_minutes": 30,
            }
        ],
        "faqs": [
            {"id": FAQ, "source": "owner", "question": "Parking?", "answer": "Yes"}
        ],
        "preferences": {
            "source": "owner",
            "reply_length": "short",
            "languages": ["he"],
        },
    }


def rows(
    before: Doc | None, after: Doc
) -> list[tuple[str, str, str | None, str, Any, Any]]:
    changes = diff_documents(before, after)
    assert changes is not None
    return [
        (r.kind, r.section, r.item, r.field, r.before, r.after) for r in changes.rows
    ]


def test_before_the_first_publish_there_is_nothing_to_compare_with() -> None:
    assert diff_documents(None, live()) is None


def test_the_same_document_changes_nothing() -> None:
    changes = diff_documents(live(), copy.deepcopy(live()))
    assert changes is not None and changes.rows == []


def test_a_changed_closing_time_a_new_service_a_removed_faq_and_a_reply_length() -> (
    None
):
    draft = copy.deepcopy(live())
    draft["hours"]["weekly"][0]["closes_at"] = "13:00"
    draft["services"].append(
        {
            "id": "00000000-0000-4000-8000-0000000000a2",
            "source": "owner",
            "name": "Color",
            "description": None,
            "price": {"kind": "from", "amount": "300.00", "currency": "ILS"},
            "duration_minutes": 90,
        }
    )
    draft["faqs"] = []
    draft["preferences"]["reply_length"] = "detailed"
    assert rows(live(), draft) == [
        ("changed", "hours.weekly", "friday", "closes_at", "14:00", "13:00"),
        ("added", "services", "Color", "name", None, "Color"),
        ("added", "services", "Color", "price.kind", None, "from"),
        ("added", "services", "Color", "price.amount", None, "300.00"),
        ("added", "services", "Color", "price.currency", None, "ILS"),
        ("added", "services", "Color", "duration_minutes", None, "90"),
        ("removed", "faqs", "Parking?", "question", "Parking?", None),
        ("removed", "faqs", "Parking?", "answer", "Yes", None),
        ("changed", "preferences", None, "reply_length", "short", "detailed"),
    ]


def test_entries_are_matched_by_id_so_a_rename_is_one_changed_row() -> None:
    draft = copy.deepcopy(live())
    draft["services"][0]["name"] = "Haircut"
    draft["services"][0]["price"]["amount"] = "110.00"
    assert rows(live(), draft) == [
        ("changed", "services", "Haircut", "name", "Cut", "Haircut"),
        ("changed", "services", "Haircut", "price.amount", "100.00", "110.00"),
    ]


def test_dated_days_are_matched_by_date_and_a_list_of_words_is_one_text() -> None:
    before, draft = live(), copy.deepcopy(live())
    day = {"id": "x1", "source": "owner", "date": "2027-04-22", "is_closed": True}
    before["hours"]["dates"] = [day]
    draft["hours"]["dates"] = [{**day, "id": "x2", "is_closed": False}]
    draft["preferences"]["languages"] = ["he", "en"]
    assert rows(before, draft) == [
        ("changed", "hours.dates", "2027-04-22", "is_closed", "true", "false"),
        ("changed", "preferences", None, "languages", "he", "he, en"),
    ]


def test_a_one_row_section_that_appears_is_all_its_fields_added() -> None:
    before = live()
    del before["preferences"]
    found = rows(before, live())
    assert [(r[0], r[1], r[3]) for r in found] == [
        ("added", "preferences", "reply_length"),
        ("added", "preferences", "languages"),
    ]


def test_a_section_the_old_version_has_never_heard_of_is_still_compared() -> None:
    """A version-1 document against one of a later schema with an extra section."""
    draft = copy.deepcopy(live())
    draft["schema_version"] = 2
    draft["workflows"] = [{"id": "w1", "name": "Book", "enabled": True}]
    assert rows(live(), draft) == [
        ("added", "workflows", "Book", "name", None, "Book"),
        ("added", "workflows", "Book", "enabled", None, "true"),
    ]
    # And the other way round: the draft lacks it.
    assert [(r[0], r[1]) for r in rows(draft, live())] == [
        ("removed", "workflows"),
        ("removed", "workflows"),
    ]


def test_a_row_is_a_frozen_value() -> None:
    change = Change(
        kind=ChangeKind.ADDED, section="s", item=None, field="f", before=None, after="x"
    )
    assert change.model_dump()["kind"] == "added"
