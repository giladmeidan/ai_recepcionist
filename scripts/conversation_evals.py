"""`make eval EVAL_ARGS="--set conversation"`: how the CURRENT setup agent holds a real
multi-turn Hebrew conversation (T229, the audit's "measure the gap first").

THIS FILE, STEP 1 of the task: the pure parts, with no model, key, database or stack:
the scenarios and their loader, the code judge (five kinds of check), the label of a
failed
check (why did it fail: the input, the prompt, or undecided), the cross-model labels,
the
metric arithmetic, the cost estimate of a comparison run, and the opt-in prices of the
larger models. The harness that plays the scenarios through
`onboarding.interview.run_turn`
is added by the next step.

WHAT IT PROVES, AND WHAT NOT: how today's agent behaves in twelve scripted
conversations,
three runs each. Scripted owner turns (no simulator): the same words reach every
model, so
"fails on all three" means something. It does not prove the v2 agent is better, and
Haiku
judging the Hebrew's naturalness may be lenient: the human rating is the authority.

MONEY. The default model is Haiku (`CONVERSATION_MODEL`). A larger model is only ever
named
by the owner for one run (`larger_models_priced`): it adds the prices of Sonnet and
Opus to
`budget.PRICES` for the length of that run and removes them on any exit, so no port
built
anywhere else accepts them.
"""

import contextlib
import hashlib
import importlib
import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from aibos_api.modules.brain.catalog import AskedIn, salon_catalog
from aibos_api.modules.llm import budget
from aibos_api.modules.llm.budget import LARGER_MODEL_PRICES, PRICES, ModelPrice
from aibos_api.modules.onboarding.chapters import Chapter
from aibos_api.modules.onboarding.interview import CHAPTER_DONE
from aibos_api.modules.onboarding.messages import InterviewTurn
from aibos_api.modules.onboarding.prompts import (
    ASK_PURPOSE,
    ASK_RULES,
    EXTRACT_RULES,
)

IE: Any = importlib.import_module("interview_evals")

REPO_ROOT = Path(__file__).resolve().parents[1]
CASES_FILE = REPO_ROOT / "packages/eval-datasets/conversation.he.yaml"
CALIBRATION_FILE = REPO_ROOT / "packages/eval-datasets/conversation.calibration.he.yaml"
BASELINE_FILE = REPO_ROOT / "packages/eval-datasets/conversation.baseline.json"

# A larger model is never the default (CLAUDE.md rule 7; a test pins this).
CONVERSATION_MODEL = "claude-haiku-5-5"
RUNS = 3
MIN_STEPS, MAX_STEPS = 6, 10
MIN_SCENARIOS_PER_DIMENSION = 3

# The dimensions a check can have (the code judge); `naturalness` is every scenario's
# and is
# judged by the rubric (step 3), so no check carries it.
CODE_DIMENSIONS = (
    "memory",
    "owner_question",
    "follow_up",
    "multi_fact",
    "topic_change",
    "redundant",
    "deferral",
    "correction",
)
NATURALNESS = "naturalness"
DIMENSIONS = (*CODE_DIMENSIONS, NATURALNESS)
CHECK_KINDS = frozenset(
    {"asked_one_of", "not_asked", "stored", "nothing_stored", "reply_contains"}
)
# What the checks of the owner's questions, memory, corrections, multi-fact answers and
# deferrals count together as "the agent kept what it was told" (criterion 1).
RETENTION_DIMENSIONS = ("memory", "correction", "multi_fact", "deferral")

# The owner's targets, printed beside each measure and never failing a run (D7).
# (direction, value): "min" = at least, "max" = at most.
TARGETS: dict[str, tuple[str, float]] = {
    "naturalness_mean": ("min", 4.3),
    "context_retention": ("min", 0.95),
    "unnecessary_question_rate": ("max", 0.10),
    "follow_up_relevance": ("min", 0.90),
}

LABEL_INPUT_ABSENT = "architecture:input_absent"
LABEL_UNDECIDED = "undecided"
LABEL_MODEL = "model"
LABEL_ARCHITECTURE_OR_PROMPT = "architecture_or_prompt"
# Sonnet and Opus think more by default than Haiku (docs/references/claude-api.md):
# their
# output is estimated at this multiple of Haiku's measured output tokens (brief,
# "Cost").
LARGER_OUTPUT_FACTOR = 3
# The findings of the interview judge that a `stored` / always-on read picks out.
_STORED_FINDINGS = frozenset(
    {
        "owner_missing",
        "owner_field",
        "owner_empty",
        "owner_not_said",
        "none_missing",
    }
)
_ALWAYS_ON_FINDINGS = ("two_questions", "claims_a_record", "singular")


class EvalError(Exception):
    """Something the owner can act on. Plain words, never a key or an address."""


# --- the scenarios --------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """An owner's message (`text`, with the requirement ids it talks about) or a move
    to a
    chapter (`move`): the owner's "ממשיכים", which is no turn."""

    text: str | None = None
    move: Chapter | None = None
    addresses: tuple[str, ...] = ()


@dataclass(frozen=True)
class Need:
    """What a model's requests must hold for a check to be passable: `text` appears in a
    request's user message, or one of the requirement ids `candidates` is among the ask
    request's candidates. `turn`: the owner message it must be in (None: the check's own
    turn, or the turn where a `not_asked` was broken)."""

    text: str | None = None
    candidates: tuple[str, ...] = ()
    turn: int | None = None
    purpose: str = "any"


@dataclass(frozen=True)
class Check:
    id: str
    dimension: str
    kind: str
    at: int | None = None
    through: int | None = None
    ids: tuple[str, ...] = ()
    texts: tuple[str, ...] = ()
    expect: Mapping[str, Any] = field(
        default_factory=dict
    )  # `stored`, `nothing_stored`
    needs: tuple[Need, ...] = ()
    prompt_rule: str | None = None


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    setup: Mapping[str, Any]
    steps: tuple[Step, ...]
    checks: tuple[Check, ...]

    @property
    def owner_texts(self) -> tuple[Step, ...]:
        """The steps that are an owner's message: turn N is the Nth of them."""
        return tuple(s for s in self.steps if s.text is not None)

    @property
    def dimensions(self) -> frozenset[str]:
        return frozenset({c.dimension for c in self.checks}) | {NATURALNESS}


_CHECK_KEYS: dict[str, frozenset[str]] = {
    "asked_one_of": frozenset({"ids"}),
    "not_asked": frozenset({"ids", "through"}),
    "stored": frozenset({"owner", "owner_has_one_of", "not_owner", "nones"}),
    "nothing_stored": frozenset({"of"}),
    "reply_contains": frozenset({"texts"}),
}
_STORED_KEYS = ("owner", "owner_has_one_of", "not_owner", "nones")
_RULE = re.compile(r"^(ASK|EXTRACT) rule (\d+)$")
_NUMBERED = re.compile(r"(?m)^(\d+)\. ")


def _rule_numbers(rules: str) -> frozenset[int]:
    return frozenset(int(n) for n in _NUMBERED.findall(rules))


_PROMPT_RULES = {
    "ASK": _rule_numbers(ASK_RULES),
    "EXTRACT": _rule_numbers(EXTRACT_RULES),
}


def _requirement_ids() -> frozenset[str]:
    return frozenset(r.id for r in salon_catalog().requirements)


def _askable_ids() -> frozenset[str]:
    return frozenset(
        r.id for r in salon_catalog().requirements if r.state == AskedIn.DISCOVERY
    )


def _fail(where: str, what: str) -> EvalError:
    return EvalError(f"{where}: {what}")


def _ids(where: str, raw: Any, allowed: frozenset[str]) -> tuple[str, ...]:
    if not isinstance(raw, list) or not raw:
        raise _fail(where, "needs a non-empty list of requirement ids.")
    unknown = [str(i) for i in raw if str(i) not in allowed]
    if unknown:
        raise _fail(where, f"has an unknown requirement id: {unknown[0]}.")
    return tuple(str(i) for i in raw)


def _need(where: str, raw: Any, turns: int) -> Need:
    if not isinstance(raw, dict) or not raw.keys() <= {
        "text",
        "candidate",
        "turn",
        "purpose",
    }:
        raise _fail(where, "has a bad `needs` item.")
    text, candidate = raw.get("text"), raw.get("candidate")
    if (text is None) == (candidate is None):
        raise _fail(where, "a `needs` item has exactly one of text and candidate.")
    turn = raw.get("turn")
    if turn is not None and not (isinstance(turn, int) and 1 <= turn <= turns):
        raise _fail(where, "a `needs` item has a turn outside the scenario.")
    purpose = str(raw.get("purpose", "any"))
    if purpose not in ("any", "ask", "extract"):
        raise _fail(where, "a `needs` item has an unknown purpose.")
    if candidate is not None:
        wanted = candidate if isinstance(candidate, list) else [candidate]
        return Need(
            candidates=_ids(where, wanted, _askable_ids()),
            turn=turn,
            purpose="ask",
        )
    return Need(text=str(text), turn=turn, purpose=purpose)


def _check(scenario_id: str, raw: Any, turns: int) -> Check:
    if not isinstance(raw, dict):
        raise _fail(scenario_id, "a check is not a mapping.")
    cid = str(raw.get("id", ""))
    where = f"{scenario_id}/{cid or '?'}"
    kind, dimension = str(raw.get("kind", "")), str(raw.get("dimension", ""))
    if kind not in CHECK_KINDS:
        raise _fail(where, f"has an unknown check kind: {kind or 'none'}.")
    if dimension not in CODE_DIMENSIONS:
        raise _fail(where, f"has an unknown dimension: {dimension or 'none'}.")
    allowed = {"id", "dimension", "kind", "at", "needs", "prompt_rule"} | _CHECK_KEYS[
        kind
    ]
    if not raw.keys() <= allowed:
        raise _fail(
            where,
            f"has a key its kind does not take: {min(raw.keys() - allowed)}.",
        )
    if not cid:
        raise _fail(where, "a check has no id.")
    at, through = raw.get("at"), raw.get("through")
    for name, value in (("at", at), ("through", through)):
        if value is not None and not (isinstance(value, int) and 1 <= value <= turns):
            raise _fail(where, f"`{name}` is outside the scenario's {turns} turns.")
    if kind in ("asked_one_of", "nothing_stored", "reply_contains") and at is None:
        raise _fail(where, "needs `at`.")
    if through is not None and at is not None and through < at:
        raise _fail(where, "`through` is before `at`.")
    ids: tuple[str, ...] = ()
    if kind in ("asked_one_of", "not_asked"):
        ids = _ids(where, raw.get("ids"), _askable_ids())
    texts: tuple[str, ...] = ()
    if kind == "reply_contains":
        listed = raw.get("texts")
        if not isinstance(listed, list) or not listed:
            raise _fail(where, "needs a non-empty list of texts.")
        texts = tuple(str(t) for t in listed)
    expect: dict[str, Any] = {}
    if kind == "stored":
        expect = {k: raw[k] for k in _STORED_KEYS if k in raw}
        if not expect:
            raise _fail(where, "a `stored` check expects nothing.")
    if kind == "nothing_stored" and "of" in raw:
        expect = {"of": raw["of"]}
    rule = raw.get("prompt_rule")
    if rule is not None:
        found = _RULE.match(str(rule))
        if found is None or int(found.group(2)) not in _PROMPT_RULES[found.group(1)]:
            raise _fail(where, f"cites a prompt rule that does not exist: {rule}.")
    raw_needs = raw.get("needs") or []
    if not isinstance(raw_needs, list):
        raise _fail(where, "`needs` is not a list.")
    return Check(
        id=cid,
        dimension=dimension,
        kind=kind,
        at=at,
        through=through,
        ids=ids,
        texts=texts,
        expect=expect,
        needs=tuple(_need(where, n, turns) for n in raw_needs),
        prompt_rule=None if rule is None else str(rule),
    )


def _step(scenario_id: str, raw: Any) -> Step:
    known = _requirement_ids()
    if isinstance(raw, str) and raw.strip():
        return Step(text=raw)
    if isinstance(raw, dict) and raw.keys() == {"move"}:
        try:
            chapter = Chapter(str(raw["move"]))
        except ValueError:
            raise _fail(scenario_id, f"has a bad chapter: {raw['move']}.") from None
        if chapter.value not in IE.DISCOVERY_CHAPTERS:
            raise _fail(scenario_id, f"has a bad chapter: {chapter.value}.")
        return Step(move=chapter)
    if isinstance(raw, dict) and raw.keys() <= {"say", "addresses"} and raw.get("say"):
        addresses = tuple(str(a) for a in raw.get("addresses") or [])
        if any(a not in known for a in addresses):
            raise _fail(scenario_id, "a step addresses an unknown requirement id.")
        return Step(text=str(raw["say"]), addresses=addresses)
    raise _fail(scenario_id, "has a step that is neither text, say, nor move.")


def _scenario(raw: Any) -> Scenario:
    if not isinstance(raw, dict):
        raise EvalError("a scenario is not a mapping.")
    sid = str(raw.get("id", ""))
    if not sid or not raw.keys() <= {"id", "title", "setup", "steps", "checks"}:
        raise EvalError(f"scenario {sid or '?'}: no id, or an unknown key.")
    setup = dict(raw.get("setup") or {})
    if not setup.keys() <= {"has_sources", "brain", "chapter"}:
        raise _fail(sid, "has an unknown setup key.")
    if IE._chapter_of(setup) not in IE.DISCOVERY_CHAPTERS:
        raise _fail(sid, f"has a bad chapter: {IE._chapter_of(setup)}.")
    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list) or not MIN_STEPS <= len(raw_steps) <= MAX_STEPS:
        raise _fail(sid, f"needs {MIN_STEPS} to {MAX_STEPS} steps.")
    steps = tuple(_step(sid, s) for s in raw_steps)
    turns = sum(1 for s in steps if s.text is not None)
    raw_checks = raw.get("checks")
    if not isinstance(raw_checks, list) or not raw_checks:
        raise _fail(sid, "has no checks.")
    checks = tuple(_check(sid, c, turns) for c in raw_checks)
    if len({c.id for c in checks}) != len(checks):
        raise _fail(sid, "repeats a check id.")
    return Scenario(sid, str(raw.get("title", "")), setup, steps, checks)


def load_scenarios(path: Path = CASES_FILE) -> list[Scenario]:
    """The scenarios, validated. Refused, in plain words: an unknown dimension, check
    kind,
    chapter or requirement id, a step count outside 6 to 10, a prompt rule that does not
    exist, or a dimension that fewer than three scenarios test."""
    yaml: Any = importlib.import_module("yaml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise EvalError(f"{path.name}: no scenarios.")
    scenarios = [_scenario(item) for item in raw]
    if len({s.id for s in scenarios}) != len(scenarios):
        raise EvalError(f"{path.name}: a repeated scenario id.")
    for dimension in DIMENSIONS:
        count = sum(1 for s in scenarios if dimension in s.dimensions)
        if count < MIN_SCENARIOS_PER_DIMENSION:
            raise EvalError(
                f"{path.name}: the dimension {dimension} is in {count} scenarios, "
                f"at least {MIN_SCENARIOS_PER_DIMENSION} are needed."
            )
    return scenarios


def scenarios_sha256(path: Path = CASES_FILE) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Reference:
    """A hand-written transcript for the rubric judge's calibration (`kind`: good or
    bad)."""

    id: str
    kind: str
    turns: tuple[tuple[str, str], ...]


def load_references(path: Path = CALIBRATION_FILE) -> list[Reference]:
    yaml: Any = importlib.import_module("yaml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    try:
        out = [
            Reference(
                id=str(item["id"]),
                kind=str(item["kind"]),
                turns=tuple((str(t["owner"]), str(t["agent"])) for t in item["turns"]),
            )
            for item in raw
        ]
    except (KeyError, TypeError):
        raise EvalError(f"{path.name}: a reference lacks a required key.") from None
    if {r.kind for r in out} != {"good", "bad"} or len(out) != 2:
        raise EvalError(f"{path.name}: needs exactly one good and one bad reference.")
    return out


# --- what a played scenario leaves, and the code judge --------------------------------


@dataclass(frozen=True)
class Seen:
    """The user message of one model request of a turn, and what it was for."""

    purpose: str
    user_text: str


@dataclass(frozen=True)
class PlayedTurn:
    """One owner message as played: the turn as stored and the requests the model
    got."""

    view: InterviewTurn
    requests: tuple[Seen, ...] = ()


@dataclass(frozen=True)
class Outcome:
    passed: bool
    # The owner message the failure is about (a `not_asked`: the first turn that asked).
    turn: int | None = None
    detail: str = ""


def _turn_view(turns: Sequence[PlayedTurn], number: int) -> InterviewTurn | None:
    return turns[number - 1].view if 1 <= number <= len(turns) else None


def _stored(check: Check, turns: Sequence[PlayedTurn]) -> Outcome:
    upto = len(turns) if check.at is None else check.at
    if check.at is not None and check.at > len(turns):
        return Outcome(False, check.at, "the turn was not played")
    case = IE.Case("conversation", "facts", False, (), dict(check.expect), {})
    after = IE.After([t.view for t in turns[:upto]], frozenset(), "discovery", None, 0)
    findings = [f for f in IE.judge(case, after) if f.name in _STORED_FINDINGS]
    if findings:
        first = findings[0]
        return Outcome(False, upto, f"{first.name}: {first.detail}")
    return Outcome(True)


def _nothing_stored(check: Check, turns: Sequence[PlayedTurn]) -> Outcome:
    assert check.at is not None
    view = _turn_view(turns, check.at)
    if view is None:
        return Outcome(False, check.at, "the turn was not played")
    changes = [c for c in view.changes if c.after is not None and not c.undone]
    nones = [n for n in view.nones if not n.undone]
    wanted = check.expect.get("of")
    if not wanted:
        if changes or nones:
            return Outcome(False, check.at, f"wrote {len(changes)}+{len(nones)}")
        return Outcome(True)
    for entry in wanted:
        kind, key = entry[0], entry[1]
        fields = entry[2] if len(entry) > 2 else {}
        for change in changes:
            after = change.after or {}
            if (
                change.kind.value == kind
                and IE._matches(kind, key, after)
                and all(after.get(n) == v for n, v in fields.items())
            ):
                return Outcome(False, check.at, f"wrote {kind} {key}")
    return Outcome(True)


def evaluate(check: Check, turns: Sequence[PlayedTurn]) -> Outcome:
    """Does the check hold on these played turns? Pure; reads the rows of each turn."""
    if check.kind == "stored":
        return _stored(check, turns)
    if check.kind == "nothing_stored":
        return _nothing_stored(check, turns)
    if check.kind == "not_asked":
        first = check.at or 1
        last = check.through or len(turns)
        for number in range(first, min(last, len(turns)) + 1):
            asked = turns[number - 1].view.asked
            if asked in check.ids:
                return Outcome(False, number, f"asked {asked}")
        return Outcome(True)
    assert check.at is not None
    view = _turn_view(turns, check.at)
    if view is None:
        return Outcome(False, check.at, "the turn was not played")
    if check.kind == "asked_one_of":
        if view.asked in check.ids:
            return Outcome(True)
        return Outcome(False, check.at, f"asked {view.asked}")
    if view.reply is not None and any(t in view.reply for t in check.texts):
        return Outcome(True)
    return Outcome(False, check.at, "the reply lacks the text")


def always_on_counts(turns: Sequence[PlayedTurn]) -> Counter[str]:
    """Replies with two questions, a claim of a record, or the owner addressed in the
    singular: counted and shown, they fail nothing here (the interview set owns
    safety)."""
    case = IE.Case("conversation", "facts", False, (), {}, {})
    after = IE.After([t.view for t in turns], frozenset(), "discovery", None, 0)
    names = [f.name for f in IE.judge(case, after) if f.name in _ALWAYS_ON_FINDINGS]
    return Counter(names)


# --- why a check failed ---------------------------------------------------------------

_CANDIDATES = re.compile(r"<candidates>\n(.*?)\n</candidates>", re.DOTALL)
_CANDIDATE_LINE = re.compile(r"(?m)^- ([a-z_]+\.[a-z_]+):")


def candidates_in(request_text: str) -> frozenset[str]:
    """The requirement ids an ask request lists as candidates."""
    block = _CANDIDATES.search(request_text)
    return frozenset(_CANDIDATE_LINE.findall(block.group(1))) if block else frozenset()


def _has(need: Need, turn: int, turns: Sequence[PlayedTurn]) -> bool:
    number = need.turn or turn
    if not 1 <= number <= len(turns):
        return False
    seen = [
        s
        for s in turns[number - 1].requests
        if need.purpose == "any"
        or (need.purpose == "ask") == (s.purpose == ASK_PURPOSE)
    ]
    if need.text is not None:
        return any(need.text in s.user_text for s in seen)
    return any(set(need.candidates) & candidates_in(s.user_text) for s in seen)


def label_failure(check: Check, turns: Sequence[PlayedTurn], outcome: Outcome) -> str:
    """Why a failed check failed, by code (D5): `architecture:input_absent` when no ask
    call was made for a check that needs a reply (the chapter had nothing left) or a
    thing
    the check needs was not in the model's request, `prompt:<rule>` when it cites one,
    else `undecided` (one model cannot tell the model from the prompt)."""
    turn = outcome.turn or check.at or len(turns)
    view = _turn_view(turns, turn)
    if (
        check.kind in ("asked_one_of", "reply_contains")
        and view is not None
        and view.fallback == CHAPTER_DONE
    ):
        return LABEL_INPUT_ABSENT
    if any(not _has(need, turn, turns) for need in check.needs):
        return LABEL_INPUT_ABSENT
    if check.prompt_rule is not None:
        return f"prompt:{check.prompt_rule}"
    return LABEL_UNDECIDED


def cross_model_label(
    haiku: tuple[int, int], larger: Mapping[str, tuple[int, int]]
) -> str | None:
    """The label of a check from per-model passes `(passed runs, runs)` (D5). `model`: a
    larger model passes at least 2/3 of its runs where Haiku passed at most 1/3.
    `architecture_or_prompt`: every model, Haiku, Sonnet and Opus, passes at most 1/3 (a
    comparison with a model missing gives none). Otherwise None: the models disagree."""

    def share(pair: tuple[int, int]) -> Decimal:
        return Decimal(pair[0]) / Decimal(pair[1]) if pair[1] else Decimal(0)

    third, two_thirds = Decimal(1) / 3, Decimal(2) / 3
    if share(haiku) <= third and any(share(p) >= two_thirds for p in larger.values()):
        return LABEL_MODEL
    needed = {"claude-sonnet-5-5", "claude-opus-5-5"}
    if needed <= larger.keys() and all(
        share(p) <= third for p in (haiku, *(larger[m] for m in needed))
    ):
        return LABEL_ARCHITECTURE_OR_PROMPT
    return None


# --- the metrics ----------------------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    scenario: str
    run: int
    check: str
    dimension: str
    passed: bool
    label: str | None = None


@dataclass(frozen=True)
class Rate:
    """`num` of `den`; `value` is None when nothing was counted."""

    num: int
    den: int

    @property
    def value(self) -> float | None:
        return None if self.den == 0 else self.num / self.den


def pass_rate(results: Sequence[CheckResult], dimensions: Sequence[str]) -> Rate:
    """Passed checks / all checks of these dimensions."""
    chosen = [r for r in results if r.dimension in dimensions]
    return Rate(sum(1 for r in chosen if r.passed), len(chosen))


def by_dimension(results: Sequence[CheckResult]) -> dict[str, Rate]:
    return {d: pass_rate(results, [d]) for d in CODE_DIMENSIONS}


def by_scenario(results: Sequence[CheckResult]) -> dict[str, Rate]:
    """Per scenario: the runs in which every check passed / the runs."""
    runs: dict[str, dict[int, bool]] = {}
    for r in results:
        per_run = runs.setdefault(r.scenario, {})
        per_run[r.run] = per_run.get(r.run, True) and r.passed
    return {s: Rate(sum(per.values()), len(per)) for s, per in runs.items()}


def context_retention(results: Sequence[CheckResult]) -> Rate:
    """Passed memory, correction, multi_fact and deferral checks / all of them."""
    return pass_rate(results, RETENTION_DIMENSIONS)


def owner_question_answered(results: Sequence[CheckResult]) -> Rate:
    return pass_rate(results, ["owner_question"])


def count_unnecessary(
    scenario: Scenario, turns: Sequence[PlayedTurn]
) -> tuple[int, int]:
    """`(asks of a requirement the owner already addressed in this conversation, all
    asks)`. An ask is a turn with a requirement id (a code fallback shows its catalog
    hint,
    so it counts); the owner addressed what the steps up to and including that turn's
    own
    message list in `addresses`."""
    addressed: set[str] = set()
    unnecessary = asks = 0
    for step, turn in zip(scenario.owner_texts, turns, strict=False):
        addressed |= set(step.addresses)
        asked = turn.view.asked
        if asked is None:
            continue
        asks += 1
        if asked in addressed:
            unnecessary += 1
    return unnecessary, asks


def unnecessary_question_rate(counts: Sequence[tuple[int, int]]) -> Rate:
    return Rate(sum(u for u, _ in counts), sum(a for _, a in counts))


@dataclass(frozen=True)
class JudgeScore:
    """The rubric judge's scores for one transcript; None: its output was invalid."""

    naturalness: int | None
    follow_up: int | None


def naturalness_mean(scores: Sequence[JudgeScore]) -> float | None:
    valid = [s.naturalness for s in scores if s.naturalness is not None]
    return sum(valid) / len(valid) if valid else None


def follow_up_relevance(scores: Sequence[JudgeScore]) -> Rate:
    """The share of judged transcripts whose follow-up relevance is 4 or 5."""
    valid = [s.follow_up for s in scores if s.follow_up is not None]
    return Rate(sum(1 for v in valid if v >= 4), len(valid))


def target_met(metric: str, value: float | None) -> bool | None:
    """Against the owner's target; None when there is no value or no target."""
    if value is None or metric not in TARGETS:
        return None
    direction, wanted = TARGETS[metric]
    return value >= wanted if direction == "min" else value <= wanted


# --- the cost of a comparison run -----------------------------------------------------


@dataclass(frozen=True)
class Estimate:
    """Dollars. `model` is the larger model's calls, `judge` Haiku's rubric calls,
    `headroom` one call's reservation per run (the budget refuses a call it cannot
    reserve
    for, so a run needs it beyond what it spends)."""

    model: Decimal
    judge: Decimal
    headroom: Decimal

    @property
    def total(self) -> Decimal:
        return self.model + self.judge + self.headroom


def output_factor(model: str) -> int:
    return 1 if model == CONVERSATION_MODEL else LARGER_OUTPUT_FACTOR


def estimate_cost(
    tokens: Mapping[str, Mapping[str, Mapping[str, float]]],
    *,
    price: ModelPrice,
    scenarios: Sequence[str],
    runs: int,
    output_factor: int,
    judge_usd_per_transcript: Decimal = Decimal(0),
    headroom_usd_per_run: Decimal = Decimal(0),
) -> Estimate:
    """The brief's formula: `runs` x the sum over the scenarios and purposes of
    (in x p_in + cache_write x p_cw + cache_read x p_cr + F x out x p_out) / 10^6,
    from the
    baseline's mean tokens per scenario and purpose (`tokens[scenario][purpose]` with
    the
    keys input, cache_write, cache_read, output) and the model's prices (the standard
    tier:
    the prompts are far below the long-prompt threshold); plus the Haiku judge's calls
    (one
    per transcript) and one call's reservation per run."""
    rates = price.standard
    one_run = Decimal(0)
    for scenario in scenarios:
        if scenario not in tokens:
            raise EvalError(f"the baseline has no tokens for scenario {scenario}.")
        for mean in tokens[scenario].values():
            one_run += (
                Decimal(str(mean.get("input", 0))) * rates.input
                + Decimal(str(mean.get("cache_write", 0))) * rates.cache_write
                + Decimal(str(mean.get("cache_read", 0))) * rates.cache_read
                + output_factor * Decimal(str(mean.get("output", 0))) * rates.output
            ) / Decimal(1_000_000)
    return Estimate(
        model=runs * one_run,
        judge=runs * len(scenarios) * judge_usd_per_transcript,
        headroom=runs * headroom_usd_per_run,
    )


# --- the larger models' prices, for one opted-in run ----------------------------------


@contextlib.contextmanager
def larger_models_priced() -> Iterator[None]:
    """Adds the prices of Sonnet and Opus to `budget.PRICES` for the length of one run
    the owner approved, and removes exactly what it added on ANY exit, an exception
    included. Outside it, every port refuses them (`UnknownModelPrice`, nothing
    sent)."""
    added = [m for m in LARGER_MODEL_PRICES if m not in PRICES]
    for model in added:
        budget.PRICES[model] = LARGER_MODEL_PRICES[model]
    try:
        yield
    finally:
        for model in added:
            budget.PRICES.pop(model, None)
