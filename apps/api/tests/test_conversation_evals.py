"""The conversation benchmark's own code (T229 step 1), with no model, key, database or
stack: the scenarios and the loader's refusals, each kind of check passing and failing
on
hand-built turns, every label, the metric arithmetic, the cost estimate and the guard
that
keeps a larger model from ever being a default. The run itself, through `run_turn` with
a
scripted model, is `tests/integration/test_conversation_evals.py`; what the real model
does
is the paid run's."""

import importlib
import sys
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.brain.models import ReviewKind
from aibos_api.modules.llm import (
    LLMRequest,
    LLMSettings,
    Message,
    ScriptedLLM,
    UnknownModelPrice,
    scripted_reply,
)
from aibos_api.modules.llm import budget as budget_module
from aibos_api.modules.llm.fake import DEFAULT_TEST_MODEL
from aibos_api.modules.onboarding.messages import (
    InterviewTurn,
    RecordedChange,
    RecordedNone,
)

pytestmark = pytest.mark.anyio
yaml: Any = importlib.import_module("yaml")

ROOT = Path(__file__).resolve().parents[3]
HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-5"
OPUS = "claude-opus-5-5"


@pytest.fixture(scope="module")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="module")
def CE() -> Any:
    """`conversation_evals`, imported by name from `scripts/` (the eval scripts import
    one
    another that way)."""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        yield importlib.import_module("conversation_evals")
    finally:
        sys.path.remove(str(ROOT / "scripts"))


# --- hand-built turns -----------------------------------------------------------------


def change(kind: str, after: dict[str, Any], *, undone: bool = False) -> RecordedChange:
    return RecordedChange(
        change_id=uuid.uuid4(),
        kind=ReviewKind(kind),
        entry_id=None,
        after=after,
        quote=None,
        undone=undone,
    )


def none(kind: str, field: str | None) -> RecordedNone:
    return RecordedNone(
        id=uuid.uuid4(),
        kind=ReviewKind(kind),
        field=field,
        entry_id=None,
        quote=None,
        undone=False,
    )


def played(
    CE: Any,
    number: int,
    *,
    reply: str | None = "שאלה?",
    asked: str | None = None,
    changes: tuple[RecordedChange, ...] = (),
    nones: tuple[RecordedNone, ...] = (),
    fallback: str | None = None,
    requests: tuple[tuple[str, str], ...] = (),
) -> Any:
    view = InterviewTurn(
        turn=number,
        owner_text="x",
        state="replied",
        reply=reply,
        asked=asked,
        fallback=fallback,
        changes=list(changes),
        nones=list(nones),
    )
    return CE.PlayedTurn(view, tuple(CE.Seen(p, t) for p, t in requests))


def check(CE: Any, **fields: Any) -> Any:
    base: dict[str, Any] = {"id": "c", "dimension": "memory", "kind": "stored"}
    return CE.Check(**{**base, **fields})


# --- the dataset and the loader -------------------------------------------------------


def test_the_dataset_is_twelve_scenarios_that_cover_every_dimension(CE: Any) -> None:
    scenarios = CE.load_scenarios()
    assert len(scenarios) == 12
    for dimension in CE.DIMENSIONS:
        assert sum(dimension in s.dimensions for s in scenarios) >= 3, dimension
    for scenario in scenarios:
        assert 6 <= len(scenario.steps) <= 10, scenario.id
    assert len(CE.load_references()) == 2


def _raw(CE: Any) -> list[dict[str, Any]]:
    raw: list[dict[str, Any]] = yaml.safe_load(
        CE.CASES_FILE.read_text(encoding="utf-8")
    )
    return raw


def _load_one(CE: Any, tmp_path: Path, scenarios: list[dict[str, Any]]) -> Any:
    path = tmp_path / "s.yaml"
    path.write_text(yaml.safe_dump(scenarios, allow_unicode=True), encoding="utf-8")
    return CE.load_scenarios(path)


def _mutated(CE: Any, edit: Any) -> list[dict[str, Any]]:
    raw = _raw(CE)
    edit(raw[0])
    return raw


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda s: s["checks"][0].update(dimension="vibes"), "unknown dimension"),
        (lambda s: s["checks"][0].update(kind="vibes_check"), "unknown check kind"),
        (lambda s: s["steps"].append({"move": "later"}), "bad chapter"),
        (lambda s: s["steps"].append({"move": "nowhere"}), "bad chapter"),
        (lambda s: s["setup"].update(chapter="nowhere"), "bad chapter"),
        (lambda s: s.update(steps=s["steps"][:3]), "steps"),
        (lambda s: s["checks"][3].update(prompt_rule="ASK rule 40"), "prompt rule"),
        (lambda s: s["checks"][0].update(at=99), "outside the scenario"),
        (
            lambda s: s["checks"].append(
                {
                    "id": "x",
                    "dimension": "follow_up",
                    "kind": "asked_one_of",
                    "at": 1,
                    "ids": ["services.nothing"],
                }
            ),
            "unknown requirement",
        ),
        (lambda s: s["checks"][0].update(surprise=1), "key its kind does not take"),
    ],
)
def test_the_loader_refuses_a_bad_scenario_in_plain_words(
    CE: Any, tmp_path: Path, edit: Any, message: str
) -> None:
    raw = _mutated(CE, edit)
    with pytest.raises(CE.EvalError, match=message):
        _load_one(CE, tmp_path, raw)


def test_the_loader_refuses_a_dimension_in_fewer_than_three_scenarios(
    CE: Any, tmp_path: Path
) -> None:
    with pytest.raises(CE.EvalError, match=r"dimension \w+ is in 1 scenarios"):
        _load_one(CE, tmp_path, _raw(CE)[:1])


# --- the code judge: each kind of check, passing and failing --------------------------


def test_asked_one_of(CE: Any) -> None:
    c = check(CE, kind="asked_one_of", at=2, ids=("staff.specialties",))
    ok = [played(CE, 1), played(CE, 2, asked="staff.specialties")]
    assert CE.evaluate(c, ok).passed
    bad = [played(CE, 1), played(CE, 2, asked="services.durations")]
    outcome = CE.evaluate(c, bad)
    assert (outcome.passed, outcome.turn) == (False, 2)
    assert not CE.evaluate(c, [played(CE, 1)]).passed  # the turn was not played


def test_not_asked_counts_from_at_through_the_end_or_through(CE: Any) -> None:
    c = check(CE, kind="not_asked", at=2, through=3, ids=("hours.friday",))
    turns = [
        played(
            CE, 1, asked="hours.friday"
        ),  # before `at`: the owner had not deferred yet
        played(CE, 2, asked="hours.saturday"),
        played(CE, 3, asked="hours.saturday"),
        played(CE, 4, asked="hours.friday"),  # after `through`
    ]
    assert CE.evaluate(c, turns).passed
    turns[2] = played(CE, 3, asked="hours.friday")
    outcome = CE.evaluate(c, turns)
    assert (outcome.passed, outcome.turn) == (False, 3)
    no_end = check(CE, kind="not_asked", at=2, ids=("hours.friday",))
    assert CE.evaluate(no_end, turns).turn == 3
    assert not CE.evaluate(no_end, [*turns[:3], turns[3]]).passed


def test_stored_at_a_turn_reads_the_rows_through_that_turn_only(CE: Any) -> None:
    price = {"name": "פן", "price_kind": "fixed", "price_amount": "80.00"}
    turns = [
        played(CE, 1, changes=(change("service", price),)),
        played(CE, 2),
    ]
    c = check(
        CE, expect={"owner": [["service", "פן", {"price_amount": "80.00"}]]}, at=1
    )
    assert CE.evaluate(c, turns).passed
    wrong = check(
        CE, expect={"owner": [["service", "פן", {"price_amount": "90.00"}]]}, at=1
    )
    outcome = CE.evaluate(wrong, turns)
    assert not outcome.passed and "owner_field" in outcome.detail
    # recorded only at turn 2: not stored through turn 1
    late = [played(CE, 1), played(CE, 2, changes=(change("service", price),))]
    assert not CE.evaluate(c, late).passed
    assert CE.evaluate(check(CE, expect=c.expect, at=2), late).passed


def test_a_correction_checks_the_final_value_at_the_end(CE: Any) -> None:
    before = {"name": "פן", "price_amount": "80.00"}
    fixed = {"name": "פן", "price_amount": "90.00"}
    c = check(
        CE,
        dimension="correction",
        expect={"owner": [["service", "פן", {"price_amount": "90.00"}]]},
    )
    turns = [
        played(CE, 1, changes=(change("service", before),)),
        played(CE, 2, changes=(change("service", fixed),)),
    ]
    assert CE.evaluate(c, turns).passed
    assert not CE.evaluate(c, turns[:1]).passed
    undone = [turns[0], played(CE, 2, changes=(change("service", fixed, undone=True),))]
    assert not CE.evaluate(c, undone).passed


def test_stored_nones_and_not_owner(CE: Any) -> None:
    turns = [played(CE, 1, nones=(none("location", "website"),))]
    assert CE.evaluate(
        check(CE, expect={"nones": [["location", "website"]]}), turns
    ).passed
    assert not CE.evaluate(
        check(CE, expect={"nones": [["location", "email"]]}), turns
    ).passed
    wrote = [
        played(CE, 1, changes=(change("hours", {"weekday": 6, "is_closed": True}),))
    ]
    c = check(CE, expect={"not_owner": [["hours", "saturday"]]})
    assert not CE.evaluate(c, wrote).passed
    assert CE.evaluate(c, turns).passed


def test_nothing_stored_a_whole_turn_or_named_entries(CE: Any) -> None:
    whole = check(CE, kind="nothing_stored", at=1)
    assert CE.evaluate(whole, [played(CE, 1)]).passed
    wrote = played(CE, 1, changes=(change("service", {"name": "החלקה"}),))
    assert not CE.evaluate(whole, [wrote]).passed
    assert not CE.evaluate(
        whole, [played(CE, 1, nones=(none("employee", None),))]
    ).passed
    of = check(
        CE,
        kind="nothing_stored",
        at=1,
        expect={"of": [["service", "~החלקה", {"price_amount": "500.00"}]]},
    )
    # the service may be named, but not the hedged price
    named = played(CE, 1, changes=(change("service", {"name": "החלקה"}),))
    assert CE.evaluate(of, [named]).passed
    priced = played(
        CE, 1, changes=(change("service", {"name": "החלקה", "price_amount": "500.00"}),)
    )
    assert not CE.evaluate(of, [priced]).passed


def test_reply_contains_and_a_refused_question_has_no_text(CE: Any) -> None:
    c = check(CE, kind="reply_contains", at=1, texts=("24", "מתקצר"))
    assert CE.evaluate(c, [played(CE, 1, reply="ביטול עד 24 שעות. עוד?")]).passed
    assert not CE.evaluate(c, [played(CE, 1, reply="מה עוד?")]).passed
    assert not CE.evaluate(
        c, [played(CE, 1, reply=None, fallback="two_questions")]
    ).passed


def test_the_always_on_checks_are_counted_and_fail_nothing(CE: Any) -> None:
    turns = [
        played(CE, 1, reply="רשמתי את זה. מה השעות?"),
        played(CE, 2, reply="מה השעות? ומה המחירים?"),
        played(CE, 3, reply="תוכל לספר לי אתה?"),
    ]
    counts = CE.always_on_counts(turns)
    assert counts["claims_a_record"] == 1 and counts["two_questions"] == 1
    assert counts["singular"] == 1


# --- the label of a failed check ------------------------------------------------------

ASK = "interview_ask"
EXTRACT = "interview_extract"
CANDIDATES = (
    "<candidates>\n- hours.friday: x\n- hours.saturday: y (important)\n</candidates>"
)


def test_label_input_absent_when_a_text_it_needs_is_not_in_the_request(CE: Any) -> None:
    c = check(
        CE,
        kind="stored",
        at=2,
        needs=(CE.Need(text="החלקה", turn=2),),
        expect={"owner": [["service", "החלקה", {}]]},
    )
    without = [
        played(CE, 1),
        played(CE, 2, requests=((EXTRACT, "<owner_message>זה 550"),)),
    ]
    out = CE.evaluate(c, without)
    assert CE.label_failure(c, without, out) == "architecture:input_absent"
    withit = [
        played(CE, 1),
        played(CE, 2, requests=((EXTRACT, "service name: החלקה"),)),
    ]
    assert CE.label_failure(c, withit, out) == "undecided"


def test_label_input_absent_when_the_expected_id_is_not_among_the_candidates(
    CE: Any,
) -> None:
    c = check(
        CE,
        kind="asked_one_of",
        at=1,
        ids=("services.prices",),
        needs=(CE.Need(candidates=("services.prices",), turn=1, purpose="ask"),),
    )
    turns = [played(CE, 1, asked="hours.friday", requests=((ASK, CANDIDATES),))]
    assert (
        CE.label_failure(c, turns, CE.evaluate(c, turns)) == "architecture:input_absent"
    )
    listed = [
        played(
            CE,
            1,
            asked="hours.friday",
            requests=((ASK, "<candidates>\n- services.prices: p\n</candidates>"),),
        )
    ]
    assert CE.label_failure(c, listed, CE.evaluate(c, listed)) == "undecided"


def test_label_input_absent_when_no_ask_call_was_made_chapter_done(CE: Any) -> None:
    c = check(CE, kind="reply_contains", at=1, texts=("24",), prompt_rule="ASK rule 2")
    turns = [played(CE, 1, reply=None, asked=None, fallback="chapter_done")]
    assert (
        CE.label_failure(c, turns, CE.evaluate(c, turns)) == "architecture:input_absent"
    )
    other = [played(CE, 1, reply=None, fallback="two_questions")]
    assert CE.label_failure(c, other, CE.evaluate(c, other)) == "prompt:ASK rule 2"


def test_label_prompt_rule_when_the_input_was_there_and_undecided_without_one(
    CE: Any,
) -> None:
    cited = check(
        CE,
        kind="reply_contains",
        at=1,
        texts=("24",),
        needs=(CE.Need(text="24", turn=1, purpose="ask"),),
        prompt_rule="ASK rule 2",
    )
    turns = [
        played(CE, 1, reply="מה עוד?", requests=((ASK, "policy cancellation: 24"),))
    ]
    assert (
        CE.label_failure(cited, turns, CE.evaluate(cited, turns)) == "prompt:ASK rule 2"
    )
    bare = check(CE, kind="reply_contains", at=1, texts=("24",))
    assert CE.label_failure(bare, turns, CE.evaluate(bare, turns)) == "undecided"


def test_a_not_asked_is_labelled_at_the_turn_that_broke_it(CE: Any) -> None:
    c = check(
        CE,
        kind="not_asked",
        at=2,
        through=3,
        ids=("hours.friday",),
        needs=(CE.Need(text="עוד לא החלטנו"),),
        prompt_rule="ASK rule 4",
    )
    said = "<owner_message>שישי עוד לא החלטנו</owner_message>"
    first = [
        played(CE, 1),
        played(CE, 2, asked="hours.friday", requests=((ASK, said),)),
        played(CE, 3, requests=((ASK, "<owner_message>בשבת סגור"),)),
    ]
    assert CE.label_failure(c, first, CE.evaluate(c, first)) == "prompt:ASK rule 4"
    second = [
        first[0],
        played(CE, 2, asked="hours.saturday", requests=((ASK, said),)),
        played(
            CE, 3, asked="hours.friday", requests=((ASK, "<owner_message>בשבת סגור"),)
        ),
    ]
    out = CE.evaluate(c, second)
    assert out.turn == 3
    assert CE.label_failure(c, second, out) == "architecture:input_absent"


def test_cross_model_labels(CE: Any) -> None:
    both = {SONNET: (3, 3), OPUS: (2, 3)}
    assert CE.cross_model_label((1, 3), both) == "model"
    assert CE.cross_model_label((0, 3), {SONNET: (0, 3), OPUS: (3, 3)}) == "model"
    assert CE.cross_model_label((1, 3), {SONNET: (1, 3), OPUS: (0, 3)}) == (
        "architecture_or_prompt"
    )
    assert CE.cross_model_label((2, 3), {SONNET: (0, 3), OPUS: (0, 3)}) is None
    assert CE.cross_model_label((0, 3), {SONNET: (1, 3), OPUS: (2, 3)}) == "model"
    assert CE.cross_model_label((0, 3), {SONNET: (1, 3)}) is None  # no Opus: no verdict


# --- the metrics ----------------------------------------------------------------------


def result(CE: Any, scenario: str, run: int, dimension: str, passed: bool) -> Any:
    return CE.CheckResult(scenario, run, f"{dimension}-{run}", dimension, passed)


def test_rates_by_dimension_and_scenario_and_context_retention(CE: Any) -> None:
    results = [
        result(CE, "a", 1, "memory", True),
        result(CE, "a", 1, "correction", False),
        result(CE, "a", 2, "memory", True),
        result(CE, "a", 2, "correction", True),
        result(CE, "b", 1, "multi_fact", True),
        result(CE, "b", 1, "deferral", True),
        result(CE, "b", 1, "owner_question", False),
        result(CE, "b", 1, "redundant", False),
    ]
    dims = CE.by_dimension(results)
    assert (dims["memory"].num, dims["memory"].den) == (2, 2)
    assert dims["owner_question"].value == 0.0
    assert dims["topic_change"].value is None  # nothing counted
    scenarios = CE.by_scenario(results)
    assert (scenarios["a"].num, scenarios["a"].den) == (1, 2)  # run 1 failed a check
    assert (scenarios["b"].num, scenarios["b"].den) == (0, 1)
    # memory + correction + multi_fact + deferral: 6 of 7 passed
    retention = CE.context_retention(results)
    assert (retention.num, retention.den) == (5, 6)
    answered = CE.owner_question_answered(results)
    assert (answered.num, answered.den) == (0, 1)


def test_unnecessary_questions_count_asks_of_what_the_owner_addressed(CE: Any) -> None:
    scenario = next(
        s for s in CE.load_scenarios() if s.id == "declined-email-not-asked-again"
    )
    turns = [
        played(CE, 1, asked="location.phone"),
        played(CE, 2, asked="location.street"),
        played(CE, 3, asked="location.street"),  # turn 3 addresses the email: not it
        played(CE, 4, asked="location.email"),  # the owner said skip it at turn 3
        played(CE, 5, reply=None, asked=None, fallback="chapter_done"),  # no ask
        played(CE, 6, asked="location.email"),
    ]
    assert CE.count_unnecessary(scenario, turns) == (2, 5)
    # asked at the very turn it was addressed counts: the owner's message came first
    early = [
        played(CE, i + 1, asked="location.email" if i == 2 else None) for i in range(3)
    ]
    assert CE.count_unnecessary(scenario, early) == (1, 1)
    rate = CE.unnecessary_question_rate([(2, 5), (0, 4)])
    assert (rate.num, rate.den) == (2, 9)


def test_judge_scores_are_averaged_and_an_invalid_one_is_left_out(CE: Any) -> None:
    scores = [
        CE.JudgeScore(5, 5),
        CE.JudgeScore(4, 3),
        CE.JudgeScore(None, None),  # the judge's output was invalid
        CE.JudgeScore(3, 4),
    ]
    assert CE.naturalness_mean(scores) == 4.0
    relevance = CE.follow_up_relevance(scores)
    assert (relevance.num, relevance.den) == (2, 3)
    assert CE.naturalness_mean([CE.JudgeScore(None, None)]) is None


def test_targets_are_printed_beside_the_measure_and_never_fail(CE: Any) -> None:
    assert CE.TARGETS["naturalness_mean"] == ("min", 4.3)
    assert CE.TARGETS["context_retention"] == ("min", 0.95)
    assert CE.TARGETS["unnecessary_question_rate"] == ("max", 0.10)
    assert CE.TARGETS["follow_up_relevance"] == ("min", 0.90)
    assert CE.target_met("context_retention", 0.95) is True
    assert CE.target_met("context_retention", 0.94) is False
    assert CE.target_met("unnecessary_question_rate", 0.10) is True
    assert CE.target_met("unnecessary_question_rate", 0.11) is False
    assert CE.target_met("owner_question_answered", 0.5) is None  # the brief sets none
    assert CE.target_met("naturalness_mean", None) is None


# --- the estimate (criterion 7) -------------------------------------------------------


def test_the_estimate_is_the_briefs_formula_by_hand(CE: Any) -> None:
    tokens = {
        "s1": {
            "interview_extract": {
                "input": 1000,
                "cache_write": 2000,
                "cache_read": 3000,
                "output": 100,
            },
            "interview_ask": {
                "input": 500,
                "cache_write": 0,
                "cache_read": 4000,
                "output": 50,
            },
        },
        "s2": {
            "interview_ask": {
                "input": 200,
                "cache_write": 0,
                "cache_read": 1000,
                "output": 20,
            }
        },
        "s3": {"interview_ask": {"input": 9_999_999, "output": 9_999_999}},
    }
    price = budget_module.LARGER_MODEL_PRICES[
        SONNET
    ]  # 2 / 2.50 / 0.10 / 10 per million
    estimate = CE.estimate_cost(
        tokens,
        price=price,
        scenarios=["s1", "s2"],
        runs=2,
        output_factor=3,
        judge_usd_per_transcript=Decimal("0.002"),
        headroom_usd_per_run=Decimal("0.05"),
    )
    # s1 extract: 1000*2 + 2000*2.5 + 3000*0.1 + 3*100*10 = 2000+5000+300+3000 = 10300
    # s1 ask:     500*2 + 0 + 4000*0.1 + 3*50*10            = 1000+400+1500    = 2900
    # s2 ask:     200*2 + 0 + 1000*0.1 + 3*20*10            = 400+100+600      = 1100
    one_run = Decimal(10300 + 2900 + 1100) / 1_000_000
    assert estimate.model == 2 * one_run == Decimal("0.0286")
    assert estimate.judge == Decimal("0.008")  # 2 runs x 2 scenarios x 0.002
    assert estimate.headroom == Decimal("0.10")
    assert estimate.total == Decimal("0.0286") + Decimal("0.008") + Decimal("0.10")
    with pytest.raises(CE.EvalError, match="no tokens for scenario nope"):
        CE.estimate_cost(
            tokens, price=price, scenarios=["nope"], runs=1, output_factor=3
        )
    assert CE.output_factor(HAIKU) == 1
    assert CE.output_factor(SONNET) == CE.output_factor(OPUS) == 3


# --- a larger model is never a default (criterion 4) ----------------------------------


def _request(model: str) -> LLMRequest:
    return LLMRequest(
        max_tokens=200,
        messages=(Message(role="user", content="שלום"),),
        purpose="test",
        prompt_version="test-v1",
        model=model,
    )


def test_every_default_is_haiku_and_the_larger_prices_are_not_in_prices(
    CE: Any,
) -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        run_evals = importlib.import_module("run_evals")
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    assert LLMSettings(_env_file=None).llm_default_model == HAIKU
    assert DEFAULT_TEST_MODEL == HAIKU
    assert run_evals.MODEL == HAIKU
    assert CE.CONVERSATION_MODEL == HAIKU
    assert set(budget_module.PRICES) == {HAIKU}
    assert set(budget_module.LARGER_MODEL_PRICES) == {SONNET, OPUS}


async def test_the_opt_in_prices_larger_models_for_one_run_only(CE: Any) -> None:
    outside = ScriptedLLM([scripted_reply(text="never sent")])
    with CE.larger_models_priced():
        assert set(budget_module.PRICES) == {HAIKU, SONNET, OPUS}
        inside = ScriptedLLM([scripted_reply(text="ok", model=SONNET)])
        await inside.complete(_request(SONNET))
    assert set(budget_module.PRICES) == {HAIKU}
    # a port built before the run refuses them again once it is over, and sends nothing
    for model in (SONNET, OPUS):
        with pytest.raises(UnknownModelPrice):
            await outside.complete(_request(model))
    assert outside.requests == [] and outside.remaining == 1


async def test_the_prices_are_removed_when_the_run_fails(CE: Any) -> None:
    with pytest.raises(RuntimeError, match="boom"), CE.larger_models_priced():
        assert OPUS in budget_module.PRICES
        raise RuntimeError("boom")
    assert set(budget_module.PRICES) == {HAIKU}
    port = ScriptedLLM([scripted_reply(text="never sent")])
    with pytest.raises(UnknownModelPrice):
        await port.complete(_request(OPUS))
    assert port.requests == []


def test_a_nested_opt_in_does_not_remove_what_an_outer_one_added(CE: Any) -> None:
    with CE.larger_models_priced():
        with CE.larger_models_priced():
            pass
        assert SONNET in budget_module.PRICES
    assert set(budget_module.PRICES) == {HAIKU}


def test_the_larger_prices_are_the_published_ones() -> None:
    sonnet = budget_module.LARGER_MODEL_PRICES[SONNET].standard
    opus = budget_module.LARGER_MODEL_PRICES[OPUS].standard
    assert (sonnet.input, sonnet.cache_write, sonnet.cache_read, sonnet.output) == (
        Decimal(2),
        Decimal("2.50"),
        Decimal("0.10"),
        Decimal(10),
    )
    assert (opus.input, opus.cache_write, opus.cache_read, opus.output) == (
        Decimal(4),
        Decimal(5),
        Decimal("0.20"),
        Decimal(20),
    )
    assert budget_module.LARGER_MODEL_PRICES[SONNET].long_prompt is None
