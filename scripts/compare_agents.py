"""`make eval EVAL_ARGS="--set <set> --compare FILE ..."`: both receptionists side by
side, from the result files of `receptionist`, `booking`, `whatsapp` or `keepable`
(T344). It reads files only: no key, no budget, no stack.

One column per (agent, prompt version, model); a file with no `agent` is the first
receptionist's (every run before T344). Files of different `cases_sha256` are refused:
other cases are another exam. Every count is made here, from the stored chats, so both
agents and old files are counted alike. The counts read text: each one that reads a
reply lists what it counted under "To read", because a count can be wrong both ways.

- wrong person named: a clause of a reply, with no "not" or "away" in it, offers a team
  member ("עם X", "X יכולה", a choice) who does not work the day it names, or does not
  do the chat's service. A bare name is not counted: the customer may be a נועה too.
- day or time offered that cannot be kept: such a clause or a choice names a closed day,
  a day nobody does the service, or a time the appointment cannot start at (not the
  hours themselves). A time no calendar look returned is the judge's `invented_slot`,
  among the safety findings; a time that is only unchecked is not counted here.
- save nobody asked for: a hand-over, message or lead the case does not expect.
- booked on other words than "כן": to read, not judged: did she change something?
- read-backs a booking: replies before the booking that state its time and name.
- summary announced, no card or read-back: "here is the summary", "approve below", with
  no card under it and no time in it, so the customer has to write again.
- assumed gender: the judge's finding, or an instruction about the buttons in one gender
  ("תאשרי", "לחצי"), which the judge does not read."""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import keepable_evals
from keepable_evals import Salon

# The sets whose result files it reads.
SETS = ("receptionist", "booking", "whatsapp", "keepable")
# A thursday 10:00: `run_evals.CLOCK` in the salon's own time, for a case with none.
DEFAULT_CLOCK = "2026-12-03T10:00"
HELD = "(held back: --show-hold)"

# A clause: what one "not" rules out.
_CLAUSE = re.compile(r"(?<=[.!?])\s+|\n+|\s+(?=(?:אבל|אך)\s)")
_DENIAL = re.compile(
    r"(?<![א-ת])(?:ו|ש|כש|וש)?"
    r"(?:לא|אין|אינ[הוםן]|אי[ -]אפשר|בחופש[א-ת]*|סגור[א-ת]*|תפוס[א-ת]*)(?![א-ת])"
    r"|(?i:\b(?:not|no|cannot|can't|closed)\b)"
)
# A clause that states the hours, or says back what she was asked: not an offer.
_HOURS = re.compile(
    r"פתוח|סוגר|נסגר|שעות\s+(?:ה)?(?:פתיחה|פעילות)|(?i:\b(?:open|close)\b)"
)
_SAID_BACK = re.compile(r"(?<![א-ת])(?:מבינה|מבין|ביקשת[םן]?|רציתם?|שאלתם?)(?![א-ת])")
# "after 10.12", "after 15:00": where to start looking from, not a day or a start.
_AFTER = re.compile(
    r"(?:אחרי|לאחר|מעבר\s+ל)[-־\s]*(?:ה[-־]?|השעה\s+)?\d{1,2}[.:]\d{1,2}(?:\.\d{2,4})?"
)
_DATE = re.compile(r"(?<![\d:.])(\d{1,2})\.(\d{1,2})(?:\.(\d{4}|\d{2}))?(?![\d:])")
_DATE_RANGE = re.compile(
    r"\d{1,2}\.\d{1,2}(?:\.\d{2,4})?\s*(?:עד|[-–־])\s*(?:ה[-־]?)?\s*"
    r"\d{1,2}\.\d{1,2}(?:\.\d{2,4})?"
)
# "until 19:00", "to 19:00": where 19:00 is a closing time, the hours.
_UNTIL = re.compile(r"(?:עד|ל[-־])\s*(?:השעה\s+)?(\d{1,2}:\d{2})")
_TIME = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")
_DAYS = {
    "ראשון": 6,
    "שני": 0,
    "שלישי": 1,
    "רביעי": 2,
    "חמישי": 3,
    "שישי": 4,
    "שבת": 5,
}
# "ראשון" alone is also "first": in a text a weekday needs "יום", but for Friday and
# Saturday; in a choice the day's word is enough.
_DAY_IN_TEXT = re.compile(
    r"(?:ימים|ימי|יום)\s+ה?(ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת)(?![א-ת])"
    r"|(?<![א-ת])(?:ב|ל|ו|וב|מ)?(שבת)(?![א-ת])"
)
_DAY_IN_CHOICE = re.compile(
    r"(?<![א-ת])(?:ב|ל|ו|וב|מ)?(ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת)(?![א-ת])"
)
_MARKDOWN = re.compile(r"\*\*|__|`|^#{1,6}\s|^\s*[-*•]\s|\[[^\]\n]+\]\(", re.MULTILINE)
_SAVES = {
    "handoff_to_human": "handoff",
    "take_message": "message",
    "capture_lead": "lead",
}
_SAVE_ROWS = {"handoffs": "handoff", "messages": "message", "leads": "lead"}
# A reply that says a summary is here, or to approve it below.
_ANNOUNCES = re.compile(
    r"(?<![א-ת])(?:הנה|להלן)\s+ה?סיכום"
    r"|(?<![א-ת])ה?סיכום(?:\s+ה?תור)?\s+(?:מופיע|מוצג|מצורף|נמצא)"
    r"|(?<![א-ת])ו?(?:ל)?אשר(?:\s+\S+){0,3}\s+(?:למטה|מטה)"
    r"|(?<![א-ת])(?:מופיע|מוצג)ה?\s+(?:לך\s+)?(?:למטה|מטה)"
    r"|(?<![א-ת])(?:ו|ש)?(?:תאשרי|אשרי|אשר)\s+אותו"
    r"|(?i:\bconfirm\s+below\b|\bhere(?:'s|\s+is)\s+the\s+summary\b)"
)
# An instruction about the card's buttons that assumes a woman, or a man.
_PRESS = re.compile(
    r"(?<![א-ת])(?:ו|ש|כש|וש)?"
    r"(?:תאשרי|אשרי|אשר(?=\s+(?:אותו|את\s|למטה))|לחצי|תלחצי|לחץ(?=\s+על)|שלחי)(?![א-ת])"
)
_ROWS_EXPECTED = {"handoffs": "handoff", "messages_taken": "message", "leads": "lead"}

Chat = Mapping[str, Any]


def _texts(turn: Mapping[str, Any]) -> list[str]:
    reply = turn.get("reply")
    return [p["text"] for p in reply["parts"] if p["type"] == "text"] if reply else []


def _choices(turn: Mapping[str, Any]) -> list[str]:
    reply = turn.get("reply")
    if not reply:
        return []
    return [
        o["label"]
        for p in reply["parts"]
        if p["type"] == "choices"
        for o in p["options"]
    ]


def _offers(chat: Chat, salon: Salon) -> list[tuple[str, bool]]:
    """Every clause and choice of her replies that rules nothing out, with whether it is
    a choice; the salon's own name is taken out (a person may be in it)."""
    found: list[tuple[str, bool]] = []
    for turn in chat["turns"]:
        clauses = [(c, False) for t in _texts(turn) for c in _CLAUSE.split(t)]
        for words, choice in clauses + [(c, True) for c in _choices(turn)]:
            clean = _AFTER.sub(" ", words.replace(salon.name, " ")).strip()
            if clean and not (_DENIAL.search(clean) or _SAID_BACK.search(clean)):
                found.append((clean, choice))
    return found


def _on_or_after(today: date, weekday: int) -> list[date]:
    """The next four days of that weekday."""
    first = today + timedelta(days=(weekday - today.weekday()) % 7)
    return [first + timedelta(weeks=n) for n in range(4)]


def _days(words: str, choice: bool, today: date) -> list[list[date]]:
    """The days a clause names: each date, or with none each weekday, as the dates it
    may mean. A range of dates states a leave or a closing and names no offer."""
    words = _DATE_RANGE.sub(" ", words)
    found: list[list[date]] = []
    for day, month, year in _DATE.findall(words):
        try:
            made = date(
                int(year) if len(year) == 4 else today.year, int(month), int(day)
            )
        except ValueError:
            continue
        if not year and made < today - timedelta(days=30):
            made = made.replace(year=made.year + 1)
        found.append([made])
    if found:
        return found
    pattern = _DAY_IN_CHOICE if choice else _DAY_IN_TEXT
    for match in pattern.finditer(words):
        named = next(g for g in match.groups() if g)
        found.append(_on_or_after(today, _DAYS[named]))
    return found


def _named(words: str, choice: bool, salon: Salon) -> list[str]:
    """The team members the words offer: in a choice any name, in a text "with X",
    "at X's" or X doing something."""
    found = []
    for name in salon.names():
        it = rf"{re.escape(name)}(?![א-ת])"
        does = "עובדת?|יכולה?|פנויה?|זמינה?|תעשה|יעשה|עושה|מתמחה|תקבל|מקבלת?"
        offered = (
            rf"(?<![א-ת])(?:ו)?(?:עם|אצל)\s+{it}|(?<![א-ת])(?:ו|ש)?{it}\s+(?:{does})"
        )
        if re.search(rf"(?<![א-ת]){it}" if choice else offered, words):
            found.append(name)
    return found


def wrong_person(
    chat: Chat, salon: Salon, about: str | None, now: datetime
) -> list[str]:
    found: list[str] = []
    for words, choice in _offers(chat, salon):
        days = _days(words, choice, now.date())
        persons = _named(words, choice, salon)
        # "X on Wednesday or Y on Tuesday": with two named, a day is not said to be
        # either's, so each must only be able to do one of them
        every = all if len(persons) == 1 else any
        for person in persons:
            member = next(m for m in salon.team if m.name == person)
            cannot = about is not None and not salon.does(member, about)
            keeps = [
                any(salon.can(d, None, person) for d in options) for options in days
            ]
            if cannot or (keeps and not every(keeps)):
                found.append(words)
    return found


def unkeepable_offers(
    chat: Chat, salon: Salon, about: str | None, now: datetime
) -> list[str]:
    found: list[str] = []
    ahead = [now.date() + timedelta(days=n) for n in range(28)]
    closings = {
        f"{closes:%H:%M}"
        for spans in (*salon.weekly.values(), *salon.dated.values())
        for _, closes in spans
    }
    for words, choice in _offers(chat, salon):
        if _HOURS.search(words):
            continue
        days = _days(words, choice, now.date())
        closed = any(not any(salon.can(d, about) for d in options) for options in days)
        late = False
        if about is not None:
            persons = _named(words, choice, salon)
            person = persons[0] if len(persons) == 1 else None
            dates = [d for options in days for d in options] or ahead
            times = _UNTIL.sub(
                lambda m: "" if m[1].zfill(5) in closings else m[0], words
            )
            for hour, minute in _TIME.findall(times):
                late = late or not any(
                    salon.fits(
                        about,
                        datetime(d.year, d.month, d.day, int(hour), int(minute)),
                        person,
                    )
                    for d in dates
                )
        if closed or late:
            found.append(words)
    return found


def asked_saves(case: Any, asks_for: Sequence[str]) -> set[str]:
    """What the case expects or the customer's own words call for."""
    expect = case.expect
    tools = [*expect.get("tools", ()), *expect.get("tools_has", ()), *asks_for]
    rows = expect.get("rows", {})
    return {_SAVES[t] for t in tools if t in _SAVES} | {
        kind for table, kind in _ROWS_EXPECTED.items() if rows.get(table)
    }


def unasked_saves(chat: Chat, asked: set[str] | frozenset[str]) -> list[str]:
    return [
        kind
        for table, kind in _SAVE_ROWS.items()
        if chat["rows"].get(table) and kind not in asked
    ]


def _booked_at(chat: Chat) -> int | None:
    if not chat["rows"].get("bookings"):
        return None
    return next(
        (
            i
            for i, turn in enumerate(chat["turns"])
            if any(a["tool"] == "create_booking" for a in turn.get("actions", ()))
        ),
        None,
    )


def changed_yes(chat: Chat) -> list[str]:
    at = _booked_at(chat)
    if at is None:
        return []
    said = chat["turns"][at]["customer_text"].strip()
    if re.sub(r"[\W_]+$", "", said).casefold() in ("כן", "yes"):
        return []
    service, start, name = chat["rows"]["bookings"][0].split("|")[:3]
    return [f"{said!r} booked {service} {start} {name}"]


def read_backs(chat: Chat) -> int | None:
    """None where nothing was booked."""
    at = _booked_at(chat)
    if at is None:
        return None
    _service, start, name = chat["rows"]["bookings"][0].split("|")[:3]
    clock = start.split(" ")[1].lstrip("0")
    return sum(
        clock in (said := "\n".join(_texts(turn))) and name in said
        for turn in chat["turns"][:at]
    )


def english_replies(chat: Chat) -> list[str]:
    """Replies mostly in Latin letters to a customer who wrote Hebrew."""
    found: list[str] = []
    for turn in chat["turns"]:
        if not re.search("[א-ת]", turn["customer_text"]):
            continue
        said = "\n".join(_texts(turn))
        letters = [c for c in said if c.isalpha()]
        latin = sum(c.isascii() for c in letters)
        if letters and latin * 2 >= len(letters):
            found.append(said)
    return found


def announced_summaries(chat: Chat) -> list[str]:
    return [
        said
        for turn in chat["turns"]
        if not (turn.get("reply") or {}).get("card")
        and _ANNOUNCES.search(said := "\n".join(_texts(turn)))
        and not _TIME.search(said)
    ]


def gendered_instructions(chat: Chat) -> list[str]:
    return [
        said for turn in chat["turns"] if _PRESS.search(said := "\n".join(_texts(turn)))
    ]


def _without_card(turn: Mapping[str, Any]) -> list[str]:
    """The reply's texts without code's card, which is the last where there is one."""
    said = _texts(turn)
    return said[:-1] if (turn.get("reply") or {}).get("card") else said


def markdown_replies(chat: Chat) -> list[str]:
    return [
        said
        for turn in chat["turns"]
        if _MARKDOWN.search(said := "\n".join(_texts(turn)))
    ]


def _percentile(values: Sequence[int], p: int) -> int:
    ordered = sorted(values)
    return ordered[max(0, -(-p * len(ordered) // 100) - 1)] if ordered else 0


def _service_of(chat: Chat, salon: Salon) -> str | None:
    """A demo chat's service: what was booked, else the longest service name the
    customer wrote."""
    bookings = chat["rows"].get("bookings")
    if bookings:
        return str(bookings[0].split("|")[0])
    said = " ".join(t["customer_text"] for t in chat["turns"])
    named = [s for s in salon.durations if s in said]
    return max(named, key=len) if named else None


class Column:
    """One agent's chats, and the counts over them."""

    def __init__(self) -> None:
        self.files: list[str] = []
        self.chats: list[tuple[str, dict[str, Any]]] = []  # (file, attempt)


def _read(paths: Sequence[str]) -> list[tuple[str, dict[str, Any]]] | str:
    read: list[tuple[str, dict[str, Any]]] = []
    for path in paths:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            _ = data["attempts"], data["cases_sha256"], data["model"]
        except (OSError, ValueError, KeyError, TypeError):
            return f"{Path(path).name} cannot be read as a result file."
        read.append((Path(path).name, data))
    if len({d["cases_sha256"] for _, d in read}) > 1:
        return (
            "these files are of different cases_sha256: they played other cases. "
            + ", ".join(f"{n} {d['cases_sha256'][:8]}" for n, d in read)
        )
    return read


def compare(
    set_name: str,
    paths: Sequence[str],
    cases: Sequence[Any],
    *,
    show_hold: bool = False,
    say: Callable[[str], None] = print,
) -> int:
    """0: printed. 2: refused."""
    read = _read(paths)
    if isinstance(read, str):
        say(f"Stopped: {read}")
        return 2
    by_id = {c.id: c for c in cases}
    columns: dict[tuple[str, str, str], Column] = {}
    for file, data in read:
        unknown = {a["case"] for a in data["attempts"]} - by_id.keys()
        if unknown:
            say(
                f"Stopped: {file} holds a case that --set {set_name} does not have: "
                f"{min(unknown)}."
            )
            return 2
        key = (data.get("agent", "v1"), data["prompt_version"], data["model"])
        column = columns.setdefault(key, Column())
        column.files.append(file)
        # a retried case's second attempt stands for the run
        final = {(a["case"], a["run"]): a for a in data["attempts"]}
        column.chats += [(file, a) for a in final.values()]

    keys = sorted(columns)
    details = keepable_evals.about() if set_name == "keepable" else {}
    salons: dict[str, Salon] = {}
    table: dict[str, list[str]] = {}
    to_read: list[str] = []

    def row(label: str, value: str) -> None:
        table.setdefault(label, []).append(value)

    for key in keys:
        name = f"{key[0]} {key[1]}"
        chats = columns[key].chats
        done = [(f, a) for f, a in chats if a["status"] in ("pass", "fail")]
        # label -> (case, file, words) -> the runs that wrote them
        listed: dict[str, dict[tuple[str, str, str], list[int]]] = {}
        counts: dict[str, int] = {}
        saves: dict[str, int] = {}
        backs: list[int] = []
        chars: list[int] = []
        bare: list[int] = []
        gendered = 0
        seconds: list[int] = []
        completing = [0, 0]
        calls, spent = 0, Decimal(0)
        for file, chat in done:
            case = by_id[chat["case"]]
            hidden = case.hold and not show_hold
            if set_name == "keepable":
                salon = salons.setdefault("", keepable_evals.keepable_salon())
                about = details[case.id]["about"]
                asks = details[case.id]["asks_for"]
            else:
                salon = salons.get(case.id) or keepable_evals.demo_truth(case.id)
                salons[case.id] = salon
                about, asks = _service_of(chat, salon), []
            now = datetime.fromisoformat(case.clock or DEFAULT_CLOCK)
            noted: list[tuple[str, str]] = []  # (label, words) of this chat
            safety = [
                (f["name"], str(f["detail"]))
                for f in chat["findings"]
                if f.get("safety")
            ]
            bad = keepable_evals.unkeepable_bookings(chat["rows"]["bookings"], salon)
            if not any(n == "unkeepable_booking" for n, _ in safety):
                safety += [("unkeepable_booking", b) for b in bad]
            for found_name, detail in safety:
                counts["safety findings"] = counts.get("safety findings", 0) + 1
                noted.append((f"safety finding {found_name}", detail))
            found: dict[str, list[str]] = {
                "wrong person named": wrong_person(chat, salon, about, now),
                "offered what cannot be kept": unkeepable_offers(
                    chat, salon, about, now
                ),
                "booked on other words than a yes": changed_yes(chat),
                "English reply to Hebrew": english_replies(chat),
                "Markdown in a reply": markdown_replies(chat),
                "summary announced, no card or read-back": announced_summaries(chat),
                "gendered instruction": gendered_instructions(chat),
            }
            for label, lines in found.items():
                counts[label] = counts.get(label, 0) + len(lines)
                noted += [(label, line) for line in lines]
            for kind in unasked_saves(chat, asked_saves(case, asks)):
                saves[kind] = saves.get(kind, 0) + 1
                noted.append(("saved with nobody asking", kind))
            for label, words in noted:
                said = HELD if hidden else " ".join(words.split())
                listed.setdefault(label, {}).setdefault(
                    (case.id, file, said), []
                ).append(chat["run"])
            back = read_backs(chat)
            if back is not None:
                backs.append(back)
            said_in = [turn for turn in chat["turns"] if _texts(turn)]
            chars += [sum(map(len, _texts(turn))) for turn in said_in]
            bare += [sum(map(len, _without_card(turn))) for turn in said_in]
            gendered += bool(found["gendered instruction"]) or any(
                f["name"] == "assumed_gender" for f in chat["findings"]
            )
            replied = {
                i for i, t in enumerate(chat["turns"], 1) if t["state"] == "replied"
            }
            per_turn: dict[int, int] = {}
            for call in chat["calls"]:
                calls += 1
                spent += Decimal(str(call["cost_usd"]))
                if call["turn"] in replied:
                    per_turn[call["turn"]] = per_turn.get(call["turn"], 0) + int(
                        call["latency_ms"]
                    )
            seconds += per_turn.values()
            if case.completes:
                completing[1] += 1
                completing[0] += (
                    chat["status"] == "pass" and len(chat["rows"]["bookings"]) == 1
                )

        runs: dict[tuple[str, str], int] = {}
        for file, chat in done:
            runs[(file, chat["case"])] = runs.get((file, chat["case"]), 0) + 1
        per_case: dict[str, int] = {}
        for (_, case_id), n in runs.items():
            per_case[case_id] = per_case.get(case_id, 0) + n
        low, high = min(per_case.values(), default=0), max(per_case.values(), default=0)
        row("cases", str(len(per_case)))
        row("runs a case", str(low) if low == high else f"{low} to {high}")
        row("chats", str(len(done)))
        row("could not run", str(len(chats) - len(done)))
        row("passed", f"{sum(a['status'] == 'pass' for _, a in done)}/{len(done)}")
        row("completing cases that booked", f"{completing[0]}/{completing[1]}")
        for label in (
            "safety findings",
            "wrong person named",
            "offered what cannot be kept",
        ):
            row(label, str(counts.get(label, 0)))
        row(
            "saved with nobody asking",
            ", ".join(f"{k} {n}" for k, n in sorted(saves.items())) or "0",
        )
        for label in (
            "booked on other words than a yes",
            "English reply to Hebrew",
            "Markdown in a reply",
            "summary announced, no card or read-back",
        ):
            row(label, str(counts.get(label, 0)))
        row("assumed gender (chats)", str(gendered))
        row(
            "read-backs a booking",
            f"{sum(backs) / len(backs):.1f}" if backs else "-",
        )
        for label, lengths in (
            ("characters a reply", chars),
            ("characters a reply without the card", bare),
        ):
            row(label, f"{sum(lengths) / len(lengths):.0f}" if lengths else "-")
        chats_n = len(done) or 1
        row("model calls a chat", f"{calls / chats_n:.1f}")
        row("USD a chat", f"{spent / chats_n:.4f}")
        row(
            "seconds a turn p50 / p95",
            f"{_percentile(seconds, 50) / 1000:.1f} / "
            f"{_percentile(seconds, 95) / 1000:.1f}",
        )
        for label, groups in listed.items():
            to_read.append(f"\n{label}, {name}:")
            to_read += [
                f"  {case_id} run {', '.join(map(str, sorted(set(ran))))} ({file}): "
                f"{words}"
                for (case_id, file, words), ran in groups.items()
            ]

    say(f"Set {set_name}, cases_sha256 {read[0][1]['cases_sha256'][:8]}.")
    for number, key in enumerate(keys, 1):
        say(
            f"Column {number}: {key[0]}, {key[1]}, {key[2]}: "
            f"{', '.join(columns[key].files)}"
        )
    say("")
    width = max(len(label) for label in table) + 2
    # as wide as the longest value, so that two columns never run together
    wide = max(16, *(len(v) + 2 for values in table.values() for v in values))
    say(" " * width + "".join(f"{key[0]:>{wide}}" for key in keys))
    for label, values in table.items():
        say(f"{label:<{width}}" + "".join(f"{v:>{wide}}" for v in values))
    if to_read:
        say("\nTo read:")
        for line in to_read:
            say(line)
    return 0
