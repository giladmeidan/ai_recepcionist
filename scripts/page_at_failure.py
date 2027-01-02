"""What was on the page when a browser test failed, printed for the log (T393).

`make e2e` keeps a file for each failed test, `error-context.md` in its folder under
`tests/e2e/test-results/`, which holds the page as text (Playwright's accessibility
snapshot). On GitHub the machine is gone afterwards and nothing is uploaded (T005,
T013), so the last step of `ci.yml` prints that text. The trace, with its cookies and
links, is never read here.

The log is public. Left out: what was typed into a box (a test's throwaway password),
and the query and fragment of every address (a sign-in link's token). Every line starts
with "| " and a `##[` in it is broken, so that no text of a page can be a command to the
runner (`::...` at a line's start, `##[...` anywhere). At most `MAX_FILES` pages of
`MAX_LINES` lines are printed.

NOT COVERED, and on no screen today: a box inside the label of a radio or a checkbox
(its value becomes part of that label), a slider, a bare `contenteditable`. A page that
repeats a typed value as its own text shows it. So a test types invented values only.

It never fails: no folder, or a file it cannot read, prints nothing or one line."""

import re
import sys
from pathlib import Path

RESULTS = Path("tests/e2e/test-results")
MAX_FILES = 5
MAX_LINES = 200
MAX_WIDTH = 300
HIDDEN = "(left out)"

_SNAPSHOT = re.compile(r"^```yaml\n(.*?)^```$", re.DOTALL | re.MULTILINE)
# `- textbox "Email" [active]: a@b.c`, or `- textbox "Notes":` with its value below.
_BOX = re.compile(
    r"^(\s*)- '?(?:textbox|searchbox|combobox|spinbutton)\b"
    r"(?: \"(?:[^\"\\]|\\.)*\")?(?: \[[^\]]*\])*"
)
# A link's own line: everything from the first `?` or `#`, whatever the address is.
_LINK = re.compile(r"^(\s*- /url: [^?#]*)[?#].*$")
_ADDRESS_TAIL = re.compile(r"(/[^\s?#\"']*)[?#][^\s\"']*")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def safe_lines(snapshot: str) -> list[str]:
    """The snapshot's lines without what was typed and without addresses' queries."""
    lines: list[str] = []
    box: int | None = None  # the indent of the box whose lines are being left out
    for line in snapshot.splitlines():
        if box is not None:
            if not line.strip() or _indent(line) > box:
                continue
            box = None
        found = _BOX.match(line)
        if found:
            box = len(found.group(1))
            more = line[found.end() :].strip()
            line = found.group(0) + (f": {HIDDEN}" if more else "")
        line = _LINK.sub(rf"\1?{HIDDEN}", line)
        line = _ADDRESS_TAIL.sub(rf"\1?{HIDDEN}", line) if "/url:" not in line else line
        lines.append(line[:MAX_WIDTH].replace("##[", "## ["))
    return lines


def report(results: Path) -> list[str]:
    """Every line to print, each already safe for the runner's log."""
    files = sorted(results.glob("*/error-context.md"))
    out: list[str] = []
    for path in files[:MAX_FILES]:
        name = path.parent.name.replace("##[", "## [")
        out.append(f"the page when this test failed: {name}")
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            out.append(f"| could not be read ({type(error).__name__})")
            continue
        lines = [x for page in _SNAPSHOT.findall(text) for x in safe_lines(page)]
        out += [f"| {line}" for line in lines[:MAX_LINES]] or ["| no page text"]
        if len(lines) > MAX_LINES:
            out.append(f"| ... {len(lines) - MAX_LINES} more lines")
    if len(files) > MAX_FILES:
        out.append(f"{len(files) - MAX_FILES} more failed tests are not shown")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    for line in report(RESULTS):
        print(line)
