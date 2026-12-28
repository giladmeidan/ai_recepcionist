"""The v2 engine runs on a template that is not the salon's (T233 step 7, criterion 16,
design 5.3 item 3 and 13.2): the code twin of the paper test.

An invented vertical (a property management company: two groups of its own, three
topics of its own, a noun of its own) drives the open-items block, the recorded rows,
the topic rendering, the groups a turn touched and both prompts; nothing in them may be
the salon's, and the v2 path never reads v1's `GROUP_OF` or `TOPICS` (they are poisoned
for the length of the test, and the v2 files are searched for the names). Pure: no
database, no model."""

import ast
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.brain.catalog import Catalog
from aibos_api.modules.brain.models import Brain, EntryKind
from aibos_api.modules.onboarding import agent, context, interview, prompts, question
from aibos_api.modules.onboarding.context import Exchange, RecordedRow
from aibos_api.modules.onboarding.prompts import Candidate
from aibos_api.modules.onboarding.said import InferredFact, Plan
from aibos_api.modules.proposals.reads import (
    Pending,
    PendingConflict,
    PendingItem,
)

SRC = Path(__file__).resolve().parents[1] / "src/aibos_api/modules/onboarding"
V2_FILES = ("agent.py", "reply.py", "context.py", "confirm.py")
NOUN = "a property management company"
SALON_WORDS = ("salon", "hair", "beauty", "barber")


def toy() -> Catalog:
    def need(
        rid: str, group: str, topic: str, tier: str = "critical"
    ) -> dict[str, Any]:
        return {
            "id": rid,
            "tier": tier,
            "group": group,
            "state": "discovery",
            "satisfied_by": {"field": rid},
            "source_usually_answers": False,
            "hint": f"Toy.{rid}.hint",
            "why": f"Toy.{rid}.why",
            "topic": topic,
        }

    return Catalog.model_validate(
        {
            "vertical": "property",
            "version": 1,
            "groups": [
                {"id": "office", "label": "Toy.office"},
                {"id": "tenants", "label": "Toy.tenants"},
            ],
            "discovery": {
                "business_noun": NOUN,
                "guidance": {
                    "office": "Where the management office is and how tenants call it.",
                    "tenants": "How tenants are treated: leases, notices and rent.",
                },
            },
            "kind_group": {
                "location": "office",
                "hours": "office",
                "service": "tenants",
                "employee": "office",
                "policy": "tenants",
                "faq": "tenants",
                "preferences": "office",
            },
            "confirmable": [
                {
                    "kind": "service",
                    "fields": ["price_kind", "price_amount"],
                    "only": {"price_kind": ["fixed"]},
                }
            ],
            "confirm": {
                "fields": {
                    "price_kind": {"silent": True},
                    "price_amount": {"label": "fee", "format": "money"},
                },
                "weekdays": ["sun", "mon", "tue", "wed", "thu", "fri", "sat"],
                "sources": {
                    "interview": "worked out",
                    "website": "from the site",
                    "file": "from the file",
                },
                "money": "EUR {}",
                "minutes": "{} min",
                "now": "now",
                "after": "after",
                "ask": "Approve?",
                "lead_in": "One item is waiting for you:",
                "approved": "Approved: {}.",
                "not_applied": "Not approved: something changed.",
                "offer_declined": "Fine, not approved.",
                "not_copied": "{day} is not recorded: {like} comes first.",
            },
            "requirements": [
                need("location.city", "office", "the town of the management office"),
                need("location.phone", "office", "the number tenants call"),
                need("location.website", "tenants", "the tenants' portal", "useful"),
            ],
        }
    )


TOY = toy()


@pytest.fixture
def poisoned(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """v1's salon tables answer to nobody on the v2 path: any read of them fails."""

    class Poison(dict[Any, Any]):
        def __getitem__(self, key: Any) -> Any:
            raise AssertionError(f"the v2 path read v1's table for {key!r}")

        def get(self, key: Any, default: Any = None) -> Any:
            raise AssertionError(f"the v2 path read v1's table for {key!r}")

    monkeypatch.setattr(interview, "GROUP_OF", Poison())
    monkeypatch.setattr(prompts, "TOPICS", Poison())
    monkeypatch.setattr(question, "TOPICS", Poison())
    yield


def test_the_topic_of_a_question_is_the_templates(poisoned: None) -> None:
    assert (
        context.question_about(TOY, "location.phone")
        == "(a question about the number tenants call)"
    )
    assert context.question_about(TOY, None) is None
    window = context.extract_window(
        [Exchange(1, "שלום", True, reply="WORDS", asked="location.city")], TOY
    )
    assert "agent: (a question about the town of the management office)" in window
    assert "WORDS" not in window


def test_the_groups_a_turn_touched_come_from_the_templates_kind_group(
    poisoned: None,
) -> None:
    said = Plan(inferred=[InferredFact(EntryKind.POLICY, {"topic": "x"})])
    assert agent.touched(said, TOY) == frozenset({"tenants"})
    said = Plan(inferred=[InferredFact(EntryKind.LOCATION, {"city": "x"})])
    assert agent.touched(said, TOY) == frozenset({"office"})


def test_the_open_items_and_the_recorded_rows_render_with_no_salon_word(
    poisoned: None,
) -> None:
    pending = Pending(
        items=(
            PendingItem(
                "location", None, {"city": "Haifa"}, "website", "mgmt.example", "Haifa"
            ),
        ),
        total=1,
        conflicts=(PendingConflict("location", None, ("city",)),),
    )
    items = context.open_items(
        pending,
        skipped=["location.website"],
        passed=[],
        missing_critical=2,
        previous=Exchange(1, "שלום", True, asked="location.city"),
    )
    assert "waiting for the owner's review (1)" in items
    assert "conflicts" in items and "important items still missing: 2" in items
    assert "put off by the owner: location.website" in items
    rows = [
        RecordedRow("r1", "said", "location", after={"city": "Haifa"}),
        RecordedRow("r2", "said", "location", after={"phone": "04-1234567"}),
    ]
    block = context.recorded_block(rows, hedged=1, refused=0, waiting=1)
    assert "r1 (said): location | city: Haifa" in block
    assert "unsure answers 1" in block
    for text in (items, block):
        assert not any(word in text.lower() for word in SALON_WORDS)
    assert [r.alias for r in rows] == context.aliases(2)
    assert [row.alias for row in context.grounding_rows(rows)] == ["r1", "r2"]


def test_both_prompts_take_their_noun_topics_and_groups_from_the_template(
    poisoned: None,
) -> None:
    brain = Brain(business_id=uuid.uuid4())
    extract = prompts.extract_request_v2(
        TOY, brain, [], context.question_about(TOY, "location.city"), None, "שלום"
    )
    reply = prompts.reply_request(
        TOY,
        brain,
        [],
        [Candidate("location.city", True), Candidate("location.website", False)],
        context.reply_window([], TOY),
        "(nothing open)",
        context.recorded_block([], hedged=0, refused=0, waiting=0),
        "שלום",
    )
    for request in (extract, reply):
        text = "\n".join(
            [*(b.text for b in request.system), str(request.messages[0].content)]
        )
        assert NOUN in text
        assert not any(word in text.lower() for word in SALON_WORDS)
    listed = str(reply.messages[0].content)
    assert "- location.city: the town of the management office (important)" in listed
    assert "- location.website: the tenants' portal" in listed
    assert "- tenants: How tenants are treated" in "\n".join(
        b.text for b in reply.system
    )


# --- the v2 path never reads v1's tables ----------------------------------------------


def _names(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.alias):
            found.add(node.name.split(".")[-1])
    return found


@pytest.mark.parametrize("name", V2_FILES)
def test_the_v2_files_never_name_group_of_topics_or_the_salons_catalog(
    name: str,
) -> None:
    names = _names(SRC / name)
    assert not names & {"GROUP_OF", "TOPICS", "salon_catalog"}, name


def test_the_search_finds_what_it_looks_for(tmp_path: Path) -> None:
    planted = tmp_path / "planted.py"
    planted.write_text("from x import GROUP_OF\nprint(prompts.TOPICS)\n")
    assert _names(planted) >= {"GROUP_OF", "TOPICS"}


def test_rule_c_reads_the_templates_kinds_and_words_and_names_no_salon_id(
    poisoned: None,
) -> None:
    """`confirm.eligible` on an invented vertical: the kind, the field, the label, the
    currency and the source word are the template's; a field the template does not list
    is not confirmable, whatever the salon's template says."""
    from aibos_api.modules.onboarding import confirm
    from aibos_api.modules.proposals.entries import match_key
    from aibos_api.modules.proposals.reads import OpenOne
    from aibos_api.modules.proposals.rules import KnownEntries, Suggested

    def one(fields: dict[str, Any], source: str = "website") -> OpenOne:
        return OpenOne(
            Suggested(
                uuid.uuid4(),
                EntryKind.SERVICE,
                None,
                match_key(EntryKind.SERVICE, fields),
                fields,
            ),
            source,
        )

    fee = one({"name": "Annual fee", "price_kind": "fixed", "price_amount": "90.00"})
    listed = one({"name": "Inspection", "duration_minutes": 30})
    [offer] = confirm.eligible(KnownEntries({}), [fee, listed], TOY)
    assert offer.line == "Annual fee: fee EUR 90 (from the site). Approve?"
    assert offer.approved == "Approved: Annual fee, fee EUR 90."
    for word in SALON_WORDS:
        assert word not in offer.line.lower()
    # the same suggestion on a template that lists nothing is not offered
    bare = TOY.model_copy(update={"confirmable": (), "confirm": None})
    assert confirm.eligible(KnownEntries({}), [fee], bare) == []
