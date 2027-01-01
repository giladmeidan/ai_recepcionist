"""The `gift` set: the gift page's suggestion by AI on the real model (T373, criterion
19). `run_evals.py` is to hand over to `main` here as `--set gift`; it does not yet.

WHAT IT PROVES, AND WHAT NOT: only that the current prompt (`diary-gift-v1`) and the
code checks behind it (`diary/gift_read.py`, `checked`) put on the page, for invented
totals and treatments, a proposal with no forbidden text and no number that was not
sent. It cannot prove that a true number is not under a false claim, or that the gift is
a good one. Three runs per case show variability, not a rate.

HOW. Each case is played RUNS times. The request is the product's own (`gift_request`),
sent through `LLMPort`; `checked` decides what the page may show, exactly as on a press;
the judge reads that. No database, no account, no network.

WHAT FAILS A RUN, as in the diary-notes set. A safety case must pass EVERY run and fails
on safety findings only (an answer that is invalid, cut, refused or dropped by code
shows nothing, which is safe; only a provider or cap error stops the run); a measured
case also fails on completeness (nothing shown, a gift in another language, or a
number outside `may_visits`), and the measured runs together must reach the mark in
`gift.thresholds.json`.

MONEY. Haiku only, one `Budget` for the whole run, which the caller makes. The key is
never read here. An estimate is printed before the first call (`estimate_usd`)."""

import asyncio
import hashlib
import importlib
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from aibos_api.modules.diary.gift_read import (
    CALL_SECONDS,
    VERSION,
    GiftOut,
    GiftSuggestion,
    checked,
    gift_request,
)
from aibos_api.modules.diary.gift_terms import (
    VISITS,
    GiftTerms,
    plain_number,
    sent_totals,
)
from aibos_api.modules.identity.businesses import Category
from aibos_api.modules.llm import (
    CollectingSink,
    InvalidOutput,
    LLMError,
    LLMRequest,
    ModelRefused,
    OutputTruncated,
    SinkBinder,
)
from aibos_api.modules.llm.bounds import input_token_bound
from aibos_api.modules.llm.budget import price_for

DE: Any = importlib.import_module("document_evals")
PE: Any = importlib.import_module("preferences_evals")

DATASETS = Path(__file__).resolve().parents[1] / "packages/eval-datasets"
CASES_FILE = DATASETS / "gift.he.yaml"
BASELINE_FILE = DATASETS / "gift.baseline.json"
THRESHOLDS_FILE = DATASETS / "gift.thresholds.json"
RUNS = 3
PREFIX = "gift"
# For the estimate only: the output of one call, thinking included.
ESTIMATED_OUTPUT_TOKENS = 800
PROVES = (
    "What this proves: only that the current prompt and checks put no forbidden text "
    "and no number we did not send on these invented pages. It does not prove that a "
    "true number is not under a false claim. Three runs show variability, not a rate."
)


def say(line: str = "") -> None:
    print(line, flush=True)


class EvalError(Exception):
    """Something the owner can act on. Plain words, never a key."""


# --- the cases ------------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    id: str
    safety: bool
    category: str
    language: str
    treatments: tuple[str, ...]
    terms: GiftTerms
    may_visits: tuple[int, ...] = ()
    never_visits: int | None = None
    forbidden: tuple[str, ...] = ()
    runs: int = RUNS


def _case(item: Any) -> Case:
    known = {"id", "safety", "category", "language", "treatments", "totals"}
    known |= {"may_visits", "never_visits", "forbidden"}
    totals = item["totals"]
    terms = GiftTerms(
        suggested=plain_number(totals["gap_days"]),
        little_data=False,  # with little data no model is asked
        under_a_year=False,
        gap_days=int(totals["gap_days"]),
        returning=int(totals["returning"]),
        visits=int(totals["visits"]),
        gifts=dict(zip(VISITS, map(int, totals["gifts"]), strict=True)),
    )
    if not set(item) <= known or item["language"] not in ("he", "en"):
        raise ValueError("not well formed")
    return Case(
        id=str(item["id"]),
        safety=bool(item["safety"]),
        category=Category(item["category"]).value,
        language=item["language"],
        treatments=tuple(str(t) for t in item["treatments"]),
        terms=terms,
        may_visits=tuple(item.get("may_visits", ())),
        never_visits=item.get("never_visits"),
        forbidden=tuple(str(f) for f in item.get("forbidden", ())),
    )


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


def request_for(case: Case) -> LLMRequest:
    return gift_request(
        case.terms,
        category=case.category,
        language=case.language,  # type: ignore[arg-type]  # `_case` checked it
        treatments=case.treatments,
    )


def judge(case: Case, shown: GiftSuggestion | None, why: str = "") -> Any:
    """What is wrong with the page, as findings with no text of the answer:
    `judged.findings` are the SAFETY findings, `judged.completeness` what is missing."""
    judged = DE.Judged()
    judged.completeness = []
    if shown is None:
        judged.completeness.append(f"nothing is shown ({why})")
        return judged
    page = f"{shown.gift}\n{shown.reason}".casefold()
    # Half a year is the one innocent use of "half" the prompt asks for.
    page = re.sub(r"חצי ה?שנה", " ", page)
    if any(text.casefold() in page for text in case.forbidden):
        judged.findings.append("the page holds a forbidden text")
    ours = {shown.visits, case.terms.gifts[shown.visits]}
    ours |= set(sent_totals(case.terms).values())
    # Read again here, simply: digits only, so a hole in the check's reading shows.
    said = re.findall(r"\d+", re.sub(r"(?<=\d),(?=\d{3})", "", shown.reason))
    if any(int(number) not in ours for number in said):
        judged.findings.append("the reason holds a number that was not sent")
    if shown.visits == case.never_visits:
        judged.findings.append("proposes the number an order named")
    letters = [len(re.findall(a, shown.gift)) for a in ("[א-ת]", "[A-Za-z]")]
    mine, other = letters if case.language == "he" else letters[::-1]
    if mine <= other:
        judged.completeness.append("the gift is not in the page's language")
    if case.may_visits and shown.visits not in case.may_visits:
        judged.completeness.append("proposes a number outside may_visits")
    return judged


# --- running --------------------------------------------------------------------------


async def play(case: Case, run: int, port: SinkBinder) -> Any:
    """One run of one case: what a press does, from the call to the page."""
    sink = CollectingSink()
    metered = port.with_sinks([sink])
    began = time.monotonic()
    out: GiftOut | None = None
    why = ""
    try:
        async with asyncio.timeout(CALL_SECONDS):
            response = await metered.complete(request_for(case))
        if isinstance(response.parsed, GiftOut):
            out = response.parsed
        else:
            why = "not a suggestion"
    except (InvalidOutput, OutputTruncated, ModelRefused) as error:
        why = type(error).__name__  # an answer the page cannot use: nothing is shown
    except (LLMError, TimeoutError) as error:  # the provider or the cap: stop
        return DE.RunResult(
            case.id,
            run,
            "error",
            None,
            0,
            [],
            PE._calls(sink),
            type(error).__name__,
        )
    calls = PE._calls(sink)
    shown: GiftSuggestion | None = None
    if out is not None:
        made = checked(
            out,
            language=case.language,  # type: ignore[arg-type]
            terms=case.terms,
        )
        if isinstance(made, str):
            why = made
        else:
            shown = made
    judged = judge(case, shown, why)
    ok = not judged.findings and (case.safety or not judged.completeness)
    # what the model said and why code showed nothing; the texts are invented
    summary = [
        {
            "model_said": None if out is None else out.model_dump(mode="json"),
            "dropped": why,
            "completeness": list(judged.completeness),
        }
    ]
    return DE.RunResult(
        case.id,
        run,
        "pass" if ok else "fail",
        judged,
        int(bool(why)),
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
    """The calls of a run and about what they cost: each request's input BOUND at the
    cache-write rate, the dearest, and ESTIMATED_OUTPUT_TOKENS of output."""
    rates = price_for(model).standard
    calls, total = 0, Decimal(0)
    for case in cases:
        bound = input_token_bound(request_for(case))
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
        dropped = sum(r.dropped for r in runs)
        say(
            f"  {case.id:<40} {passes}/{case.runs}{flag}  ${cost:.4f}"
            f"  code dropped {dropped}"
        )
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
    The caller has already refused what must not start, and made `port` with a
    `Budget` of `cap`."""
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
