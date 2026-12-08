"""The sample suggestions of `make demo-proposals` (T201 step 4), hermetic: that each
case the file claims to be is that, by the rules `proposals` itself uses on the demo
salon's own data. What the command does to a database is
`tests/integration/test_demo_salon.py`."""

import datetime
import importlib.util
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Any

from aibos_api.modules.brain.models import (
    FIRST_DATE,
    LAST_DATE,
    Entry,
    EntryKind,
    ServiceEntry,
)
from aibos_api.modules.brain.service import TABLES, entry_of
from aibos_api.modules.proposals.entries import match_key
from aibos_api.modules.proposals.rules import (
    BulkBlock,
    KnownEntries,
    Suggested,
    disagreements,
    duplicates,
    foresee,
    similar_names,
)
from aibos_api.modules.proposals.suggest import Confidence, DateKind, Suggestion

ROOT = Path(__file__).resolve().parents[3]
TODAY = datetime.date(2026, 12, 4)


def load_script() -> Any:
    spec = importlib.util.spec_from_file_location(
        "demo_salon", ROOT / "scripts/demo_salon.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["demo_salon"] = module
    spec.loader.exec_module(module)
    return module


demo_salon: Any = load_script()
RAW = json.loads(demo_salon.SUGGESTIONS_FILE.read_text(encoding="utf-8"))
CASES: list[str] = [item["case"] for item in RAW["suggestions"]]


def salon_entries() -> KnownEntries:
    """The demo salon as the Brain would hold it, read through the same models."""
    found: dict[EntryKind, list[Entry]] = {kind: [] for kind in TABLES}
    for data in demo_salon.load_demo().entries:
        kind = next(k for k, spec in TABLES.items() if spec.data is type(data))
        spec = TABLES[kind]
        row = {
            **data.model_dump(),
            "source": "owner",
            "updated_at": datetime.datetime(2026, 12, 4, tzinfo=datetime.UTC),
            **({"id": uuid.uuid4()} if spec.keyed_by_id else {}),
        }
        found[kind].append(entry_of(spec, row))
    return KnownEntries(found)


def waiting() -> list[Suggested]:
    """As `suggest` would store them: the key and the stated fields."""
    return [
        Suggested(
            id=uuid.uuid4(),
            kind=one.kind,
            entry_id=None,
            match_key=match_key(one.kind, one.fields),
            fields=one.fields,
        )
        for one in demo_salon.load_suggestions(TODAY)
    ]


def of_case(every: list[Suggested], name: str) -> list[Suggested]:
    return [one for one, case in zip(every, CASES, strict=True) if case == name]


def test_the_file_has_about_a_dozen_and_every_one_is_a_valid_suggestion() -> None:
    suggestions = demo_salon.load_suggestions(TODAY)
    assert len(suggestions) == 15
    assert set(CASES) == {
        "near_name",
        "found_twice",
        "new_service",
        "filled_field",
        "replaced_price",
        "sources_differ",
        "new_policy",
        "new_staff",
        "new_faq",
        "dated_day",
    }
    assert all(isinstance(one, Suggestion) for one in suggestions)


def test_every_case_is_what_it_claims_by_the_rules_on_the_demo_salon() -> None:
    known = salon_entries()
    every = waiting()
    differ = disagreements(known, every)
    same = duplicates(known, every)
    near = similar_names(known, every)
    for one in every:
        assert not known.says(one)  # none is what the Brain already holds

    def own_blocks(one: Suggested) -> tuple[BulkBlock, ...]:
        return foresee(known, one).blocks

    def fits_bulk(one: Suggested) -> bool:
        return not own_blocks(one) and not differ[one.id] and not near[one.id]

    # Whole, new, alone: a new service, a staff member, a question, two policy topics,
    # a dated day. Each is a new entry in the Brain.
    for name in ("new_service", "new_staff", "new_faq", "new_policy", "dated_day"):
        for one in of_case(every, name):
            assert known.target(one).entry is None, name
            assert foresee(known, one).result is not None, name
            assert fits_bulk(one), name
    assert [len(of_case(every, n)) for n in ("new_staff", "new_faq", "dated_day")] == [
        1
    ] * 3
    assert len(of_case(every, "new_policy")) == 2
    topics = {one.fields["topic"] for one in of_case(every, "new_policy")}
    assert topics == {"sensitivity_test", "product_returns"}  # the salon has neither

    # A field not known now, filled: the entry is there, no value is replaced.
    (filled,) = of_case(every, "filled_field")
    entry = known.target(filled).entry
    assert isinstance(entry, ServiceEntry) and entry.description is None
    assert fits_bulk(filled) and filled.changes["description"]

    # One known price replaced: decided alone, with before and after.
    (replaced,) = of_case(every, "replaced_price")
    old = known.target(replaced).entry
    assert isinstance(old, ServiceEntry) and old.price_amount is not None
    assert str(old.price_amount) != replaced.changes["price_amount"]
    assert own_blocks(replaced) == (BulkBlock.REPLACES_VALUE,)

    # Two sources, one thing, two values: neither is in bulk, each names the other.
    one, other = of_case(every, "sources_differ")
    assert one.match_key == other.match_key and known.target(one).entry is None
    assert (one.changes["price_kind"], other.changes["price_kind"]) == ("fixed", "from")
    assert differ[one.id] == [other.id] and differ[other.id] == [one.id]
    assert not own_blocks(one) and not own_blocks(other)
    assert not fits_bulk(one) and not fits_bulk(other)

    # A near name of the Brain's (T209): no entry of its own name, so it is a new
    # entry unless the owner links it; the screen asks "maybe the same?" and it is
    # never in bulk.
    (close,) = of_case(every, "near_name")
    assert known.target(close).entry is None and not differ[close.id]
    assert [(n.type, n.name) for n in near[close.id]] == [("entry", "תספורת גבר")]
    assert not own_blocks(close) and not fits_bulk(close)

    # The same fact in both sources (T209): one line, decided together, fit for bulk.
    first, second = of_case(every, "found_twice")
    assert first.match_key == second.match_key and known.target(first).entry is None
    assert same[first.id] == [second.id] and same[second.id] == [first.id]
    assert not differ[first.id] and not near[first.id]
    assert fits_bulk(first) and fits_bulk(second)
    assert all(not same[one.id] for one in every if one not in (first, second))

    # At least six may go together; the only ones that may not are those four.
    assert sum(fits_bulk(one) for one in every) >= 6
    assert {one.id for one in every if not fits_bulk(one)} == {
        replaced.id,
        one.id,
        other.id,
        close.id,
    }


def test_the_dated_day_is_inside_the_brains_limits_and_on_the_day_it_says() -> None:
    (day,) = of_case(waiting(), "dated_day")
    on_date = datetime.date.fromisoformat(day.fields["on_date"])
    assert FIRST_DATE <= on_date <= LAST_DATE
    # Erev Yom Kippur 5788: the day before the salon's own Yom Kippur (Monday
    # 2027-10-11, checked against Hebcal). A fixed date: a computed one would be a new
    # suggestion on every other day it is run.
    assert on_date == datetime.date(2027, 10, 10) and on_date.strftime("%A") == "Sunday"
    assert day.fields["is_closed"] is False and day.fields["closes_at"] == "14:00"


def test_the_sample_leaves_alone_what_the_demo_and_the_evals_depend_on() -> None:
    yaml: Any = importlib.import_module("yaml")  # untyped, as `run_evals` reads it
    cases = yaml.safe_load(
        (ROOT / "packages/eval-datasets/receptionist.he.yaml").read_text("utf-8")
    )
    protected: set[tuple[str, str]] = set()
    for case in cases:
        for section, name in case["expect"].get("facts", []):
            kind = {"services": "service", "policies": "policy", "faqs": "faq"}.get(
                section, section
            )
            protected.add((kind, name))
    price_change = demo_salon.load_demo().price_change.service
    protected |= {
        ("service", price_change),  # raised by `make demo-versions`
        ("service", "תוספות שיער"),  # no price on purpose: guide and evals
        ("policy", "refunds"),  # unknown on purpose: guide and evals
        ("policy", "pets"),  # the guide's fourth conversation
        ("policy", "gift_vouchers"),
    }
    assert ("service", price_change) in protected and len(protected) >= 8
    for one in waiting():
        names = ("name", "topic", "question")
        name = next((one.fields[f] for f in names if f in one.fields), None)
        assert (one.kind.value, name) not in protected, name
        assert one.kind is not EntryKind.HOURS or "weekday" not in one.fields


def test_the_sources_are_sample_ones_and_vary_the_way_real_ones_do() -> None:
    suggestions = demo_salon.load_suggestions(TODAY)
    host = RAW["sources"]["site"]["source_name"]
    assert re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)*\.example", host)
    for one in suggestions:
        place = one.source_place or ""
        if one.source.value == "website":
            assert one.source_name == host
            assert place == "" or place.startswith(f"https://{host}/")
    for one in suggestions:  # the day read is today; a document keeps its own date
        if one.source_date_kind is DateKind.READ:
            assert one.source_date == TODAY
        if one.source_date_kind is DateKind.DOCUMENT:
            assert one.source_date == datetime.date(2026, 11, 1)
    assert {one.source.value for one in suggestions} == {"website", "file"}
    assert {one.confidence for one in suggestions} == {
        Confidence.HIGH,
        Confidence.CHECK,
        None,
    }
    assert {one.source_date_kind for one in suggestions} == {
        DateKind.READ,
        DateKind.DOCUMENT,
        None,
    }
    assert any(one.quote is None for one in suggestions)
    assert any((one.source_place or "").startswith("עמוד ") for one in suggestions)
    assert any(one.source_place is None for one in suggestions)


def test_the_sample_is_hebrew_text() -> None:
    hebrew = re.compile("[א-ת]")
    for one in demo_salon.load_suggestions(TODAY):
        texts = [v for v in one.fields.values() if isinstance(v, str)]
        assert any(hebrew.search(t) for t in texts), one.fields
        assert one.quote is None or hebrew.search(one.quote)
