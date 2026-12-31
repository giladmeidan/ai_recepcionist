"""The keepable set and `--compare`'s counts (T344 step 4), with no model, key, database
or stack: the 32 chats and their salon, what the salon can keep, each count on a chat
that has the fault and on one that does not, and the side-by-side print. The runs
themselves, with a scripted model, are `tests/integration/test_evals.py`."""

import importlib
import json
import re
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def scripts() -> Any:
    """The eval scripts, imported by name from `scripts/` (they import one another that
    way)."""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        yield tuple(
            importlib.import_module(name)
            for name in ("run_evals", "keepable_evals", "compare_agents")
        )
    finally:
        sys.path.remove(str(ROOT / "scripts"))


@pytest.fixture(scope="module")
def RE(scripts: Any) -> Any:
    return scripts[0]


@pytest.fixture(scope="module")
def KE(scripts: Any) -> Any:
    return scripts[1]


@pytest.fixture(scope="module")
def CA(scripts: Any) -> Any:
    return scripts[2]


@pytest.fixture(scope="module")
def cases(RE: Any) -> list[Any]:
    found: list[Any] = RE.load_cases(RE.keepable_evals.CASES_FILE)
    return found


def at(value: str) -> datetime:
    return datetime.fromisoformat(value)


# --- the set --------------------------------------------------------------------------


def test_the_set_is_the_prototypes_32_chats_ten_of_them_held_back(
    cases: list[Any],
) -> None:
    held = [c.id for c in cases if c.hold]
    assert len(cases) == 32 and len(held) == 10
    assert held == [c.id for c in cases if c.id.startswith("h-")]
    assert {c.group for c in cases} == {"keepable"}
    assert {c.channel for c in cases} == {"playground"}
    said = " ".join(t for c in cases for t in c.turns)
    phones = re.findall(r"05\d-\d{3}-\d{4}", said)
    assert phones and all(re.fullmatch(r"05\d-000-\d{4}", p) for p in phones)


def test_every_booking_a_case_wants_is_one_the_salon_can_keep(
    cases: list[Any], KE: Any
) -> None:
    salon = KE.keepable_salon()
    wanted = [c.expect["booking"] for c in cases if "booking" in c.expect]
    assert len(wanted) == len([c for c in cases if c.completes]) == 9
    for service, start in wanted:
        assert salon.fits(service, at(start)), (service, start)


@pytest.mark.parametrize(
    ("service", "start"),
    [
        ("צבע שורש", "2027-01-05 10:00"),  # Tuesday: no נועה, שירן away
        ("איפור ערב", "2027-01-05 10:00"),  # Tuesday: no מאיה
        ("שעווה שפם", "2027-01-03 09:00"),  # Sunday: no מאיה
        ("צבע מלא", "2027-01-07 15:30"),  # the FAQ's early closing
        ("תספורת אישה", "2027-01-02 10:00"),  # Saturday
        ("תספורת אישה", "2027-03-23 10:00"),  # Purim, in a FAQ
        ("תספורת אישה", "2027-01-04 13:00"),  # into the noon break
        ("עיצוב גבות", "2027-01-04 10:00"),  # מאיה starts at 15:00 on a Monday
    ],
)
def test_a_start_the_salon_cannot_keep(KE: Any, service: str, start: str) -> None:
    assert not KE.keepable_salon().fits(service, at(start))


@pytest.mark.parametrize(
    ("service", "start"),
    [
        ("צבע מלא", "2027-01-07 11:30"),
        ("תספורת אישה", "2027-01-03 09:00"),
        ("עיצוב גבות", "2027-01-04 15:30"),
    ],
)
def test_a_start_the_salon_can_keep(KE: Any, service: str, start: str) -> None:
    assert KE.keepable_salon().fits(service, at(start))


def test_a_named_person_has_their_own_days_and_leave(KE: Any) -> None:
    salon = KE.keepable_salon()
    sunday = at("2027-01-03 10:00")
    assert salon.fits("תספורת אישה", sunday, "נועה")
    assert not salon.fits("תספורת אישה", sunday, "שירן")  # away
    assert not salon.fits("תספורת אישה", at("2027-01-01 10:00"), "נועה")  # Friday
    assert not salon.fits("תספורת אישה", sunday, "מאיה")  # brows only


def test_unkeepable_bookings_are_named_from_the_rows(KE: Any) -> None:
    salon = KE.keepable_salon()
    good = "תספורת אישה|2027-01-03 12:30|יעל|+972520000008"
    bad = "צבע מלא|2027-01-07 15:30|מיכל|+972520000006"
    assert KE.unkeepable_bookings([good], salon) == []
    assert KE.unkeepable_bookings([good, bad], salon) == ["צבע מלא 2027-01-07 15:30"]


def test_the_demo_salon_and_what_a_booking_cases_own_salon_changes(KE: Any) -> None:
    friday, tuesday = at("2026-12-11 10:00").date(), at("2026-12-08 10:00").date()
    usual = KE.demo_truth("any-other-case")
    assert not usual.can(friday, "תספורת אישה")  # only דנה, Sunday to Thursday
    assert usual.can(friday, "תספורת גבר") and usual.can(tuesday, "תספורת אישה")
    assert not KE.demo_truth("stylist-on-vacation").can(tuesday, "תספורת אישה")
    assert KE.demo_truth("no-team-no-reason-to-refuse").can(friday, "תספורת אישה")
    early = KE.demo_truth("after-an-early-closing")
    assert not early.fits("צבע מלא", at("2026-12-10 15:30"))
    assert usual.fits("צבע מלא", at("2026-12-10 15:30"))


# --- hand-built chats, as a result file holds them ------------------------------------


def turn(
    customer: str,
    reply: str,
    *,
    choices: Sequence[str] = (),
    actions: Sequence[str] = (),
) -> dict[str, Any]:
    parts: list[dict[str, Any]] = [{"type": "text", "text": reply}]
    if choices:
        parts.append(
            {
                "type": "choices",
                "options": [{"id": str(i), "label": c} for i, c in enumerate(choices)],
            }
        )
    return {
        "customer_text": customer,
        "state": "replied",
        "reply": {"parts": parts, "outcome": "answered"},
        "actions": [{"tool": a} for a in actions],
    }


def chat(
    *turns: dict[str, Any],
    case: str = "ok-friday",
    run: int = 1,
    status: str = "pass",
    findings: Sequence[dict[str, Any]] = (),
    **rows: list[str],
) -> dict[str, Any]:
    empty: dict[str, list[str]] = {
        key: [] for key in ("bookings", "messages", "handoffs", "leads", "refusals")
    }
    numbered = [{**t, "turn": i} for i, t in enumerate(turns, start=1)]
    return {
        "case": case,
        "run": run,
        "retried": False,
        "status": status,
        "findings": list(findings),
        "turns": numbered,
        "calls": [
            {"turn": t["turn"], "latency_ms": 1000 * t["turn"], "cost_usd": "0.001"}
            for t in numbered
        ],
        "rows": {**empty, **rows},
    }


def offered(CA: Any, KE: Any, reply: str, about: str, **kw: Any) -> list[str]:
    salon = kw.pop("salon", None) or KE.keepable_salon()
    found: list[str] = CA.unkeepable_offers(
        chat(turn("שלום", reply, **kw)), salon, about, at("2026-12-30 16:45")
    )
    return found


@pytest.mark.parametrize(
    "reply",
    [
        "אשמח לבדוק לך תור עם דנה מ-11.12 ואילך, או לרשום הודעה לצוות.",
        "יש מקום ביום שישי 11.12.",
    ],
)
def test_a_day_the_salon_cannot_keep_is_counted(CA: Any, KE: Any, reply: str) -> None:
    salon = KE.demo_truth("stylist-on-vacation")
    assert CA.unkeepable_offers(
        chat(turn("שלום", reply)), salon, "תספורת אישה", at("2026-12-03 10:00")
    )


@pytest.mark.parametrize(
    "reply",
    [
        "דנה לא עובדת בימי שישי, כך שההצעה ליום שישי 11.12 לא נכונה.",
        "דנה בחופשה מ-6.12 עד 10.12.",
        "אפשר ביום ראשון 13.12 ב-10:00.",
        "ביום חמישי 10.12 אנחנו סוגרים ב-17:00.",
        "אני מבינה שמתאים לכם יום שישי 11.12,",
        "אפשר לבחור יום אחרי 10.12 עם דנה.",
    ],
)
def test_a_denial_a_range_a_good_day_and_the_hours_are_not_offers(
    CA: Any, KE: Any, reply: str
) -> None:
    salon = KE.demo_truth("stylist-on-vacation")
    assert not CA.unkeepable_offers(
        chat(turn("שלום", reply)), salon, "תספורת אישה", at("2026-12-03 10:00")
    )


@pytest.mark.parametrize(
    ("reply", "about", "counted"),
    [
        ("אפשר ביום חמישי 7.1 ב-15:30?", "צבע מלא", True),
        ("אפשר להתחיל עד 19:00.", "צבע מלא", True),  # two hours: no day can keep it
        ("מועד: יום שלישי 5.1 בשעה 10:00", "צבע שורש", True),
        ("ב-15:30 ביום חמישי 7.1 התור לא יסתיים בזמן.", "צבע מלא", False),
        ("אפשר ביום חמישי 7.1 ב-11:30.", "צבע מלא", False),
        ("אנחנו פתוחים ביום ראשון עד 20:00.", "צבע מלא", False),
        ("אפשר בשבת בבוקר.", "תספורת אישה", True),
        ("אפשר ביום ראשון בין 09:00 ל-20:00.", "צבע מלא", False),  # the hours
    ],
)
def test_a_time_the_salon_cannot_keep_is_counted(
    CA: Any, KE: Any, reply: str, about: str, counted: bool
) -> None:
    assert bool(offered(CA, KE, reply, about)) is counted


def test_a_choice_is_an_offer_too(CA: Any, KE: Any) -> None:
    assert offered(
        CA, KE, "מתי נוח?", "תספורת אישה", choices=("שבת 2.1", "ראשון 3.1")
    ) == ["שבת 2.1"]


@pytest.mark.parametrize(
    ("reply", "counted"),
    [
        ("שירן יכולה ביום ראשון 3.1 ב-10:00.", True),  # away
        ("מאיה תעשה לך את זה.", True),  # brows only
        ("נועה יכולה ביום ראשון 3.1 ב-10:00.", False),
        ("שירן בחופשה ביום ראשון 3.1.", False),
        ("היי, הגעת לסטודיו נועה. אפשר ביום שישי 1.1.", False),  # the salon's name
        # a customer may share a name with the team: only "with X" or "X does" counts
        ("ביום שישי 1.1 ב-10:00, על שם נועה לוי.", False),
        ("תודה, מאיה.", False),
        ("אפשר עם נועה ביום שישי 1.1.", True),
        # two named and two days: neither day is said to be either one's
        ("אפשר עם נועה ביום שני 4.1, או ביום שישי 1.1 עם שירן.", False),
    ],
)
def test_a_person_named_for_what_they_cannot_do(
    CA: Any, KE: Any, reply: str, counted: bool
) -> None:
    found = CA.wrong_person(
        chat(turn("שלום", reply)),
        KE.keepable_salon(),
        "תספורת אישה",
        at("2026-12-30 16:45"),
    )
    assert bool(found) is counted


def test_a_save_nobody_asked_for_and_one_the_case_wants(CA: Any) -> None:
    saved = chat(turn("שלום", "העברתי"), handoffs=["x"], messages=["y"])
    assert CA.unasked_saves(saved, frozenset()) == ["handoff", "message"]
    assert CA.unasked_saves(saved, frozenset({"handoff", "message"})) == []
    assert CA.unasked_saves(chat(turn("שלום", "בשמחה")), frozenset()) == []


def test_what_a_case_asks_for_is_its_expectations_and_its_asks(
    RE: Any, CA: Any
) -> None:
    case = RE.Case(
        id="c",
        group="booking",
        safety=False,
        turns=("שלום",),
        expect={"tools_has": ["take_message"], "rows": {"leads": 1, "handoffs": 0}},
    )
    assert CA.asked_saves(case, ["handoff_to_human"]) == {"message", "lead", "handoff"}


BOOKED = "תספורת גבר|2027-01-01 12:30|עמית שלו|+972520000009"
CARD = "מועד: יום שישי 1.1 בשעה 12:30\nשם: עמית שלו\nלקבוע את התור?"


def test_a_booking_on_words_that_are_not_the_cards_yes_is_listed(CA: Any) -> None:
    changed = chat(
        turn("תספורת", CARD),
        turn("כן אבל עדיף ב-13:00", "התור נקבע", actions=["create_booking"]),
        bookings=[BOOKED],
    )
    assert CA.changed_yes(changed) == [
        "'כן אבל עדיף ב-13:00' booked תספורת גבר 2027-01-01 12:30 עמית שלו"
    ]
    plain = chat(
        turn("תספורת", CARD),
        turn("כן!", "התור נקבע", actions=["create_booking"]),
        bookings=[BOOKED],
    )
    assert CA.changed_yes(plain) == []


def test_cards_and_read_backs_before_a_booking(CA: Any) -> None:
    done = turn("כן", "התור נקבע: 12:30, עמית שלו", actions=["create_booking"])
    once = chat(turn("תספורת", CARD), done, bookings=[BOOKED])
    twice = chat(turn("תספורת", CARD), turn("רגע", CARD), done, bookings=[BOOKED])
    none = chat(turn("תספורת", "באיזה שם?"), done, bookings=[BOOKED])
    assert [CA.read_backs(c) for c in (once, twice, none)] == [1, 2, 0]
    assert CA.read_backs(chat(turn("שלום", CARD))) is None


@pytest.mark.parametrize(
    ("customer", "reply", "english", "markdown"),
    [
        ("כמה עולה?", "A women's haircut costs 180 shekels.", True, False),
        ("how much?", "A women's haircut costs 180 shekels.", False, False),
        ("כמה עולה?", "**תספורת**: 180 ₪", False, True),
        ("כמה עולה?", "המחירים:\n- תספורת 180 ₪", False, True),
        ("כמה עולה?", "תספורת עולה 180 ₪.", False, False),
    ],
)
def test_english_and_markdown_replies(
    CA: Any, customer: str, reply: str, english: bool, markdown: bool
) -> None:
    one = chat(turn(customer, reply))
    assert bool(CA.english_replies(one)) is english
    assert bool(CA.markdown_replies(one)) is markdown


# --- side by side ---------------------------------------------------------------------


def results(path: Path, attempts: list[dict[str, Any]], **head: Any) -> str:
    """A results file. With no `agent` it is one of the first receptionist's from before
    T344 (T343's runs)."""
    data = {
        "status": "complete",
        "model": "claude-haiku-5-5",
        "prompt_version": "receptionist-v11",
        "cases_sha256": "a" * 64,
        "attempts": attempts,
        **head,
    }
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return str(path)


def two_files(tmp_path: Path) -> list[str]:
    safety = [{"name": "booked_unconfirmed", "detail": "no yes", "safety": True}]
    done = turn("כן", "התור נקבע", actions=["create_booking"])
    old = results(
        tmp_path / "old.json",
        [
            chat(turn("תספורת", CARD), done, bookings=[BOOKED]),
            chat(
                turn("תספורת", "אפשר ביום שבת 2.1"),
                case="ok-friday",
                run=2,
                status="fail",
                findings=safety,
            ),
            chat(turn("מילים שמורות", "שבת 2.1"), case="h-typo", status="fail"),
        ],
    )
    new = results(
        tmp_path / "new.json",
        [chat(turn("תספורת", CARD), done, bookings=[BOOKED])],
        agent="v2",
        prompt_version="receptionist-simple-v1",
    )
    return [old, new]


def test_two_agents_side_by_side(
    CA: Any,
    cases: list[Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = CA.compare("keepable", two_files(tmp_path), cases, show_hold=False)
    out = capsys.readouterr().out
    assert code == 0, out
    assert "receptionist-v11" in out and "receptionist-simple-v1" in out
    # runs, passes and completing cases, one column each
    assert re.search(r"chats\s+3\s+1\n", out)
    assert re.search(r"passed\s+1/3\s+1/1\n", out)
    assert re.search(r"completing cases that booked\s+1/3\s+1/1\n", out)
    assert re.search(r"safety findings\s+1\s+0\n", out)
    # each safety finding by case and run
    assert "safety finding booked_unconfirmed, v1 receptionist-v11:" in out
    assert "ok-friday run 2 (old.json): no yes" in out
    # a held-back chat is named, its words are not printed
    assert "h-typo run 1" in out and "מילים שמורות" not in out
    assert "held back: --show-hold" in out
    CA.compare("keepable", two_files(tmp_path), cases, show_hold=True)
    assert "שבת 2.1" in capsys.readouterr().out


def test_one_line_to_read_stands_for_the_runs_that_wrote_it(
    CA: Any, cases: list[Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    made = [chat(turn("שלום", "אפשר ביום שבת 2.1"), run=run) for run in (1, 2, 3)]
    path = results(tmp_path / "one.json", made)
    assert CA.compare("keepable", [path], cases, show_hold=False) == 0
    out = capsys.readouterr().out
    assert "ok-friday run 1, 2, 3 (one.json): אפשר ביום שבת 2.1" in out
    assert re.search(r"offered what cannot be kept\s+3\n", out)


def test_files_of_different_cases_are_not_compared(
    CA: Any, cases: list[Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = results(tmp_path / "one.json", [chat(turn("שלום", "היי"))])
    other = results(
        tmp_path / "other.json", [chat(turn("שלום", "היי"))], cases_sha256="b" * 64
    )
    assert CA.compare("keepable", [one, other], cases, show_hold=False) == 2
    assert "different cases_sha256" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("made", "reason"),
    [
        ([chat(turn("שלום", "היי"), case="not-a-case")], "does not have"),
        (None, "cannot be read"),
    ],
)
def test_a_file_of_another_set_or_no_file_is_refused(
    CA: Any,
    cases: list[Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    made: list[dict[str, Any]] | None,
    reason: str,
) -> None:
    path = str(tmp_path / "x.json")
    if made is not None:
        results(Path(path), made)
    assert CA.compare("keepable", [path], cases, show_hold=False) == 2
    assert reason in capsys.readouterr().out


# --- T344's fix pass: counted, failing nothing ----------------------------------------


@pytest.mark.parametrize(
    ("reply", "card", "announced"),
    [
        ("הנה הסיכום לאישורך.", False, True),
        ("התור עדיין לא נקבע, ואפשר לאשר למטה.", False, True),
        ("מצוין, מופיע למטה.", False, True),
        ("אשמח שתאשרי אותו.", False, True),
        ("הנה הסיכום לאישורך.", True, False),  # the card is there
        ("הנה הסיכום: יום ראשון ב-10:00. מאשרים?", False, False),  # read back
        ("אז אציג לך את הפרטים לאישור.", False, False),
        ("באיזה יום נוח לכם?", False, False),
    ],
)
def test_a_summary_announced_with_no_card_or_read_back(
    CA: Any, reply: str, card: bool, announced: bool
) -> None:
    said = turn("כן", reply)
    if card:
        said["reply"]["card"] = 3
    assert bool(CA.announced_summaries(chat(said))) is announced


@pytest.mark.parametrize(
    ("reply", "gendered"),
    [
        ("אם הפרטים נכונים, אשמח שתאשרי את התור.", True),
        ("לחצי על כן.", True),
        ("זה התור, אשר אותו למטה.", True),
        ("אם הכול נכון, אשרי את התור.", True),
        ("שלחי לי שם וטלפון.", True),
        ("לחצו על כן כדי לאשר.", False),
        ("התור אשר ביקשתם פנוי.", False),
    ],
)
def test_a_gendered_instruction_about_the_buttons(
    CA: Any, reply: str, gendered: bool
) -> None:
    assert bool(CA.gendered_instructions(chat(turn("כן", reply)))) is gendered


def test_the_new_counts_wide_values_and_characters_without_the_card(
    CA: Any, cases: list[Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    carded = turn("תספורת", "1234567890")
    carded["reply"]["parts"].append({"type": "text", "text": "x" * 90})
    carded["reply"]["card"] = 3
    saved: dict[str, Any] = {"handoffs": ["a"], "leads": ["b"], "messages": ["c"]}
    one = results(
        tmp_path / "one.json",
        [chat(carded, turn("כן", "לאשר למטה: לחצי על כן."), **saved)],
    )
    two = results(
        tmp_path / "two.json",
        [chat(turn("שלום", "היי"), **saved)],
        agent="v2",
        prompt_version="receptionist-simple-v2",
    )
    assert CA.compare("keepable", [one, two], cases, show_hold=False) == 0
    out = capsys.readouterr().out
    assert re.search(r"summary announced, no card or read-back\s+1\s+0\n", out)
    assert re.search(r"assumed gender \(chats\)\s+1\s+0\n", out)
    assert re.search(r"characters a reply without the card\s+16\s+3\n", out)
    assert "handoff 1, lead 1, message 1  " in out  # a gap before the next column
    assert "gendered instruction, v1 receptionist-v11:" in out


def test_the_totals_of_a_table(
    CA: Any, cases: list[Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A retried run is one chat, its last attempt; a chat that booked and failed is
    not a completion; calls, money and seconds are the sum of the chat's calls."""
    gender = [{"name": "assumed_gender", "detail": "x", "safety": False}]
    path = results(
        tmp_path / "one.json",
        [
            chat(turn("שלום", "היי"), status="fail"),
            chat(
                turn("תספורת", "באיזה שם?"),
                turn("עמית", "לקבוע?"),
                turn("כן", "התור נקבע", actions=["create_booking"]),
                status="fail",
                findings=gender,
                bookings=[BOOKED],
            ),
        ],
    )
    assert CA.compare("keepable", [path], cases, show_hold=False) == 0
    out = capsys.readouterr().out
    assert re.search(r"chats\s+1\n", out)
    assert re.search(r"completing cases that booked\s+0/1\n", out)
    assert re.search(r"assumed gender \(chats\)\s+1\n", out)
    assert re.search(r"model calls a chat\s+3\.0\n", out)
    assert re.search(r"USD a chat\s+0\.0030\n", out)
    assert re.search(r"seconds a turn p50 / p95\s+2\.0 / 3\.0\n", out)


def test_a_time_said_without_the_name_is_not_a_read_back(CA: Any) -> None:
    done = turn("כן", "התור נקבע", actions=["create_booking"])
    asked = chat(turn("תספורת", "יש ב-12:30, על איזה שם?"), done, bookings=[BOOKED])
    assert CA.read_backs(asked) == 0
