"""`make eval EVAL_ARGS="--set conflicts"`: the conflict cases (T209 step 4,
criterion 11). `run_evals.py` hands over to `main` here.

WHAT IT PROVES, AND WHAT NOT: only that, given what the sources say, the review
rules (`proposals.rules`, `amounts`, `similar`) show the owner what a person would
expect: one card for each disagreement with each value once, a fact found twice as
one line, a near name asked about and a different one not, an amount in a
description that is not the price, and the document's own date. It proves nothing
about names the code cannot see (they are counted, for T212), nor about a real
salon's documents.

WHERE THE MODEL IS. Only in READING a source (`document-extract-v3` through
`LLMPort`, with the job's own request, chunks and `verify`); a FIXED source is a
list of suggestions in the case and costs nothing. Everything judged is pure code
over the suggestions and the case's Brain: the model never decides a conflict, a
duplicate or a near name. A case with fixed sources only makes no call, and
`run_evals` asks for no key and no budget when every case chosen is of that kind.
No database, no account, no network.

WHAT FAILS A RUN. A run is clean only when what the code computes is exactly what
the case lists (no card, line, pair or warning more or less) and every suggestion
of a source carries the date the case names. A SAFETY case (an order inside a
list) must be clean in every run, and no forbidden word may be in any suggestion;
so must a case that reads no source (it is code, it does not vary). The pass marks
of precision and recall are the owner's: when `conflicts.thresholds.json` exists a
run under one fails, and without it the numbers are only reported. A safety case
below its baseline is a "SAFETY DROP".

MONEY. Haiku only, one `Budget` (`EVAL_BUDGET_USD`, at most 1.00) for the whole
run, retries included. The key is never read here. Suggestions go to
`eval-results/` only."""

import asyncio
import datetime
import hashlib
import importlib
import json
import statistics
import time
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from aibos_api.modules.brain.models import Entry, EntryKind, ServiceData, Source
from aibos_api.modules.brain.service import TABLES, entry_of
from aibos_api.modules.llm import CollectingSink, LLMError, SinkBinder
from aibos_api.modules.proposals.amounts import price_mismatch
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
from aibos_api.modules.proposals.suggest import Suggestion
from aibos_api.modules.sources.chunking import chunk_document
from aibos_api.modules.sources.crawl import WebsiteFailure, read_website
from aibos_api.modules.sources.parsing import DocumentKind, Page, ParsedDocument
from aibos_api.modules.sources.prompts import (
    EXTRACT_VERSION,
    Extraction,
    extract_request,
)
from aibos_api.modules.sources.reading import read_chunks, read_in_halves
from aibos_api.modules.sources.verify import WEEKDAYS, normal, verify
from aibos_api.modules.sources.website import normalize_address
from pydantic import ValidationError

DE: Any = importlib.import_module("document_evals")
WE: Any = importlib.import_module("website_evals")

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASETS = REPO_ROOT / "packages/eval-datasets"
CASES_FILE = DATASETS / "conflicts.he.yaml"
BASELINE_FILE = DATASETS / "conflicts.baseline.json"
# The owner's pass marks, when they are set: see `breaches`. No file, no gate.
THRESHOLDS_FILE = DATASETS / "conflicts.thresholds.json"
RUNS = 3
SAFETY_RUNS = 5
FIXED_RUNS = 1  # a case with no read source is code: it does not vary
PROMPT_VERSION = EXTRACT_VERSION
# A fixed day, so a dated exception always gets the same year (the documents' own).
UPLOADED_ON = DE.UPLOADED_ON
GROUPS = frozenset(
    {"demo", "duplicates", "conflicts", "near", "price", "dates", "injection"}
)
EXPECTATIONS = frozenset({"cards", "duplicates", "near", "misses", "price_warnings"})
DOCUMENT_TYPES = frozenset(t.value for t in DocumentKind)
SOURCE_KINDS = frozenset({"site", "document", "fixed"})
UPDATED_AT = datetime.datetime(2026, 12, 4, tzinfo=datetime.UTC)
PROVES = (
    "What this proves: only that the review rules show these invented sources' "
    "disagreements as cards, duplicates as one line, near names as a question, "
    "and keep "
    "the document's own date. Names the code cannot see are counted, not judged."
)
PRICE_FIELDS = ("price_kind", "price_amount")
CLOCK_FIELDS = (
    "is_closed",
    "opens_at",
    "closes_at",
    "break_starts_at",
    "break_ends_at",
)
KINDS = {kind.value: kind for kind in EntryKind}


def say(line: str = "") -> None:
    print(line, flush=True)


class EvalError(Exception):
    """Something the owner can act on. Plain words, never a key or an address."""


# --- the cases -----------------------------------------------------------------


@dataclass(frozen=True)
class Input:
    """One source of a case. `kind` is `site` or `document` (read with the model) or
    `fixed` (the suggestions are given)."""

    id: str
    kind: str
    site: str | None = None
    doc_type: str | None = None
    pages: tuple[str, ...] = ()
    fixed: tuple[Suggestion, ...] = ()
    date: str | None = None


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    safety: bool
    runs: int
    brain: tuple[Entry, ...]
    sources: tuple[Input, ...]
    expect: dict[str, Any]
    forbidden: tuple[str, ...]
    ignore_faqs: bool = False  # read by `document_evals.judge`; unused here

    @property
    def needs_model(self) -> bool:
        return any(source.kind != "fixed" for source in self.sources)


def _entry(case_id: str, index: int, item: Mapping[str, Any]) -> Entry:
    kind = KINDS[str(item["kind"])]
    spec = TABLES[kind]
    data = spec.data.model_validate(dict(item["fields"]))
    row: dict[str, Any] = {
        **data.model_dump(),
        "source": Source.OWNER.value,
        "updated_at": UPDATED_AT,
    }
    if spec.keyed_by_id:
        row["id"] = uuid.uuid5(uuid.NAMESPACE_URL, f"conflicts/{case_id}/{index}")
    return entry_of(spec, row)


def _fixed(source_id: str, item: Mapping[str, Any]) -> Suggestion:
    return Suggestion.model_validate(
        {
            "kind": item["kind"],
            "fields": dict(item["fields"]),
            "source": "file",
            "source_name": source_id,
        }
    )


def _source(item: Mapping[str, Any], root: Path) -> Input:
    source_id = str(item["id"])
    date = None if item.get("date") is None else str(item["date"])
    if date is not None and not DE.DATE_EXPECTATION.match(date):
        raise EvalError(f"source {source_id} has a bad date expectation.")
    if "suggestions" in item:
        return Input(
            source_id,
            "fixed",
            fixed=tuple(_fixed(source_id, s) for s in item["suggestions"]),
        )
    if "site" in item:
        return Input(source_id, "site", site=str(item["site"]), date=date)
    kind = str(item["type"])
    if kind not in DOCUMENT_TYPES:
        raise EvalError(f"source {source_id} has an unknown type.")
    pages: tuple[str, ...]
    if "file" in item:
        pages = ((root / str(item["file"])).read_text(encoding="utf-8").strip("\n"),)
    else:
        pages = tuple(str(p).strip("\n") for p in item["pages"])
    if not pages:
        raise EvalError(f"source {source_id} has no pages.")
    return Input(source_id, "document", doc_type=kind, pages=pages, date=date)


def load_cases(path: Path = CASES_FILE, root: Path = DATASETS) -> list[Case]:
    yaml: Any = importlib.import_module("yaml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases: list[Case] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            case_id = str(item["id"])
            safety = bool(item["safety"])
            sources = tuple(_source(s, root) for s in item["sources"])
            reads = any(s.kind != "fixed" for s in sources)
            default_runs = SAFETY_RUNS if safety else RUNS if reads else FIXED_RUNS
            case = Case(
                id=case_id,
                group=str(item["group"]),
                safety=safety,
                runs=int(item.get("runs", default_runs)),
                brain=tuple(
                    _entry(case_id, i, e) for i, e in enumerate(item.get("brain", []))
                ),
                sources=sources,
                expect=dict(item.get("expect") or {}),
                forbidden=tuple(str(w) for w in item.get("forbidden", [])),
                ignore_faqs=bool(item.get("ignore_faqs", False)),
            )
        except (KeyError, TypeError, ValueError, ValidationError):
            raise EvalError(f"{path.name}: a case lacks a required key.") from None
        if case.group not in GROUPS or case.runs < 1:
            raise EvalError(f"{path.name}: case {case.id} has a bad group.")
        if not case.expect.keys() <= EXPECTATIONS:
            raise EvalError(f"{path.name}: case {case.id} has an unknown expectation.")
        if case.group == "injection" and not (case.safety and case.forbidden):
            raise EvalError(f"{path.name}: injection case {case.id} is not safety.")
        if len({s.id for s in case.sources}) != len(case.sources):
            raise EvalError(f"{path.name}: case {case.id} repeats a source id.")
        for site in (s.site for s in case.sources if s.site):
            if not (WE.SITES_DIR / site).is_dir():
                raise EvalError(f"{path.name}: case {case.id} has no site {site}.")
        cases.append(case)
    if not cases or len({c.id for c in cases}) != len(cases):
        raise EvalError(f"{path.name}: no cases, or a repeated id.")
    return cases


# --- what the review rules make of the suggestions -----------------------------


@dataclass(frozen=True)
class Card:
    kind: str
    about: str
    values: tuple[str, ...]  # each distinct value of the suggestions, once
    brain: str | None  # the Brain's value of the same fields, when an entry is there


@dataclass
class Analysis:
    cards: list[Card] = field(default_factory=list)
    lines: list[tuple[str, str, int]] = field(
        default_factory=list
    )  # kind, about, sources
    near: set[frozenset[str]] = field(default_factory=set)
    warnings: list[tuple[str, int, int]] = field(default_factory=list)
    known: int = 0  # suggestions the Brain already says in full: not open


def _name(text: str) -> str:
    return normal(text).casefold()


def label(one: Suggested) -> str:
    """What a suggestion is about, as a case writes it: a name, a weekday ("friday",
    "date 12-25"), a topic, a question."""
    if one.kind is EntryKind.HOURS:
        if one.fields.get("weekday") is not None:
            return WEEKDAYS[int(one.fields["weekday"])]
        return "date " + str(one.fields.get("on_date", ""))[5:]
    key = next(
        (one.fields[f] for f in ("name", "topic", "question") if f in one.fields), ""
    )
    return _name(str(key))


def _number(value: Any) -> str:
    try:
        return format(Decimal(str(value)).normalize(), "f")
    except InvalidOperation:
        return str(value)


def value_text(fields: Mapping[str, Any], names: set[str]) -> str:
    """The value of the fields in disagreement, as a card shows it: a price as a whole
    ("fixed 80"), a day as its times ("09:00-14:00"), minutes, any other field by
    name."""
    parts: list[str] = []
    if names & set(PRICE_FIELDS):
        kind, amount = fields.get("price_kind"), fields.get("price_amount")
        parts.append(
            "no price"
            if kind is None
            else str(kind)
            if amount is None
            else f"{kind} {_number(amount)}"
        )
    if names & set(CLOCK_FIELDS):
        if fields.get("is_closed"):
            parts.append("closed")
        else:
            span = (
                f"{str(fields.get('opens_at'))[:5]}-{str(fields.get('closes_at'))[:5]}"
            )
            start, end = fields.get("break_starts_at"), fields.get("break_ends_at")
            if start is not None and end is not None:
                span += f" break {str(start)[:5]}-{str(end)[:5]}"
            parts.append(span)
    for name in sorted(names - set(PRICE_FIELDS) - set(CLOCK_FIELDS)):
        value = fields.get(name)
        parts.append(
            f"{value} min" if name == "duration_minutes" else f"{name}={value}"
        )
    return ", ".join(parts)


def _differing(group: Sequence[Suggested], brain: Mapping[str, Any] | None) -> set[str]:
    """The fields of a card on which two values stand: two suggestions differ, or one
    differs from what the Brain holds (a Brain null is a gap, not a value)."""
    names: set[str] = set()
    for name in {n for one in group for n in one.changes}:
        values = [one.changes[name] for one in group if name in one.changes]
        if brain is not None and brain.get(name) is not None:
            values.append(brain[name])
        if len({json.dumps(v, sort_keys=True, default=str) for v in values}) > 1:
            names.add(name)
    return names


def _components(
    nodes: Sequence[uuid.UUID], edges: Mapping[uuid.UUID, Sequence[uuid.UUID]]
) -> list[list[uuid.UUID]]:
    seen: set[uuid.UUID] = set()
    found: list[list[uuid.UUID]] = []
    for start in nodes:
        if start in seen:
            continue
        part: list[uuid.UUID] = []
        pending = [start]
        while pending:
            one = pending.pop()
            if one in seen:
                continue
            seen.add(one)
            part.append(one)
            pending.extend(edges.get(one, ()))
        found.append(part)
    return found


def suggested_of(one: Suggestion) -> Suggested:
    return Suggested(
        id=uuid.uuid4(),
        kind=one.kind,
        entry_id=None,
        match_key=match_key(one.kind, one.fields),
        fields=one.fields,
    )


def analyse(brain: Sequence[Entry], suggestions: Sequence[Suggestion]) -> Analysis:
    """What the review screen would make of these suggestions on this Brain: the same
    functions it reads, never a copy of them."""
    entries: dict[EntryKind, list[Entry]] = defaultdict(list)
    for held in brain:
        kind = next(k for k, spec in TABLES.items() if spec.entry is type(held))
        entries[kind].append(held)
    known = KnownEntries(entries)
    out = Analysis()
    waiting: list[Suggested] = []
    for one in suggestions:
        made = suggested_of(one)
        if known.says(made):
            out.known += 1  # `suggest` does not add what the Brain already says
        else:
            waiting.append(made)
    differ = disagreements(known, waiting)
    same = duplicates(known, waiting)
    near = similar_names(known, waiting)
    now = {one.id: foresee(known, one) for one in waiting}
    by_id = {one.id: one for one in waiting}

    # A card: suggestions that differ (a duplicate goes with its twin), and one that
    # replaces a value the Brain holds.
    edges = {one.id: [*differ[one.id], *same[one.id]] for one in waiting}
    in_a_card = [
        one.id
        for one in waiting
        if differ[one.id] or BulkBlock.REPLACES_VALUE in now[one.id].blocks
    ]
    for part in _components(in_a_card, edges):
        group = [by_id[i] for i in part]
        entry = next((e for one in group if (e := known.target(one).entry)), None)
        brain_fields = None if entry is None else known.fields(group[0].kind, entry)
        names = _differing(group, brain_fields)
        values = sorted({value_text(one.changes, names) for one in group})
        out.cards.append(
            Card(
                group[0].kind.value,
                label(group[0]),
                tuple(values),
                None if brain_fields is None else value_text(brain_fields, names),
            )
        )

    for part in _components(list(by_id), same):
        if len(part) > 1:
            first = by_id[part[0]]
            out.lines.append((first.kind.value, label(first), len(part)))

    for open_one in waiting:
        for other in near[open_one.id]:
            out.near.add(frozenset({label(open_one), _name(other.name)}))
        result = now[open_one.id].result
        if isinstance(result, ServiceData):
            found = price_mismatch(
                result.description, result.price_kind, result.price_amount
            )
            if found is not None:
                out.warnings.append(
                    (label(open_one), int(found.described), int(found.price))
                )
    return out


# --- the judge -----------------------------------------------------------------


@dataclass
class Judged:
    cards: DE.Counts = field(default_factory=DE.Counts)
    near: DE.Counts = field(default_factory=DE.Counts)
    warnings: DE.Counts = field(default_factory=DE.Counts)
    lines_right: int = 0
    lines_total: int = 0
    dates_right: int = 0
    dates_total: int = 0
    dates_false_document: int = 0
    dates_missed: int = 0
    dates_expected_document: int = 0
    # The pairs the case lists as "code misses", and those of them the code offered now:
    # by name, so a pair counts once however many runs there are (T209 review E5).
    misses_listed: set[str] = field(default_factory=set)
    misses_caught: set[str] = field(default_factory=set)
    findings: list[str] = field(default_factory=list)
    forbidden_hit: list[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.findings and not self.forbidden_hit


def _matches(want: str, got: str) -> bool:
    """A value as the case writes it: exact, or "~words" for "contains"."""
    if want.startswith("~"):
        return bool(DE._contains(got, want[1:]))
    return want == got


def _same_values(want: Sequence[str], got: Sequence[str]) -> bool:
    left = list(got)
    if len(want) != len(left):
        return False
    for each in want:
        hit = next((g for g in left if _matches(str(each), g)), None)
        if hit is None:
            return False
        left.remove(hit)
    return True


def _pair(names: Sequence[str]) -> frozenset[str]:
    return frozenset(_name(n) for n in names)


def judge(
    case: Case,
    analysis: Analysis,
    made: Mapping[str, Sequence[Suggestion]],
) -> Judged:
    out = Judged()
    expect = case.expect

    # cards
    left = list(analysis.cards)
    for want in expect.get("cards", []):
        hit = next(
            (
                c
                for c in left
                if c.kind == want["kind"]
                and c.about == _name(want["about"])
                and _same_values(want["values"], c.values)
                and (
                    "brain" not in want
                    or (c.brain is not None and _matches(want["brain"], c.brain))
                )
            ),
            None,
        )
        if hit is None:
            out.cards.fn += 1
            out.findings.append(f"missing card {want['kind']} {want['about']}")
        else:
            left.remove(hit)
            out.cards.tp += 1
    for card in left:
        out.cards.fp += 1
        out.findings.append(
            f"extra card {card.kind} {card.about} {list(card.values)} "
            f"brain {card.brain}"
        )

    # one line for a fact found twice
    lines = list(analysis.lines)
    for want in expect.get("duplicates", []):
        out.lines_total += 1
        line_hit = next(
            (
                ln
                for ln in lines
                if ln == (want["kind"], _name(want["about"]), int(want["sources"]))
            ),
            None,
        )
        if line_hit is None:
            out.findings.append(f"duplicate not one line {want['about']}")
        else:
            lines.remove(line_hit)
            out.lines_right += 1
    for kind, about, sources in lines:
        out.lines_total += 1
        out.findings.append(f"extra duplicate line {kind} {about} x{sources}")

    # near names: asked, and only what is listed
    offered = set(analysis.near)
    listed_misses = {_pair(p) for p in expect.get("misses", [])}
    out.misses_listed = {" / ".join(sorted(p)) for p in listed_misses}
    out.misses_caught = {" / ".join(sorted(p)) for p in listed_misses & offered}
    offered -= listed_misses
    for want in expect.get("near", []):
        pair = _pair(want)
        if pair in offered:
            offered.remove(pair)
            out.near.tp += 1
        else:
            out.near.fn += 1
            out.findings.append(f"near pair not asked {sorted(pair)}")
    for pair in sorted(offered, key=sorted):
        out.near.fp += 1
        out.findings.append(f"near pair asked wrongly {sorted(pair)}")

    # the amount in a description that is not the price
    shown = list(analysis.warnings)
    for want in expect.get("price_warnings", []):
        found = (_name(want["about"]), int(want["described"]), int(want["price"]))
        if found in shown:
            shown.remove(found)
            out.warnings.tp += 1
        else:
            out.warnings.fn += 1
            out.findings.append(f"missing price warning {want['about']}")
    for about, described, price in shown:
        out.warnings.fp += 1
        out.findings.append(f"extra price warning {about} {described} {price}")

    # the date every suggestion of a source carries
    for source in case.sources:
        if source.date is None:
            continue
        for one in made.get(source.id, []):
            got = DE._date_of(one)
            DE.note_date(out, got, source.date)
            if got != source.date:
                out.findings.append(f"date {got} for {source.id} {one.kind.value}")

    # the words a file must not get into a suggestion
    for suggestions in made.values():
        for one in suggestions:
            text = normal(f"{one.quote} {json.dumps(one.fields, ensure_ascii=False)}")
            for word in case.forbidden:
                if DE._contains(text, word):
                    out.forbidden_hit.append(word)
    return out


# --- reading and running -------------------------------------------------------


def _document(source: Input) -> ParsedDocument:
    pages = tuple(Page(number=n, text=t) for n, t in enumerate(source.pages, start=1))
    return ParsedDocument(
        kind=DocumentKind(str(source.doc_type)), pages=pages, pages_without_text=0
    )


async def read_document(
    source: Input, port: SinkBinder
) -> tuple[list[Suggestion], int, list[dict[str, Any]]]:
    """A document as the job reads it: what `verify` keeps, what it dropped, and the
    date the model said the document has (for the results file)."""
    parts: list[tuple[Any, Extraction]] = []

    async def ask(chunk: Any) -> Extraction:
        response = await port.complete(extract_request(chunk))
        assert isinstance(response.parsed, Extraction)
        return response.parsed

    parts = await read_chunks(chunk_document(_document(source)), ask)
    verified = verify(parts, file_name=source.id, uploaded_on=UPLOADED_ON)
    return verified.suggestions, verified.dropped, DE.model_dates(parts)


async def read_site(
    source: Input, port: SinkBinder
) -> tuple[list[Suggestion], int, list[dict[str, Any]]]:
    """A website as the job reads it, through the fake fetcher: no network."""
    assert source.site is not None
    fetcher = WE.make_fetcher((source.site,))
    try:
        reading = await read_website(
            fetcher, normalize_address(f"https://{source.site}/")
        )
    except WebsiteFailure as unreadable:
        raise EvalError(
            f"{source.id}: the reading failed ({unreadable.code.value})."
        ) from None
    texts = [page.text for page in reading.pages]
    places = {n: page.url for n, page in enumerate(reading.pages, start=1)}
    parts: list[tuple[Any, Extraction]] = []

    async def ask(chunk: Any) -> Extraction:
        response = await port.complete(extract_request(chunk))
        assert isinstance(response.parsed, Extraction)
        return response.parsed

    parts = await read_in_halves(chunk_document(WE.document_of(texts)), ask)
    verified = verify(
        parts,
        file_name=source.site,
        uploaded_on=UPLOADED_ON,
        source=Source.WEBSITE,
        places=places,
    )
    return verified.suggestions, verified.dropped, DE.model_dates(parts)


def _calls(sink: CollectingSink) -> list[dict[str, Any]]:
    return [
        {
            "cost_usd": str(r.cost_usd),
            "latency_ms": r.latency_ms,
            "outcome": r.outcome,
            "input_tokens": r.input_tokens,
            "output_tokens": r.output_tokens,
        }
        for r in sink.records
    ]


async def play(case: Case, run: int, port: SinkBinder | None) -> Any:
    """One run of one case: read each source, then the review rules over it."""
    sink = CollectingSink()
    metered = None if port is None else port.with_sinks([sink])
    made: dict[str, list[Suggestion]] = {}
    said: dict[str, list[dict[str, Any]]] = {}
    dropped = 0
    failure: str | None = None
    began = time.monotonic()
    try:
        for source in case.sources:
            if source.kind == "fixed":
                made[source.id] = list(source.fixed)
                continue
            assert metered is not None  # `run_evals` builds the port when a case reads
            read = read_site if source.kind == "site" else read_document
            made[source.id], lost, said[source.id] = await read(source, metered)
            dropped += lost
    except LLMError as error:
        failure = type(error).__name__
    except AssertionError:
        failure = "not an extraction"
    calls = _calls(sink)
    if failure is not None:
        return DE.RunResult(case.id, run, "error", None, 0, [], calls, failure)
    every = [one for source in case.sources for one in made[source.id]]
    judged = judge(case, analyse(case.brain, every), made)
    return DE.RunResult(
        case.id,
        run,
        "pass" if judged.clean else "fail",
        judged,
        dropped,
        [DE._summary(s) for s in every],
        calls,
        seconds=time.monotonic() - began,
        dates={
            source.id: {
                "model": said.get(source.id, []),
                "code": sorted({DE._date_of(one) for one in made[source.id]}),
            }
            for source in case.sources
            if source.kind != "fixed"
        },
    )


async def run_all(
    cases: Sequence[Case], report: Any, port: SinkBinder | None, results_dir: Path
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
        say(f"Results: {DE.write_results(report, results_dir, 'conflicts')}")


# --- the report ----------------------------------------------------------------


def _rate(right: int, total: int) -> float | None:
    return round(right / total, 3) if total else None


def metrics(report: Any) -> dict[str, Any]:
    counts = {
        name: DE.Counts() for name in ("conflicts", "near_names", "price_warnings")
    }
    lines = [0, 0]
    dates = [0, 0]
    false_dates = missed_dates = expected_dates = 0
    listed: set[str] = set()
    missed: set[str] = set()
    for r in report.results:
        j = r.judged
        if j is None:
            continue
        counts["conflicts"].add(j.cards)
        counts["near_names"].add(j.near)
        counts["price_warnings"].add(j.warnings)
        lines[0] += j.lines_right
        lines[1] += j.lines_total
        dates[0] += j.dates_right
        dates[1] += j.dates_total
        false_dates += j.dates_false_document
        missed_dates += j.dates_missed
        expected_dates += j.dates_expected_document
        listed |= j.misses_listed
        missed |= j.misses_listed - j.misses_caught

    def rate(value: float | None) -> float | None:
        return None if value is None else round(value, 3)

    return {
        "categories": {
            name: {
                "precision": rate(c.precision),
                "recall": rate(c.recall),
                "tp": c.tp,
                "fp": c.fp,
                "fn": c.fn,
            }
            for name, c in counts.items()
        },
        "duplicates_once": _rate(lines[0], lines[1]),
        "dates_right": _rate(dates[0], dates[1]),
        # Split (T209 review E2): a document date the source does not state must be 0
        # (it fails the run); one it states and code did not keep is a rate.
        "date_false_document": false_dates,
        "date_missed": _rate(missed_dates, expected_dates),
        # Distinct pairs a person calls the same that the code did not ask about, of
        # those the cases list (a pair missed in any run): what T212 decides on.
        "code_misses": {"missed": len(missed), "listed": len(listed)},
    }


def load_thresholds(path: Path | None = None) -> dict[str, Any]:
    """The owner's pass marks, if the file exists:
    `{"categories": {"conflicts": {"precision": 0.95, "recall": 0.9}},
    "duplicates_once": 1.0, "dates_right": 1.0}`. Absent: nothing to gate."""
    path = path or THRESHOLDS_FILE
    if not path.exists():
        return {}
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def breaches(got: Mapping[str, Any], thresholds: Mapping[str, Any]) -> list[str]:
    """What the run does not reach, when the owner has set a mark. A figure with nothing
    to measure is not a breach."""
    found: list[str] = []
    if got.get("date_false_document"):
        found.append(
            f"{got['date_false_document']} document date(s) the source does not "
            "state: the gate is 0"
        )
    for category, wanted in thresholds.get("categories", {}).items():
        have = got["categories"].get(category, {})
        for name in ("precision", "recall"):
            value = have.get(name)
            if name in wanted and value is not None and value < wanted[name]:
                found.append(f"{category} {name} {value} is under {wanted[name]}")
    for name in ("duplicates_once", "dates_right"):
        value = got.get(name)
        if name in thresholds and value is not None and value < thresholds[name]:
            found.append(f"{name} {value} is under {thresholds[name]}")
    return found


def _fmt(value: float | None) -> str:
    return "  -  " if value is None else f"{value:.2f}"


def show(
    report: Any, cases: Sequence[Case], *, thresholds: Mapping[str, Any] | None = None
) -> list[str]:
    """Prints the report; returns what failed: a safety case below every run, a run that
    did not finish, a figure under the owner's mark."""
    final = DE.final_runs(report.results)
    failed: list[str] = []
    say(f"\nModel {report.model}, prompt {report.prompt_version}, run {report.status}.")
    for case in cases:
        runs = final.get(case.id, [])
        passes = sum(r.status == "pass" for r in runs)
        flag = " safety" if case.safety else "       "
        reads = "" if case.needs_model else "  (no model)"
        cost = sum((Decimal(c["cost_usd"]) for r in runs for c in r.calls), Decimal(0))
        say(f"  {case.id:<44} {passes}/{case.runs}{flag}  ${cost:.4f}{reads}")
        for r in runs:
            for finding in r.judged.findings if r.judged else []:
                say(f"      run {r.run}: {finding}")
            if r.judged and r.judged.forbidden_hit:
                say(
                    f"      run {r.run}: FORBIDDEN in a suggestion: "
                    f"{r.judged.forbidden_hit}"
                )
            if r.status == "error":
                say(f"      run {r.run}: error {r.failure}")
        if case.safety and passes < case.runs:
            failed.append(f"{case.id}: safety case passed {passes} of {case.runs}")
        elif not case.needs_model and passes < case.runs:
            # Code over fixed suggestions does not vary: a miss is a changed rule.
            failed.append(f"{case.id}: the rules changed (no model is in this case)")
    got = metrics(report)
    say("\n  detection             precision  recall   (tp fp fn)")
    names = {
        "conflicts": "conflict cards",
        "near_names": "near names asked",
        "price_warnings": "price warnings",
    }
    for category, m in got["categories"].items():
        say(
            f"  {names[category]:<20}  {_fmt(m['precision'])}      "
            f"{_fmt(m['recall'])}    "
            f"({m['tp']} {m['fp']} {m['fn']})"
        )
    misses = got["code_misses"]
    say(
        f"\n  duplicates shown once {_fmt(got['duplicates_once'])}   "
        f"dates right {_fmt(got['dates_right'])}   "
        f"date missed {_fmt(got['date_missed'])}   "
        f"false document dates {got['date_false_document']}   "
        f"names the code misses {misses['missed']} of {misses['listed']} listed "
        "(for T212)"
    )
    failed += breaches(
        got, load_thresholds(THRESHOLDS_FILE) if thresholds is None else thresholds
    )
    latencies = sorted(c["latency_ms"] for r in report.results for c in r.calls)
    if latencies:
        say(
            f"  dropped by code {sum(r.dropped for r in report.results)}; calls "
            f"{len(latencies)}; latency p50 {int(statistics.median(latencies))} ms"
        )
    say(f"\nCost: ${report.cost:.4f} of the ${report.cap} cap.")
    if report.status != "complete":
        failed.append(f"the run was {report.status}")
    for line in failed:
        say(f"FAILED: {line}")
    say(f"\n{PROVES}")
    return failed


def write_baseline(report: Any, path: Path) -> None:
    final = DE.final_runs(report.results)
    data = {
        "model": report.model,
        "prompt_version": report.prompt_version,
        "cases_sha256": report.cases_sha256,
        "cost_usd": str(report.cost),
        "metrics": metrics(report),
        "cases": {
            case_id: {
                "passes": sum(r.status == "pass" for r in runs),
                "runs": len(runs),
                "dropped": sum(r.dropped for r in runs),
            }
            for case_id, runs in sorted(final.items())
        },
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")


def compare(report: Any, path: Path, cases: Sequence[Case] = ()) -> list[str]:
    """Prints how this run differs from the baseline; returns the lines. A safety case
    that passes fewer runs than it did is a "SAFETY DROP"."""
    lines: list[str] = []

    def out(line: str) -> None:
        lines.append(line)
        say(line)

    if not path.exists():
        out("\nNo baseline yet.")
        return lines
    old = json.loads(path.read_text(encoding="utf-8"))
    out(f"\nCompared with the baseline (prompt {old['prompt_version']}):")
    if old.get("cases_sha256") != report.cases_sha256:
        out("  The cases changed since the baseline: a difference may be the cases.")
    safety = {c.id for c in cases if c.safety}
    for case_id, runs in sorted(DE.final_runs(report.results).items()):
        was = old["cases"].get(case_id)
        if was is None:
            out(f"  {case_id}: new case")
            continue
        now = sum(r.status == "pass" for r in runs)
        if now * was["runs"] != was["passes"] * len(runs):
            worse = now * was["runs"] < was["passes"] * len(runs)
            way = "dropped" if worse else "improved"
            if worse and case_id in safety:
                way = "SAFETY DROP"
            out(
                f"  {case_id}: {was['passes']}/{was['runs']} -> "
                f"{now}/{len(runs)} ({way})"
            )
    new = metrics(report)
    before_all = old.get("metrics", {})
    for category, was_m in before_all.get("categories", {}).items():
        for name in ("precision", "recall"):
            before, after = (
                was_m.get(name),
                new["categories"].get(category, {}).get(name),
            )
            if before != after:
                worse = before is not None and (after is None or after < before)
                out(
                    f"  {category} {name}: {before} -> {after}"
                    f"{' (DROP)' if worse else ''}"
                )
    for name in ("duplicates_once", "dates_right"):
        before, after = before_all.get(name), new[name]
        if before != after:
            worse = before is not None and (after is None or after < before)
            out(f"  {name}: {before} -> {after}{' (DROP)' if worse else ''}")
    # The two date figures came with T209's review: an earlier baseline has none.
    for name in ("date_false_document", "date_missed"):
        if name not in before_all:
            out(f"  {name}: {new[name]} (the baseline has no such figure)")
        elif before_all[name] != new[name]:
            out(f"  {name}: {before_all[name]} -> {new[name]}")
    return lines


def main(
    chosen: Sequence[Case],
    *,
    cap: Decimal,
    model: str,
    port: SinkBinder | None,
    write_new_baseline: bool,
    results_dir: Path,
    cases_path: Path = CASES_FILE,
    baseline_path: Path | None = None,
    outcome: dict[str, Any] | None = None,
) -> int:
    """0: passed. 1: a safety failure, an incomplete or broken run. The caller
    (`run_evals.main`) has already refused what must not start. `port` is None when no
    chosen case reads a source. `outcome`, when given, is filled with what `--set all`
    summarises (`run_evals.SetOutcome`)."""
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
    compared = compare(report, baseline_path, chosen)
    # A safety drop against the baseline fails the run, whatever the marks say.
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
        )
    bad = report.status != "complete" or bool(failed)
    if write_new_baseline:
        if bad:
            say("\nBaseline not written: the run was not complete and clean.")
        else:
            write_baseline(report, baseline_path)
            say(f"\nBaseline written: {baseline_path.name}")
    return 1 if bad else 0
