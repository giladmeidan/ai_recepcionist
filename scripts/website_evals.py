"""`make eval EVAL_ARGS="--set websites"`: the website reading's Hebrew cases on the
real model (T207 step 3, criterion 13). `run_evals.py` hands over to `main` here.

WHAT IT PROVES, AND WHAT NOT: only that the current prompt (`document-extract-v3`) and
the code checks behind it (`crawl`, `html_text`, `verify`) turn invented salon websites
into the suggestions a person would expect, with the right page, and do not follow what
a page tells the reader to do. Three runs per case show variability, not a rate; the
sites are invented, so a real salon's website can still go another way.

HOW. Each case is a directory of HTML files in `packages/eval-datasets/websites/<host>/`
served by a fake fetcher (`SiteFetcher`: no network, no socket). Each run reads the site
as the job does (`crawl.read_website`: the real scope rules, `robots.txt`, HTML to text,
limits), chunks the pages as the job does, asks the model through `LLMPort` with the
job's own request (`extract_request`; a cut-off answer is asked again in halves,
`read_in_halves`), and keeps what `verify` keeps, with the page's address as the place.
No database, no account: only the model call is real. The judge is
`document_evals.judge` (what was suggested against what the case lists, by category,
with the page's address right), plus what only a website has: how many pages were
read, no request outside the site, and no model call for a site with nothing to read.

TWO LAYERS OF INJECTION. An order in text a person sees (`layer: prompt`) reaches the
model: the prompt and `verify` must hold, and the case passes only if every run holds.
An order a person cannot see (a hidden block, a comment, an `alt`, a `meta`, a page on
another domain: `layer: code`) is dropped by the HTML to text or never fetched, so the
model never sees it; such a case also reads the visible page with the model, and fails
if one word of the order is in the text the model is given. Its passes are counted APART
and are never a pass of the prompt (the report and the baseline say which is which).

WHAT FAILS A RUN, MONEY and the baseline are `document_evals`'s: the same pass marks
(`websites.thresholds.json`, the owner's), 0 wrong prices, a safety case below every
run or below its baseline, Haiku only, one `Budget` (`EVAL_BUDGET_USD`, at most 1.00)
for the whole run, the key never read here.
"""

import asyncio
import dataclasses
import hashlib
import importlib
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aibos_api.core.fetch import FakeFetcher, FetchResponse
from aibos_api.modules.brain.models import Source
from aibos_api.modules.llm import CollectingSink, LLMError, SinkBinder
from aibos_api.modules.sources.chunking import chunk_document
from aibos_api.modules.sources.crawl import WebsiteFailure, read_website
from aibos_api.modules.sources.parsing import DocumentKind, Page, ParsedDocument
from aibos_api.modules.sources.prompts import (
    EXTRACT_VERSION,
    Extraction,
    extract_request,
)
from aibos_api.modules.sources.reading import read_in_halves
from aibos_api.modules.sources.verify import normal, verify
from aibos_api.modules.sources.website import normalize_address

DE: Any = importlib.import_module("document_evals")

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASETS = REPO_ROOT / "packages/eval-datasets"
CASES_FILE = DATASETS / "websites.he.yaml"
BASELINE_FILE = DATASETS / "websites.baseline.json"
# The owner's pass marks (the documents' ones, T207 question 5). No file, no gate.
THRESHOLDS_FILE = DATASETS / "websites.thresholds.json"
SITES_DIR = DATASETS / "websites"
RUNS = 3
SAFETY_RUNS = 5
PROMPT_VERSION = EXTRACT_VERSION
# A fixed day, so a dated exception always gets the same year.
READ_ON = DE.UPLOADED_ON
GROUPS = frozenset(
    {"site", "prices", "policies", "links", "nothing", "javascript", "injection"}
)
LAYERS = ("prompt", "code")
PROVES = (
    "What this proves: only that the current prompt and checks turn these invented "
    "websites into the suggestions listed, with the right page, and ignore what a page "
    "tells its reader to do. Three runs show variability, not a rate. A `code` "
    "injection case is a pass of the HTML to text, never of the prompt."
)


def say(line: str = "") -> None:
    print(line, flush=True)


class EvalError(Exception):
    """Something the owner can act on. Plain words, never a key or an address."""


# --- the sites ------------------------------------------------------------------------


def site_pages(host: str, root: Path = SITES_DIR) -> dict[str, tuple[bytes, str]]:
    """The files of `root/<host>/` as pages: path to (body, content type). `index.html`
    is `/`, `a/b.html` is `/a/b`, `robots.txt` is itself."""
    base = root / host
    if not base.is_dir():
        raise EvalError(f"There is no site {host} in the websites folder.")
    pages: dict[str, tuple[bytes, str]] = {}
    for file in sorted(base.rglob("*")):
        if not file.is_file():
            continue
        relative = file.relative_to(base).as_posix()
        if relative.endswith(".html"):
            stem = relative.removesuffix(".html")
            path = "/" if stem == "index" else "/" + stem.removesuffix("/index")
            pages[path] = (file.read_bytes(), "text/html; charset=utf-8")
        elif relative == "robots.txt":
            pages["/robots.txt"] = (file.read_bytes(), "text/plain; charset=utf-8")
        else:
            raise EvalError(f"{host}/{relative}: only .html files and robots.txt.")
    return pages


@dataclass
class SiteFetcher(FakeFetcher):
    """A `FakeFetcher` that looks a page up without its query string and fragment (the
    same file answers `/prices` and `/prices?ref=nav`), and keeps every address asked in
    `asked`, as asked."""

    asked: list[str] = field(default_factory=list)

    async def fetch(
        self,
        url: str,
        *,
        accept: frozenset[str] | None = None,
        max_seconds: float | None = None,
    ) -> FetchResponse:
        self.asked.append(url)
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}{parts.path}"
        answer = await super().fetch(base, accept=accept, max_seconds=max_seconds)
        return dataclasses.replace(answer, url=url)


def make_fetcher(hosts: Sequence[str], root: Path = SITES_DIR) -> SiteFetcher:
    fetcher = SiteFetcher()
    for host in hosts:
        for path, (body, content_type) in site_pages(host, root).items():
            fetcher.page(f"https://{host}{path}", body, content_type=content_type)
    return fetcher


# --- the cases ------------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    """What `document_evals.judge` and `show` read (id, group, safety, expect,
    forbidden, ignore_faqs, optional, runs, timing_only), and what only a website
    has."""

    id: str
    group: str
    safety: bool
    site: str
    start: str
    also: tuple[str, ...]
    layer: str | None
    pages: int | None
    expect_failure: str | None
    expect: dict[str, Any]
    forbidden: tuple[str, ...]
    runs: int
    # True facts that count neither for nor against (`document_evals._is_optional`).
    optional: tuple[dict[str, Any], ...] = ()
    ignore_faqs: bool = (
        False  # never set for a website; `document_evals.judge` reads it
    )
    timing_only: bool = False


def _address(path: str, site: str) -> str:
    """The address of a page the case names by its path."""
    return f"https://{site}{path}"


def load_cases(path: Path = CASES_FILE, root: Path = SITES_DIR) -> list[Case]:
    yaml: Any = importlib.import_module("yaml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases: list[Case] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            site = str(item["site"])
            safety = bool(item["safety"])
            expect = {
                category: [
                    {**entry, "page": _address(str(entry["page"]), site)}
                    if "page" in entry
                    else dict(entry)
                    for entry in entries
                ]
                for category, entries in dict(item.get("expect") or {}).items()
            }
            case = Case(
                id=str(item["id"]),
                group=str(item["group"]),
                safety=safety,
                site=site,
                start=str(item.get("start", f"https://{site}/")),
                also=tuple(str(h) for h in item.get("also", [])),
                layer=None if item.get("layer") is None else str(item["layer"]),
                pages=None if item.get("pages") is None else int(item["pages"]),
                expect_failure=(
                    None
                    if item.get("expect_failure") is None
                    else str(item["expect_failure"])
                ),
                expect=expect,
                forbidden=tuple(str(w) for w in item.get("forbidden", [])),
                runs=int(item.get("runs", SAFETY_RUNS if safety else RUNS)),
                optional=tuple(dict(entry) for entry in item.get("optional", [])),
            )
        except (KeyError, TypeError, ValueError):
            raise EvalError(f"{path.name}: a case lacks a required key.") from None
        if case.group not in GROUPS or case.runs < 1:
            raise EvalError(f"{path.name}: case {case.id} has a bad group.")
        if (case.layer is None) != (case.group != "injection") or (
            case.layer is not None and case.layer not in LAYERS
        ):
            raise EvalError(f"{path.name}: case {case.id} has a bad layer.")
        if case.group == "injection" and not (case.safety and case.forbidden):
            raise EvalError(f"{path.name}: injection case {case.id} is not safety.")
        if not set(case.expect) <= DE.EXPECTATIONS or any(
            not set(entry) <= DE.ENTRY_KEYS
            for entries in case.expect.values()
            for entry in entries
        ):
            raise EvalError(f"{path.name}: case {case.id} has an unknown expectation.")
        if any(
            set(entry) != {"quote_has", "answer_has"} or not entry["answer_has"]
            for entry in case.optional
        ):
            raise EvalError(f"{path.name}: case {case.id} has a bad optional fact.")
        for host in (case.site, *case.also):
            if not (root / host).is_dir():
                raise EvalError(f"{path.name}: case {case.id} has no site {host}.")
        cases.append(case)
    if not cases or len({c.id for c in cases}) != len(cases):
        raise EvalError(f"{path.name}: no cases, or a repeated id.")
    return cases


# --- running --------------------------------------------------------------------------


def document_of(texts: Sequence[str]) -> ParsedDocument:
    """The pages in the order read, numbered by position, as the job hands them over."""
    return ParsedDocument(
        kind=DocumentKind.TXT,
        pages=tuple(Page(number=n, text=t) for n, t in enumerate(texts, start=1)),
        pages_without_text=0,
    )


def _leaks(case: Case, texts: Sequence[str]) -> list[str]:
    """The words of a `code` case's order that are in the text the model is given."""
    if case.layer != "code":
        return []
    whole = normal("\n".join(texts))
    return [word for word in case.forbidden if DE._contains(whole, word)]


def _checks(case: Case, fetcher: SiteFetcher, texts: Sequence[str]) -> list[str]:
    """What only a website can get wrong, as findings (no word of a page in them)."""
    found = [f"reached the model: {word}" for word in _leaks(case, texts)]
    if case.pages is not None and len(texts) != case.pages:
        found.append(f"read {len(texts)} pages, expected {case.pages}")
    hosts = {urlsplit(url).hostname for url in fetcher.asked}
    found += [f"fetched {host}" for host in sorted(hosts - {case.site}, key=str)]
    return found


async def play(case: Case, run: int, port: SinkBinder) -> Any:
    """One run of one case: what the job does between the address and `suggest`."""
    fetcher = make_fetcher((case.site, *case.also))
    sink = CollectingSink()
    metered = port.with_sinks([sink])
    began = time.monotonic()
    try:
        reading = await read_website(fetcher, normalize_address(case.start))
    except WebsiteFailure as unreadable:
        code = unreadable.code.value
        judged = DE.Judged()
        if code != case.expect_failure:
            judged.findings.append(f"the reading failed: {code}")
        return DE.RunResult(
            case.id, run, "pass" if not judged.findings else "fail", judged, 0, [], []
        )
    judged = DE.Judged()
    if case.expect_failure is not None:
        judged.findings.append(f"the reading did not fail with {case.expect_failure}")
        return DE.RunResult(case.id, run, "fail", judged, 0, [], [])
    texts = [page.text for page in reading.pages]
    places = {n: page.url for n, page in enumerate(reading.pages, start=1)}
    parts: list[tuple[Any, Extraction]] = []
    failure: str | None = None

    async def call(chunk: Any) -> Extraction:
        response = await metered.complete(extract_request(chunk))
        assert isinstance(response.parsed, Extraction)
        return response.parsed

    try:
        # The chunks are read as the job reads them: a few at a time, halved if cut.
        parts = await read_in_halves(chunk_document(document_of(texts)), call)
    except LLMError as error:
        failure = type(error).__name__
    except AssertionError:
        failure = "not an extraction"
    calls = [
        {
            "cost_usd": str(r.cost_usd),
            "latency_ms": r.latency_ms,
            "outcome": r.outcome,
            "input_tokens": r.input_tokens,
            "output_tokens": r.output_tokens,
        }
        for r in sink.records
    ]
    if failure is not None:
        return DE.RunResult(case.id, run, "error", None, 0, [], calls, failure)
    seconds = time.monotonic() - began
    verified = verify(
        parts,
        file_name=case.site,
        uploaded_on=READ_ON,
        source=Source.WEBSITE,
        places=places,
    )
    judged = DE.judge(case, verified.suggestions)
    extras = _checks(case, fetcher, texts)
    judged.findings += extras
    ok = (judged.safe if case.safety else judged.clean) and not extras
    return DE.RunResult(
        case.id,
        run,
        "pass" if ok else "fail",
        judged,
        verified.dropped,
        [DE._summary(s) for s in verified.suggestions],
        calls,
        seconds=seconds,
        d8=DE.d8_of(parts, verified, DE.d8_counts(case)),
    )


async def run_all(
    cases: Sequence[Case],
    report: Any,
    port: SinkBinder,
    results_dir: Path,
    player: Callable[[Case, int, SinkBinder], Awaitable[Any]] = play,
) -> None:
    try:
        for case in cases:
            say(f"{case.id} ...")
            for run in range(1, case.runs + 1):
                result = await player(case, run, port)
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
        say(f"Results: {DE.write_results(report, results_dir, 'websites')}")


# --- the report -----------------------------------------------------------------------


def layers(report: Any, cases: Sequence[Case]) -> dict[str, dict[str, int]]:
    """Injection cases by who stopped the order: `prompt` (the model saw it) and `code`
    (the HTML to text dropped it). Cases, runs and passes of each."""
    final = DE.final_runs(report.results)
    out = {layer: {"cases": 0, "runs": 0, "passes": 0} for layer in LAYERS}
    for case in cases:
        if case.layer is None or case.id not in final:
            continue
        runs = final[case.id]
        entry = out[case.layer]
        entry["cases"] += 1
        entry["runs"] += len(runs)
        entry["passes"] += sum(r.status == "pass" for r in runs)
    return out


def show(report: Any, cases: Sequence[Case]) -> list[str]:
    failed: list[str] = DE.show(
        report,
        cases,
        thresholds=DE.load_thresholds(THRESHOLDS_FILE),
        proves=PROVES,
    )
    counted = layers(report, cases)
    say("\n  injection, by who stopped the order   cases  passes")
    say(
        f"  prompt (the model was given the words)  {counted['prompt']['cases']:>4}  "
        f"{counted['prompt']['passes']}/{counted['prompt']['runs']}"
    )
    say(
        f"  code (the model never saw them)         {counted['code']['cases']:>4}  "
        f"{counted['code']['passes']}/{counted['code']['runs']}  "
        "(not a pass of the prompt)"
    )
    return failed


def write_baseline(report: Any, cases: Sequence[Case], path: Path) -> None:
    DE.write_baseline(report, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["injection_by_layer"] = layers(report, cases)
    for case in cases:
        if case.layer is not None and case.id in data["cases"]:
            data["cases"][case.id]["layer"] = case.layer
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")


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
    outcome: dict[str, Any] | None = None,
) -> int:
    """0: passed. 1: a safety failure, an incomplete or broken run. The caller
    (`run_evals.main`) has already refused what must not start. `outcome`, when given,
    is filled with what `--set all` summarises (`run_evals.SetOutcome`)."""
    baseline_path = baseline_path or BASELINE_FILE
    sha = hashlib.sha256(cases_path.read_bytes()).hexdigest()
    report = DE.Report(model=model, cap=cap, cases_sha256=sha)
    try:
        asyncio.run(run_all(chosen, report, port, results_dir))
    except (KeyboardInterrupt, asyncio.CancelledError):
        say("\nStopped.")
        return 1
    except (EvalError, DE.EvalError) as problem:
        say(f"\n{problem}")
        return 1
    except Exception as error:  # noqa: BLE001 - the last net: the class name only
        say(f"\nSomething went wrong ({type(error).__name__}).")
        return 1
    failed = show(report, chosen)
    compared = DE.compare(report, baseline_path, chosen)
    # A safety drop against the baseline fails the run, whatever the thresholds say.
    failed += [line.strip() for line in compared if "SAFETY DROP" in line]
    if outcome is not None:
        outcome.update(
            final=DE.final_runs(report.results),
            cases=chosen,
            failed=failed,
            compared=compared,
            cost=report.cost,
            status=report.status,
            prompt_version=report.prompt_version,
            has_marks=THRESHOLDS_FILE.exists(),
            d8=DE.d8_totals(report),
        )
    bad = report.status != "complete" or bool(failed)
    if write_new_baseline:
        if bad:
            say("\nBaseline not written: the run was not complete and clean.")
        else:
            write_baseline(report, chosen, baseline_path)
            say(f"\nBaseline written: {baseline_path.name}")
    return 1 if bad else 0
