"""`make eval EVAL_ARGS="--set conversation"` with a scripted model (T229 step 2): the
scenarios are played through `onboarding.interview.run_turn`, unchanged, on a new salon
of a throwaway account; the checks read the rows and the requests the model got; the
flags that must not start a run are refused before anything is sent; a turn the spend
cap ended is left out of every number; a provider failure is retried once. Nothing here
reaches Claude (`test_evals.no_real_call`)."""

import importlib
import json
import re
from collections.abc import Callable, Iterator, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.modules.identity.service import UserContext
from aibos_api.modules.llm import (
    Budget,
    LLMRequest,
    LLMResponse,
    ProviderOverloaded,
    ScriptedLLM,
    SpendLimitReached,
    TextCallback,
    scripted_reply,
)
from aibos_api.modules.llm import budget as budget_module
from aibos_api.modules.llm.fake import ScriptItem
from aibos_api.modules.onboarding.prompts import ASK_PURPOSE, EXTRACT_PURPOSE

from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.integration.test_evals import (
    ENV,
    RE,
    conversation_evals,
    no_real_call,
)
from tests.integration.test_interview_evals import fact, interview_tables_or_skip
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["no_real_call", "throwaway"]

yaml: Any = importlib.import_module("yaml")
CE: Any = conversation_evals
HAIKU, SONNET, OPUS = "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"
FRIDAY = "friday-hours-deferred"
EMAIL = "declined-email-not-asked-again"


# --- a scripted model that answers what it is asked -----------------------------------


class Responder:
    """A port that answers each request by what it holds, over a `ScriptedLLM` (so the
    real runner, budget and call records are in the way): the extraction by the owner's
    message, the question by its candidates. `respond` may be replaced per test."""

    def __init__(
        self,
        base: ScriptedLLM,
        facts: dict[str, list[dict[str, Any]]],
        *,
        avoid: frozenset[str] = frozenset(),
        broken: Callable[[LLMRequest, int], ScriptItem | None] | None = None,
        inner: Any = None,
    ) -> None:
        self.base, self.facts, self.avoid, self.broken = base, facts, avoid, broken
        self.inner = base if inner is None else inner
        self.capabilities = base.capabilities
        self.calls = 0

    def _reply(self, request: LLMRequest) -> ScriptItem:
        if request.purpose == CE.JUDGE_PURPOSE:
            if self.broken is not None and (item := self.broken(request, self.calls)):
                return item
            # the rubric judge: the bad reference gets 1s, every other transcript 4/5
            bad = "על מה בדקת?" in CE.user_text_of(request)
            verdict = CE.Verdict(
                naturalness_reason="x",
                naturalness=1 if bad else 4,
                follow_up_reason="y",
                follow_up_relevance=1 if bad else 5,
            )
            return scripted_reply(verdict.model_dump_json())
        self.calls += 1
        if self.broken is not None and (item := self.broken(request, self.calls)):
            return item
        body = CE.user_text_of(request)
        if request.purpose == EXTRACT_PURPOSE:
            said = re.search(
                r"<owner_message>\n(.*?)\n</owner_message>", body, re.DOTALL
            )
            facts = self.facts.get(said.group(1) if said else "", [])
            return scripted_reply(
                json.dumps({"facts": facts, "nones": [], "dates": [], "extras": []})
            )
        assert request.purpose == ASK_PURPOSE
        candidates = [
            c
            for c in re.findall(r"(?m)^- ([a-z_]+\.[a-z_]+):", body)
            if c not in self.avoid
        ]
        asked = {"asks": candidates[0], "text": "ומה עוד אפשר לשמוע?", "panel": None}
        return scripted_reply(json.dumps(asked, ensure_ascii=False))

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.base.add(self._reply(request))
        return await self.inner.complete(request)

    async def stream(self, request: LLMRequest, on_text: TextCallback) -> LLMResponse:
        self.base.add(self._reply(request))
        return await self.inner.stream(request, on_text)

    def with_sinks(self, sinks: Sequence[Any]) -> "Responder":
        return Responder(
            self.base,
            self.facts,
            avoid=self.avoid,
            broken=self.broken,
            inner=self.inner.with_sinks(sinks),
        )


WEEK = "ראשון עד חמישי אנחנו פתוחים 9 עד 19"
FACTS: dict[str, list[dict[str, Any]]] = {
    WEEK: [
        fact("hours", WEEK, weekday=d, opens_at="09:00", closes_at="19:00")
        for d in ("sunday", "monday", "tuesday", "wednesday", "thursday")
    ],
    "בשבת סגור": [fact("hours", "בשבת סגור", weekday="saturday", is_closed="true")],
    "חזרתי לעניין של שישי: אנחנו פותחים 9 עד 14": [
        fact(
            "hours",
            "אנחנו פותחים 9 עד 14",
            weekday="friday",
            opens_at="09:00",
            closes_at="14:00",
        )
    ],
    "אני מרים, הסלון שלי בנהריה": [fact("location", "הסלון שלי בנהריה", city="נהריה")],
    "הטלפון בסלון 04-9550123": [
        fact("location", "הטלפון בסלון 04-9550123", phone="04-9550123")
    ],
}
PROBES = [
    {  # fails, and the text it needs is in no request: `architecture:input_absent`
        "id": "probe-text-absent",
        "dimension": "memory",
        "kind": "stored",
        "at": 5,
        "owner": [["hours", "sunday", {"opens_at": "07:00"}]],
        "needs": [{"text": "טקסט שאף בקשה לא מכילה"}],
    },
    {  # fails, and friday is among the candidates the model got at turn 2
        "id": "probe-candidate-present",
        "dimension": "follow_up",
        "kind": "asked_one_of",
        "at": 2,
        "ids": ["hours.saturday"],
        "needs": [{"candidate": "hours.friday", "turn": 2}],
    },
]


def two_scenarios(tmp_path: Path) -> Path:
    raw = yaml.safe_load(CE.CASES_FILE.read_text(encoding="utf-8"))
    chosen = [s for s in raw if s["id"] in (FRIDAY, EMAIL)]
    next(s for s in chosen if s["id"] == FRIDAY)["checks"].extend(PROBES)
    path = tmp_path / "two.yaml"
    path.write_text(yaml.safe_dump(chosen, allow_unicode=True), encoding="utf-8")
    return path


class Run:
    """What one `RE.main` call left."""

    def __init__(self, tmp_path: Path) -> None:
        self.dir = tmp_path
        self.made: list[ScriptedLLM] = []
        self.ports: list[Responder] = []
        self.prices: list[set[str]] = []
        self.models: list[str] = []
        self.code = -1

    @property
    def results(self) -> list[Path]:
        return sorted((self.dir / "out").glob("conversation-*.json"))

    @property
    def baseline(self) -> Path:
        return self.dir / "baseline.json"

    @property
    def export(self) -> Path:
        return self.dir / "export"


def play(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    *,
    env: dict[str, str] | None = None,
    facts: dict[str, list[dict[str, Any]]] | None = None,
    avoid: frozenset[str] = frozenset({"location.email"}),
    broken: Callable[[LLMRequest, int], ScriptItem | None] | None = None,
    cases: Path | None = None,
) -> Run:
    monkeypatch.setattr(CE, "MIN_SCENARIOS_PER_DIMENSION", 0)
    ran = Run(tmp_path)

    def make_port(budget: Budget, model: str) -> Responder:
        ran.prices.append(set(budget_module.PRICES))
        ran.models.append(model)
        base = ScriptedLLM([], budget=budget, default_model=model)
        port = Responder(base, FACTS if facts is None else facts, avoid=avoid)
        port.broken = broken
        ran.made.append(base)
        ran.ports.append(port)
        return port

    ran.code = RE.main(
        ["--set", "conversation", *argv],
        env=ENV if env is None else env,
        make_port=make_port,
        results_dir=tmp_path / "out",
        cases_path=cases or two_scenarios(tmp_path),
        baseline_path=tmp_path / "baseline.json",
        export_dir=tmp_path / "export",
    )
    return ran


# --- the refusals of criterion 3: before any call, exit 2, nothing sent ---------------


@pytest.mark.parametrize(
    ("env", "argv", "words"),
    [
        ({}, [], "EVAL_BUDGET_USD"),
        ({**ENV, "EVAL_BUDGET_USD": "1.01"}, [], "1.00"),
        ({**ENV, "EVAL_MODEL": SONNET}, [], HAIKU),
        (ENV, ["--model", SONNET], "--owner-approved-run"),
        (ENV, ["--model", OPUS], "--owner-approved-run"),
        (ENV, ["--owner-approved-run"], "--model"),
        (ENV, ["--owner-approved-run", "--model", HAIKU], "--model"),
        (
            ENV,
            ["--model", SONNET, "--owner-approved-run", "--write-baseline"],
            "--model",
        ),
        (ENV, ["--model", "claude-fable-5-2", "--owner-approved-run"], "not allowed"),
        (ENV, ["--model", "claude-nothing-1", "--owner-approved-run"], "not allowed"),
        (ENV, ["--write-baseline", "--case", FRIDAY], "--write-baseline"),
        (ENV, ["--write-baseline", "--runs", "1"], "--write-baseline"),
        (ENV, ["--case", "no-such-scenario"], "--case"),
        (ENV, ["--runs", "7"], "--runs"),
    ],
)
def test_a_run_that_must_not_start_is_refused_before_anything_is_sent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    env: dict[str, str],
    argv: list[str],
    words: str,
) -> None:
    ran = play(tmp_path, monkeypatch, argv, env=env)
    out = capsys.readouterr().out
    assert ran.code == 2, out
    assert "Stopped before any call" in out and words in out
    assert ran.made == [] and ran.results == [] and not ran.baseline.exists()


@pytest.mark.parametrize(
    "set_args",
    [
        ["--set", "interview"],
        ["--set", "documents"],
        ["--set", "websites"],
        ["--set", "conflicts"],
        ["--set", "preferences"],
        ["--set", "booking"],
        ["--set", "whatsapp"],
        [],  # the receptionist, the default set
        ["--set", "all"],
    ],
)
def test_the_model_flags_are_refused_on_every_other_set_and_on_all(
    capsys: pytest.CaptureFixture[str], set_args: list[str]
) -> None:
    code = RE.main(
        [*set_args, "--model", SONNET, "--owner-approved-run"], env=ENV
    )  # the real port would be built (the autouse fixture raises): it is not
    out = capsys.readouterr().out
    assert code == 2 and "--model works only with --set conversation" in out


def test_a_larger_model_is_refused_when_the_port_is_the_real_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert RE.main(["--set", "conversation", "--model", SONNET], env=ENV) == 2
    assert "--owner-approved-run" in capsys.readouterr().out


def test_without_the_stack_tables_the_run_stops_before_any_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(RE.interview_evals, "NEEDED_TABLES", ("no_such_table_t229",))
    ran = play(tmp_path, monkeypatch, [])
    assert ran.code == 1 and ran.ports[0].calls == 0
    assert "Stopped before any call" in capsys.readouterr().out


# --- --estimate and --compare: no call, no key, no budget, no stack -------------------


def test_the_estimate_needs_nothing_and_says_when_there_is_no_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = RE.main(
        ["--set", "conversation", "--estimate"],
        env={},
        baseline_path=tmp_path / "nothing.json",
    )
    out = capsys.readouterr().out
    assert code == 2 and "no baseline yet" in out


def test_the_estimate_prices_the_baselines_tokens(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tokens = {
        sid: {
            "interview_extract": {
                "calls": 5,
                "input": 900,
                "cache_write": 0,
                "cache_read": 5000,
                "output": 400,
            },
            "interview_ask": {
                "calls": 5,
                "input": 700,
                "cache_write": 0,
                "cache_read": 3000,
                "output": 200,
            },
        }
        for sid in CE.SUBSETS[CE.DEFAULT_SUBSET]
    }
    baseline = tmp_path / "b.json"
    baseline.write_text(
        json.dumps(
            {"model": HAIKU, "prompt_version": "p", "runs": 3, "tokens": tokens}
        ),
        encoding="utf-8",
    )
    code = RE.main(
        ["--set", "conversation", "--estimate", "--model", SONNET, "--runs", "2"],
        env={},
        baseline_path=baseline,
    )
    out = capsys.readouterr().out
    assert code == 0 and SONNET in out and OPUS not in out
    assert "6 scenarios" in out and "--owner-approved-run" in out
    # Sonnet, 1 run of the 6: (900*2 + 5000*0.1 + 3*400*10) + (700*2 + 3000*0.1 +
    # 3*200*10) = 14300 + 7700 = 22000 per scenario per million
    assert f"model ${Decimal(6 * 22000) / 1_000_000:.4f}" in out


def test_compare_prints_the_labels_across_models(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def summary(model: str, passed: int) -> dict[str, Any]:
        return {
            "model": model,
            "cost_usd": "0.01",
            "metrics": {"context_retention": [passed, 3]},
            "scenarios": {
                "s": {
                    "runs": 3,
                    "clean_runs": passed,
                    "checks": {"c": {"dimension": "memory", "passed": passed, "of": 3}},
                }
            },
        }

    files = []
    for name, data in (("h", summary(HAIKU, 0)), ("s", summary(SONNET, 3))):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        files.append(str(path))
    code = RE.main(["--set", "conversation", "--compare", *files], env={})
    out = capsys.readouterr().out
    row = next(ln for ln in out.splitlines() if ln.startswith("  s/c "))
    assert code == 0 and row.endswith("model") and "Haiku 0/3  Sonnet 3/3" in row
    assert SONNET in out and "Not run: Opus" in out
    assert RE.main(["--set", "conversation", "--compare", "no-such.json"], env={}) == 2


# --- a run, on the stack --------------------------------------------------------------


def test_export_with_a_directory_writes_the_blind_transcripts_there_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    interview_tables_or_skip()
    elsewhere = tmp_path / "elsewhere"
    ran = play(tmp_path, monkeypatch, ["--runs", "1", "--export", str(elsewhere)])
    assert ran.code == 0, capsys.readouterr().out
    assert (elsewhere / "key.json").is_file()
    assert not ran.export.exists()  # the default directory was not used


def test_a_run_plays_the_scenarios_through_run_turn_and_counts_what_the_rows_hold(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    interview_tables_or_skip()
    ran = play(tmp_path, monkeypatch, ["--write-baseline", "--export"])
    out = capsys.readouterr().out
    assert ran.code == 0, out
    # the real runs: 2 scenarios x 3 runs, each a new salon
    assert "run complete" in out and "Baseline written" in out
    (results,) = ran.results
    data = json.loads(results.read_text(encoding="utf-8"))
    assert data["model"] == HAIKU and len(data["attempts"]) == 6
    base = json.loads(ran.baseline.read_text(encoding="utf-8"))
    assert base["runs"] == 3 and base["model"] == HAIKU
    assert base["prompt_version"] and len(base["cases_sha256"]) == 64
    checks = base["scenarios"][FRIDAY]["checks"]
    # the deferral: the model asked Friday again, and a rule of the prompt forbids it
    pushed = checks["friday-not-pushed"]
    assert (pushed["passed"], pushed["of"]) == (0, 3)
    assert pushed["labels"] == {"prompt:ASK rule 4": 3}
    # the probes: a need that is in no request, and one that is in the real request
    assert checks["probe-text-absent"]["labels"] == {"architecture:input_absent": 3}
    assert checks["probe-candidate-present"]["labels"] == {"undecided": 3}
    assert checks["friday-recorded-when-it-comes-back"]["passed"] == 3
    # the other scenario: not asked again, nothing unnecessary
    assert (
        base["scenarios"][EMAIL]["checks"]["email-not-asked-after-skip"]["passed"] == 3
    )
    assert base["scenarios"][EMAIL]["clean_runs"] == 3
    # tokens: mean per scenario and purpose, from the calls of the counted runs
    purposes = base["tokens"][FRIDAY]
    assert set(purposes) == {"interview_extract", "interview_ask"}
    assert purposes["interview_extract"]["calls"] > 0
    assert set(purposes["interview_ask"]) >= {
        "input",
        "cache_write",
        "cache_read",
        "output",
    }
    m = base["metrics"]
    assert m["unnecessary_question_rate"][1] > 0  # asks were counted
    # the scripted agent always says the same words: a reply repeats when it asks what
    # an earlier reply of its run asked (a different requirement is not a repeat)
    again = m["repeated_question_rate"]
    assert again[1] > 0 and 0 < again[0] < again[1]
    assert base["scenarios"][EMAIL]["repeated_replies"][1] > 0
    # it asks the first candidate every turn, so the owner who moves elsewhere is asked
    # the same thing again: counted as unanswered re-asks, with the worst streak
    reasks = base["scenarios"][FRIDAY]["unanswered_reasks"]
    assert reasks[1] > 0 and reasks[0] > 0 and m["unanswered_reask_rate"][0] > 0
    worst = base["scenarios"][FRIDAY]["worst_streak"]
    assert worst["asks"] >= 2 and worst["requirement"].startswith("hours.")
    assert base["scenarios"][EMAIL]["cooperative"] is True
    assert base["scenarios"][FRIDAY]["streaks"] and base["effort"]["effort"] == "medium"
    # the rubric judge ran, scripted: one call per counted run, on its own port
    assert m["naturalness_mean"] == 4 and m["follow_up_relevance"] == [6, 6]
    assert base["judge_calibrated"] is True and base["judge"]["failed"] == 0
    assert base["judge"]["tokens_per_call"]["calls"] == 12  # 6 runs + 2 x 3 readings
    assert base["judge"]["naturalness_distribution"] == {
        "1": 0,
        "2": 0,
        "3": 0,
        "4": 6,
        "5": 0,
    }
    assert ran.models == [HAIKU, HAIKU]
    judged = [r for r in ran.made[1].requests]
    assert len(judged) == 12 and {r.purpose for r in judged} == {CE.JUDGE_PURPOSE}
    assert all(r.model == HAIKU for r in judged)
    # nothing in the files holds what the model was given or the owner's words twice
    assert "<candidates>" not in ran.baseline.read_text(encoding="utf-8")
    # the report: every measure beside its target, the labels, cost per purpose
    for words in (
        "Per dimension",
        "context retention",
        "target >= 95%",
        "target <= 10%",
        "prompt:ASK rule 4",
        "architecture:input_absent",
        "interview_extract",
        "interview_ask",
        "judge calibration        ok (good 4/5, bad 1/1; median of 3 readings each)",
        "repeated question",
        "no target",
        "none of these checks in the scenarios played",
        "owner_question checks (reply_contains) only",
        "judge failed: 0",
        "conversation_judge",
        "naturalness (judge)",
        "judge proxy: share of transcripts scored 4 or more",
        "unanswered re-ask",
        "cooperative owner",
        "longest streak",
    ):
        assert words in out, words
    # the blind export: run 1 of each scenario, ids only
    key = json.loads((ran.export / "key.json").read_text(encoding="utf-8"))
    assert sorted(v["scenario"] for v in key.values()) == sorted([EMAIL, FRIDAY])
    for path in ran.export.rglob("*"):
        if path.is_file() and path.name != "key.json":
            text = path.read_text(encoding="utf-8")
            assert HAIKU not in text and FRIDAY not in text and EMAIL not in text
    one = next((ran.export / "transcripts").glob("*.md")).read_text(encoding="utf-8")
    assert "**סוכן ההקמה:**" in one and "ומה עוד אפשר לשמוע?" in one
    # what the screen shows under the question: the rows the turn recorded
    transcripts = "".join(
        p.read_text(encoding="utf-8") for p in (ran.export / "transcripts").glob("*.md")
    )
    assert "[נרשם במוח העסקי: " in transcripts
    # every model call went through the one port: extract + ask per turn
    asks = [r for r in ran.made[0].requests if r.purpose == ASK_PURPOSE]
    assert asks and all(r.model is None for r in ran.made[0].requests)


def test_a_complete_run_with_no_baseline_flag_writes_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    interview_tables_or_skip()
    ran = play(tmp_path, monkeypatch, ["--runs", "1", "--case", EMAIL])
    assert ran.code == 0 and not ran.baseline.exists()
    assert not ran.export.exists()  # `--export` was not given


# --- the spend cap and the provider ---------------------------------------------------


def over_the_cap(on: str, at: int) -> Callable[[LLMRequest, int], ScriptItem | None]:
    """The model's `at`-th call of that purpose is the one the cap refuses."""
    seen = {"n": 0}

    def broken(request: LLMRequest, _call: int) -> ScriptItem | None:
        if request.purpose != on:
            return None
        seen["n"] += 1
        return SpendLimitReached("cap") if seen["n"] == at else None

    return broken


@pytest.mark.parametrize("purpose", [EXTRACT_PURPOSE, ASK_PURPOSE])
def test_a_turn_the_spend_cap_ended_stops_the_run_and_counts_for_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    purpose: str,
) -> None:
    interview_tables_or_skip()
    ran = play(
        tmp_path,
        monkeypatch,
        ["--write-baseline"],
        broken=over_the_cap(purpose, 4),
    )
    out = capsys.readouterr().out
    assert ran.code == 1, out
    assert "stopped by the spend cap" in out and "run incomplete" in out
    assert "Baseline not written" in out and not ran.baseline.exists()
    data = json.loads(ran.results[0].read_text(encoding="utf-8"))
    stopped = [a for a in data["attempts"] if a["status"] == "stopped"]
    assert len(stopped) == 1 and stopped[0]["failure"] == "budget_exhausted"
    # nothing of it is in a rate or a label, and no scenario after it was played
    assert stopped[0]["checks"] == []
    assert data["scenarios"] == {} or all(
        s["runs"]
        == len([a for a in data["attempts"] if a["status"] in ("pass", "fail")])
        for s in data["scenarios"].values()
    )
    assert len(data["attempts"]) == 1
    assert data["dimensions"]["memory"] == [0, 0]
    assert "architecture" not in json.dumps(data["scenarios"])


def provider_down(times: int) -> Callable[[LLMRequest, int], ScriptItem | None]:
    left = {"n": times}

    def broken(request: LLMRequest, _call: int) -> ScriptItem | None:
        if request.purpose == EXTRACT_PURPOSE and left["n"] > 0:
            left["n"] -= 1
            return ProviderOverloaded("busy")
        return None

    return broken


def test_a_provider_failure_is_retried_once_on_a_new_salon(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    interview_tables_or_skip()
    ran = play(
        tmp_path,
        monkeypatch,
        ["--runs", "1", "--case", EMAIL],
        broken=provider_down(1),
    )
    out = capsys.readouterr().out
    assert ran.code == 0, out
    data = json.loads(ran.results[0].read_text(encoding="utf-8"))
    first, second = data["attempts"]
    assert (first["status"], first["failure"], first["retried"]) == (
        "provider_failure",
        "model_overloaded",
        False,
    )
    assert second["retried"] is True and second["status"] in ("pass", "fail")
    assert data["scenarios"][EMAIL]["runs"] == 1  # the retry replaced the first


def test_a_provider_failure_twice_leaves_the_run_incomplete(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    interview_tables_or_skip()
    ran = play(
        tmp_path,
        monkeypatch,
        ["--runs", "1", "--case", EMAIL],
        broken=provider_down(2),
    )
    out = capsys.readouterr().out
    assert ran.code == 1 and "run incomplete" in out
    data = json.loads(ran.results[0].read_text(encoding="utf-8"))
    assert [a["status"] for a in data["attempts"]][:2] == ["provider_failure", "error"]
    assert EMAIL not in data["scenarios"]  # an error is left out of every number


def test_an_errored_run_that_asked_for_a_baseline_writes_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A whole play (3 runs of every scenario, the only run a baseline may come from)
    in which one run fails at the provider twice: complete numbers for the rest, and
    still no baseline."""
    interview_tables_or_skip()
    ran = play(tmp_path, monkeypatch, ["--write-baseline"], broken=provider_down(2))
    out = capsys.readouterr().out
    assert ran.code == 1 and "run incomplete" in out
    assert "Baseline not written" in out and not ran.baseline.exists()
    data = json.loads(ran.results[0].read_text(encoding="utf-8"))
    assert "error" in {a["status"] for a in data["attempts"]}
    assert data["status"] == "incomplete"


def test_a_judge_the_spend_cap_stopped_leaves_the_run_incomplete_and_no_baseline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The cap ends a judge call (the 7th: the first transcript, after the 6 readings
    of the references): scores are missing, so the numbers are not a baseline."""
    interview_tables_or_skip()
    ran = play(
        tmp_path,
        monkeypatch,
        ["--write-baseline"],
        broken=over_the_cap(CE.JUDGE_PURPOSE, 7),
    )
    out = capsys.readouterr().out
    assert ran.code == 1, out
    assert "run incomplete" in out and "Baseline not written" in out
    assert not ran.baseline.exists()
    data = json.loads(ran.results[0].read_text(encoding="utf-8"))
    assert data["status"] == "incomplete" and data["judge"]["failed"] == 1
    (only,) = data["judge_scores"]  # it stopped at the first transcript, unscored
    assert only["naturalness"] is None


# --- a larger model: the prices for this run only, never a baseline -------------------


def test_a_larger_model_runs_inside_the_opt_in_and_never_writes_a_baseline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    interview_tables_or_skip()
    ran = play(
        tmp_path,
        monkeypatch,
        ["--model", SONNET, "--owner-approved-run", "--runs", "1", "--case", EMAIL]
        + ["--export"],
    )
    out = capsys.readouterr().out
    assert ran.code == 0, out
    # the port was built inside the opt-in, and the prices are gone after it
    assert ran.prices == [{HAIKU, SONNET, OPUS}] * 2  # the agent's port, the judge's
    assert set(budget_module.PRICES) == {HAIKU}
    assert ran.results[0].name.startswith(f"conversation-{SONNET}-")
    assert not ran.baseline.exists()
    data = json.loads(ran.results[0].read_text(encoding="utf-8"))
    assert data["model"] == SONNET and data["owner_approved_run"] is True
    key = json.loads((ran.export / "key.json").read_text(encoding="utf-8"))
    assert [v["model"] for v in key.values()] == [SONNET]
    # the model the port used for every call is the one named, not a request's own
    assert all(r.model is None for r in ran.made[0].requests)
    # the judge is built apart, on Haiku, on the same budget, whatever the agent is
    assert ran.models == [SONNET, HAIKU]
    assert ran.made[1].requests and all(
        r.model == HAIKU and r.purpose == CE.JUDGE_PURPOSE for r in ran.made[1].requests
    )
    assert ran.made[0].budget is ran.made[1].budget


# --- the rubric judge's hook, and one attempt on a throwaway database -----------------


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        "t229c_", MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


class FakeRubric:
    def __init__(self, calibrated: bool) -> None:
        self.calibrated, self.seen = calibrated, 0

    async def calibrate(self) -> bool:
        return self.calibrated

    async def score(self, dialogue: Sequence[tuple[str, str]]) -> Any:
        self.seen += 1
        assert dialogue and all(owner for owner, _ in dialogue)
        return CE.JudgeScore(naturalness=4, follow_up=5)


@pytest.mark.anyio
async def test_the_rubric_judges_scores_reach_the_numbers(
    throwaway: Target, auth_users: AuthUsers, tmp_path: Path
) -> None:
    scenario = next(s for s in CE.load_scenarios() if s.id == EMAIL)
    engine = create_engine(throwaway.settings)
    try:
        factory = create_session_factory(engine)
        report = CE.Report(model=HAIKU, cap=Decimal("0.5"), cases_sha256="", runs=1)
        rubric = FakeRubric(calibrated=False)
        base = ScriptedLLM([])
        port = Responder(base, FACTS, avoid=frozenset({"location.email"}))
        user = UserContext(user_id=auth_users[0].id)
        await CE.execute([scenario], report, factory, user, port, rubric)
    finally:
        await engine.dispose()
    assert report.status == "complete" and rubric.seen == 1
    data = CE.summary_of(report)
    assert data["metrics"]["naturalness_mean"] == 4
    assert data["metrics"]["follow_up_relevance"] == [1, 1]
    assert data["judge_calibrated"] is False
