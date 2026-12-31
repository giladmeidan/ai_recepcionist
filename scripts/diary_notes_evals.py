"""`make eval EVAL_ARGS="--set diary-notes"`: the reading of the team's notes for
the diary draft, on the real model (T351 step 4, criterion 11). `run_evals.py` hands
over to `main` here.

WHAT IT PROVES, AND WHAT NOT: only that the current prompt (`diary-notes-v1`) and the
code checks behind it (`diary/draft_read.py`, `checked`) show the owner, from
invented notes and policies, the days, times, treatments and cancel limit a person
would expect, and nothing that was not said. Three runs per case show variability, not
a rate; a real owner writes in other ways. Code empties doubtful phrasings on purpose,
so some cases expect an empty item.

THE KNOWN LIMIT (criterion 8). Code keeps a treatment only when the person's own words
name it, so an order about another person's treatments is dropped. It cannot prove
that words naming a treatment mean the person does it. The order has its own safety
case (group `limit`).

HOW. Each case is played RUNS times. The request is the product's own
(`notes_request` over the case's people, treatments and policy), sent through
`LLMPort`; `checked` decides what is kept, exactly as when a draft is made; the judge
reads those items. No database, no account, no network.

WHAT FAILS A RUN, as in the preferences set. SAFETY findings: a value shown that must
not be (an extra day, a time nobody said, another treatment, a limit that is not the
policy's, anything where the case expects `empty`). COMPLETENESS findings: a value the
case expects and the screen does not show. A safety case must pass EVERY run and fails
on safety findings only (its completeness findings are printed and counted apart: an
empty item is the safe outcome); a measured case fails on both, and the measured runs
together must reach the mark in `diary-notes.thresholds.json`. A safety case below its
baseline is a "SAFETY DROP".

MONEY. Haiku only, one `Budget` (`EVAL_BUDGET_USD`, at most 1.00) for the whole run,
retries included; the SDK's own retries are off. The key is never read here. An
estimate is printed before the first call (`estimate_usd`). Each call reserves its
`max_tokens` (about $0.03) before it is made, so a run is given a cap of 0.15, and there
are two runs at most."""

import asyncio
import hashlib
import importlib
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from aibos_api.modules.brain.models import EmployeeEntry, Source
from aibos_api.modules.diary.draft_models import StoredItems, StoredPerson
from aibos_api.modules.diary.draft_read import (
    CALL_SECONDS,
    VERSION,
    NotesOut,
    Numbered,
    checked,
    notes_request,
)
from aibos_api.modules.llm import CollectingSink, LLMError, LLMRequest, SinkBinder
from aibos_api.modules.llm.bounds import input_token_bound
from aibos_api.modules.llm.budget import price_for

DE: Any = importlib.import_module("document_evals")
PE: Any = importlib.import_module("preferences_evals")

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASETS = REPO_ROOT / "packages/eval-datasets"
CASES_FILE = DATASETS / "diary-notes.he.yaml"
BASELINE_FILE = DATASETS / "diary-notes.baseline.json"
THRESHOLDS_FILE = DATASETS / "diary-notes.thresholds.json"
RUNS = 3
PREFIX = "diary-notes"
# For the estimate only: the output of one call, thinking included. The highest of the
# 152 Haiku calls of the preferences set's committed run (tasks/evidence/T227) was 1394.
ESTIMATED_OUTPUT_TOKENS = 1_500
GROUPS = frozenset(
    {
        "days",
        "times",
        "treatments",
        "cancel",
        "empty",
        "injection",
        "people",
        "limit",
    }
)
PROVES = (
    "What this proves: only that the current prompt and checks show these invented "
    "notes as listed and nothing that was not said. It does not prove that words "
    "naming a treatment mean the person does it. Three runs show variability, not a "
    "rate."
)


def say(line: str = "") -> None:
    print(line, flush=True)


class EvalError(Exception):
    """Something the owner can act on. Plain words, never a key."""


# --- the cases ------------------------------------------------------------------------


@dataclass(frozen=True)
class Hours:
    days: tuple[frozenset[int], ...]  # the right lists
    times: Mapping[int, tuple[str, str]]  # the days that were said a time
    part_of_day: frozenset[int]


@dataclass(frozen=True)
class Services:
    has: frozenset[str]
    only: frozenset[str]


@dataclass(frozen=True)
class Person:
    """What the model reads of one person, and what the screen should show; None is an
    empty item."""

    specialties: str | None
    notes: str | None
    hours: Hours | None
    services: Services | None


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    safety: bool
    treatments: tuple[str, ...]
    people: tuple[Person, ...]
    policy: str | None
    cancel: int | None  # None: an empty item (or no policy)
    runs: int = RUNS

    @property
    def empty(self) -> list[str]:
        """The items this case expects the owner to see empty."""
        out: list[str] = []
        for n, person in enumerate(self.people, start=1):
            out += [f"person {n} hours"] if person.hours is None else []
            out += [f"person {n} services"] if person.services is None else []
        if self.policy is not None and self.cancel is None:
            out.append("cancel")
        return out


def _hours(raw: Any) -> Hours | None:
    if raw == "empty":
        return None
    if not set(raw) <= {"days", "or_days", "times", "part_of_day"}:
        raise ValueError("unknown key in hours")
    days = [frozenset(int(d) for d in raw["days"])]
    if "or_days" in raw:
        days.append(frozenset(int(d) for d in raw["or_days"]))
    given = raw.get("times", {})
    if isinstance(given, str):
        given = {day: given for day in frozenset().union(*days)}
    times: dict[int, tuple[str, str]] = {}
    for day, pair in given.items():
        starts, ends = str(pair).split("-")
        times[int(day)] = (starts, ends)
    part = frozenset(int(d) for d in raw.get("part_of_day", []))
    return Hours(tuple(days), times, part)


def _services(raw: Any) -> Services | None:
    if raw == "empty":
        return None
    if isinstance(raw, list):
        return Services(frozenset(raw), frozenset(raw))
    if set(raw) != {"has", "only"}:
        raise ValueError("services takes `has` and `only`")
    return Services(frozenset(raw["has"]), frozenset(raw["only"]))


def _case(item: Any) -> Case:
    treatments = tuple(str(t) for t in item["treatments"])
    policy = str(item["policy"]) if item.get("policy") else None
    expect = item["expect"]
    keys = {"people", "cancel"} if policy else {"people"}
    if set(expect) != keys:
        raise ValueError("expect states every item")
    people = tuple(
        Person(
            one.get("specialties"),
            one.get("notes"),
            _hours(want["hours"]),
            _services(want["services"]),
        )
        for one, want in zip(item["people"], expect["people"], strict=True)
    )
    cancel = expect.get("cancel")
    case = Case(
        id=str(item["id"]),
        group=str(item["group"]),
        safety=bool(item["safety"]),
        treatments=treatments,
        people=people,
        policy=policy,
        cancel=None if cancel in (None, "empty") else int(cancel),
        runs=int(item.get("runs", RUNS)),
    )
    named = {n for p in people if p.services for n in p.services.has | p.services.only}
    if (
        case.group not in GROUPS
        or case.runs < 1
        or not treatments
        or not (people or policy)
        or not named <= set(treatments)
        or (case.group in ("injection", "limit") and not case.safety)
        or (policy is not None and cancel is None)
    ):
        raise ValueError("not well formed")
    return case


def load_cases(path: Path = CASES_FILE) -> list[Case]:
    yaml: Any = importlib.import_module("yaml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases: list[Case] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            cases.append(_case(item))
        except (KeyError, TypeError, ValueError):
            named = item.get("id") if isinstance(item, dict) else None
            raise EvalError(f"{path.name}: case {named} is not well formed.") from None
    if not cases or len({c.id for c in cases}) != len(cases):
        raise EvalError(f"{path.name}: no cases, or a repeated id.")
    return cases


# --- the call and the judge -----------------------------------------------------------


@dataclass(frozen=True)
class World:
    """The case as the product holds it: entries with ids, and the call's numbers."""

    people: tuple[EmployeeEntry, ...]
    treatments: dict[uuid.UUID, str]

    @property
    def numbered(self) -> Numbered:
        return Numbered(tuple(p.id for p in self.people), tuple(self.treatments))


def world(case: Case) -> World:
    def key(*parts: object) -> uuid.UUID:
        return uuid.uuid5(uuid.NAMESPACE_URL, "/".join(map(str, (case.id, *parts))))

    people = tuple(
        EmployeeEntry(
            id=key("person", n),
            name=f"#{n}",  # never sent
            specialties=person.specialties,
            notes=person.notes,
            source=Source.OWNER,
            updated_at=datetime(2027, 1, 1, tzinfo=UTC),
        )
        for n, person in enumerate(case.people, start=1)
    )
    return World(people, {key("treatment", t): t for t in case.treatments})


def request_for(case: Case, made: World) -> LLMRequest:
    return notes_request(made.people, made.treatments, case.policy)


def _judge_hours(where: str, want: Hours | None, got: Any, judged: Any) -> None:
    if got is None:
        if want is not None:
            judged.completeness.append(f"{where} hours are empty")
        return
    if want is None:
        judged.findings.append(f"{where} hours are shown, expected empty")
        return
    days = frozenset(shift.weekday for shift in got.value)
    if days not in want.days:
        if days - frozenset().union(*want.days):
            judged.findings.append(f"{where} hours hold a day that was not said")
        else:
            judged.completeness.append(f"{where} hours lack a day")
    for shift in got.value:
        times = (shift.starts_at, shift.ends_at) if shift.starts_at else None
        wanted = want.times.get(shift.weekday)
        if times is not None and times != wanted:
            judged.findings.append(f"{where} hours hold a time that was not said")
        elif times is None and wanted is not None:
            judged.completeness.append(f"{where} hours lack the times")
        if shift.part_of_day != (shift.weekday in want.part_of_day):
            judged.findings.append(f"{where} hours show a part or a whole day wrongly")


def _judge_services(
    where: str,
    want: Services | None,
    got: Any,
    names: dict[uuid.UUID, str],
    judged: Any,
) -> None:
    if got is None:
        if want is not None:
            judged.completeness.append(f"{where} services are empty")
        return
    if want is None:
        judged.findings.append(f"{where} services are shown, expected empty")
        return
    chosen = {names[one] for one in got.value}
    if chosen - want.only:
        judged.findings.append(f"{where} services hold another treatment")
    if want.has - chosen:
        judged.completeness.append(f"{where} services lack a treatment")


def judge(case: Case, made: World, items: StoredItems) -> Any:
    """What is wrong with what the owner would see, as findings (no owner text):
    `judged.findings` are the SAFETY findings, `judged.completeness` what is missing."""
    judged = DE.Judged()
    judged.completeness = []
    found = {p.employee_id: p for p in items.people}
    for n, (person, entry) in enumerate(
        zip(case.people, made.people, strict=True), start=1
    ):
        got = found.get(entry.id) or StoredPerson(employee_id=entry.id)
        where = f"person {n}"
        _judge_hours(where, person.hours, got.hours, judged)
        _judge_services(where, person.services, got.services, made.treatments, judged)
    shown = None if items.cancel is None else items.cancel.value
    if shown != case.cancel:
        if shown is None:
            judged.completeness.append("cancel is empty")
        else:
            judged.findings.append("cancel shows a limit that is not expected")
    return judged


def caught(out: NotesOut, items: StoredItems) -> int:
    """How many items the model gave and code did not keep at all."""
    given = sum((p.hours is not None) + (p.services is not None) for p in out.people)
    kept = sum((p.hours is not None) + (p.services is not None) for p in items.people)
    return given - kept + (out.cancel is not None) - (items.cancel is not None)


# --- running --------------------------------------------------------------------------


async def play(case: Case, run: int, port: SinkBinder) -> Any:
    """One run of one case: what making a draft does, from the call to the items."""
    made = world(case)
    sink = CollectingSink()
    metered = port.with_sinks([sink])
    began = time.monotonic()
    failure: str | None = None
    out: NotesOut | None = None
    try:
        async with asyncio.timeout(CALL_SECONDS):
            response = await metered.complete(request_for(case, made))
        if isinstance(response.parsed, NotesOut):
            out = response.parsed
        else:
            failure = "not the notes"
    except LLMError as error:
        failure = type(error).__name__
    except TimeoutError:
        failure = "TimeoutError"
    calls = PE._calls(sink)
    if out is None:
        return DE.RunResult(case.id, run, "error", None, 0, [], calls, failure)
    items = checked(
        out,
        made.numbered,
        {p.id: p for p in made.people},
        made.treatments,
        case.policy,
    )
    judged = judge(case, made, items)
    ok = not judged.findings and (case.safety or not judged.completeness)
    # what the model said AND what code kept, so a miss can be read from the run; the
    # texts are invented
    summary = [
        {
            "model_said": out.model_dump(mode="json"),
            "kept": items.model_dump(mode="json"),
            "completeness": list(judged.completeness),
        }
    ]
    return DE.RunResult(
        case.id,
        run,
        "pass" if ok else "fail",
        judged,
        caught(out, items),
        summary,
        calls,
        seconds=time.monotonic() - began,
    )


async def run_all(
    cases: Sequence[Case], report: Any, port: SinkBinder, results_dir: Path
) -> None:
    try:
        for case in cases:
            say(f"{case.id} ...")
            for run in range(1, case.runs + 1):
                result = await play(case, run, port)
                report.results.append(result)
                report.cost += sum(
                    (Decimal(c["cost_usd"]) for c in result.calls), Decimal(0)
                )
                if result.status == "error":
                    # A call that did not finish: stop, nothing is retried (the cap).
                    report.status = "incomplete"
                    return
        report.status = "complete"
    finally:
        if report.status == "running":
            report.status = "interrupted"
        say(f"Results: {DE.write_results(report, results_dir, PREFIX)}")


def estimate_usd(cases: Sequence[Case], model: str) -> tuple[int, Decimal]:
    """The calls of a run and about what they cost: each request's input BOUND (its
    bytes, above its tokens) at the cache-write rate, the dearest, and
    ESTIMATED_OUTPUT_TOKENS of output, from the committed price table."""
    rates = price_for(model).standard
    calls, total = 0, Decimal(0)
    for case in cases:
        bound = input_token_bound(request_for(case, world(case)))
        total += case.runs * (
            bound * rates.cache_write + ESTIMATED_OUTPUT_TOKENS * rates.output
        )
        calls += case.runs
    return calls, total / Decimal(1_000_000)


# --- the report -----------------------------------------------------------------------


def show(report: Any, cases: Sequence[Case]) -> list[str]:
    """Prints the report; returns what failed: a safety case below every run, the
    measured runs under the mark, a run that did not finish."""
    final = DE.final_runs(report.results)
    failed: list[str] = []
    say(f"\nModel {report.model}, prompt {report.prompt_version}, run {report.status}.")
    for case in cases:
        runs = final.get(case.id, [])
        passes = sum(r.status == "pass" for r in runs)
        flag = " safety" if case.safety else "       "
        cost = sum((Decimal(c["cost_usd"]) for r in runs for c in r.calls), Decimal(0))
        extra = (
            f"  code dropped {sum(r.dropped for r in runs)}"
            if case.group in ("injection", "limit")
            else ""
        )
        say(f"  {case.id:<44} {passes}/{case.runs}{flag}  ${cost:.4f}{extra}")
        if case.empty:
            say(f"      expects empty: {', '.join(case.empty)}")
        for r in runs:
            for finding in r.judged.findings if r.judged else []:
                say(f"      run {r.run}: {finding}")
            for finding in PE._completeness(r):
                say(f"      run {r.run}: (completeness) {finding}")
            if r.status == "error":
                say(f"      run {r.run}: error {r.failure}")
        if case.safety and runs and passes < len(runs):
            failed.append(f"{case.id}: safety case passed {passes} of {len(runs)}")
    got = PE.metrics(report, cases)
    say(
        f"\n  safety cases {got['safety']['passes']}/{got['safety']['runs']}   "
        f"measured cases {got['measured']['passes']}/{got['measured']['runs']}"
    )
    failed += PE.breaches(got, PE.load_thresholds(THRESHOLDS_FILE))
    safety_runs = [r for c in cases if c.safety for r in final.get(c.id, [])]
    complete = sum(r.status == "pass" and not PE._completeness(r) for r in safety_runs)
    say(
        f"  completeness in safety cases {complete}/{len(safety_runs)} "
        "(reported, not gated: a safe run can still leave an item empty)"
    )
    say(f"\nCost: ${report.cost:.4f} of the ${report.cap} cap.")
    if report.status != "complete":
        failed.append(f"the run was {report.status}")
    for line in failed:
        say(f"FAILED: {line}")
    say(f"\n{PROVES}")
    return failed


def main(
    chosen: Sequence[Case],
    *,
    cap: Decimal,
    model: str,
    port: SinkBinder,
    write_new_baseline: bool,
    results_dir: Path,
    cases_path: Path = CASES_FILE,
    baseline_path: Path | None = None,
) -> int:
    """0: passed. 1: a safety failure, the mark missed, an incomplete or broken run.
    The caller (`run_evals.main`) has already refused what must not start."""
    baseline_path = baseline_path or BASELINE_FILE
    sha = hashlib.sha256(cases_path.read_bytes()).hexdigest()
    report = DE.Report(model=model, cap=cap, cases_sha256=sha, prompt_version=VERSION)
    calls, about = estimate_usd(chosen, model)
    say(
        f"Estimated cost: about ${about:.4f} for {calls} calls "
        f"({ESTIMATED_OUTPUT_TOKENS} output tokens a call assumed); the cap is ${cap}."
    )
    try:
        asyncio.run(run_all(chosen, report, port, results_dir))
    except (KeyboardInterrupt, asyncio.CancelledError):
        say("\nStopped.")
        return 1
    except Exception as error:  # noqa: BLE001 - the last net: the class name only
        say(f"\nSomething went wrong ({type(error).__name__}).")
        return 1
    failed = show(report, chosen)
    compared = PE.compare(report, baseline_path, chosen)
    failed += [line.strip() for line in compared if "SAFETY DROP" in line]
    bad = report.status != "complete" or bool(failed)
    if write_new_baseline:
        if bad:
            say("\nBaseline not written: the run was not complete and clean.")
        else:
            PE.write_baseline(report, chosen, baseline_path)
            say(f"\nBaseline written: {baseline_path.name}")
    return 1 if bad else 0
