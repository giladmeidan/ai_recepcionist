"""`scripts/page_at_failure.py` (T393) prints the page of a failed browser test into
GitHub's public log: the text a person needs, never what was typed or a link's token."""

import importlib
import subprocess
import sys
from pathlib import Path
from typing import Any

# No type stubs for PyYAML are installed (as in `test_ci_workflow.py`).
yaml: Any = importlib.import_module("yaml")

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "page_at_failure.py"
PAGE = """- main:
  - heading "חיוב ומנוי" [level=1]
  - status:
    - text: הכרטיס נשמר
  - textbox "Email": typed-1@example.com
  - textbox "Password" [active]: typed-2
  - 'textbox "Name: full" [disabled]': typed-3
  - textbox:
    - /placeholder: 05x
    - text: typed-4
  - searchbox "a \\"b\\"": typed-5
  - combobox "City":
    - option "typed-6" [selected]
  - spinbutton "Price": "77123"
  - link "Reset":
    - /url: http://127.0.0.1:3000/auth/confirm?token_hash=tok-1&type=recovery
  - link "Part":
    - /url: /auth/callback#access_token=tok-2
  - link "Relative":
    - /url: "?token=tok-3"
  - link "Spaces":
    - /url: confirm?next=/en&q=a b tok-4
  - text: see http://127.0.0.1:3000/auth/confirm?token_hash=tok-5
  - text: "::error::from the page"
- button "after"
"""
OLD = '- paragraph: "##[error]x"\n- button "##[add-mask]abc": "###[group]y"\n'


def context(page: str) -> str:
    return (
        "# Error details\n\n```\nError: failed\n```\n\n```yaml\n"
        f"{page}```\n\n# Test source\n\n```ts\nconst password = 'source-1';\n```\n"
    )


def failed(root: Path, name: str, text: str) -> None:
    folder = root / "tests" / "e2e" / "test-results" / name
    folder.mkdir(parents=True)
    (folder / "error-context.md").write_text(text, encoding="utf-8")


def printed(root: Path) -> str:
    """As the workflow runs it: from the checkout, and it always exits 0."""
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT)],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert done.stderr == ""
    return done.stdout


def test_it_prints_the_page_and_leaves_out_what_was_typed_and_links_tokens(
    tmp_path: Path,
) -> None:
    failed(tmp_path, "billing-chromium", context(PAGE))
    out = printed(tmp_path)
    assert out.startswith("the page when this test failed: billing-chromium\n")
    for shown in ("חיוב ומנוי", "הכרטיס נשמר", '"Password"', "/auth/confirm?", "after"):
        assert shown in out
    for hidden in ("typed-", "77123", "tok-", "source-1"):
        assert hidden not in out


def test_no_line_of_a_page_can_be_a_command_to_the_runner(tmp_path: Path) -> None:
    failed(tmp_path, "a", context("::error::x\n  ::stop-commands::y\n" + PAGE + OLD))
    lines = printed(tmp_path).splitlines()
    assert all(line.startswith("| ") for line in lines[1:])
    # The runner still takes its older form, `##[command]`, anywhere in a line.
    assert "| - button" in lines[-1] and "##[" not in "".join(lines)


def test_it_prints_nothing_without_a_failure_and_never_fails(tmp_path: Path) -> None:
    assert printed(tmp_path) == ""
    failed(tmp_path, "a", "# Error details\n")
    folder = tmp_path / "tests" / "e2e" / "test-results" / "b"
    folder.mkdir()
    (folder / "error-context.md").write_bytes(b"\xff\xfe")
    out = printed(tmp_path)
    assert "| no page text" in out
    assert "| could not be read (UnicodeDecodeError)" in out


def test_a_long_page_and_many_failures_are_cut(tmp_path: Path) -> None:
    for number in range(7):
        failed(tmp_path, f"t{number}", context("- text: x\n" * 450))
    out = printed(tmp_path)
    assert out.count("the page when this test failed") == 5
    assert out.count("| ... 250 more lines") == 5
    assert "2 more failed tests are not shown" in out


def test_ci_prints_it_last_and_still_uploads_nothing() -> None:
    path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    steps = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]["gate"]["steps"]
    assert steps[-1]["run"] == "python3 -I scripts/page_at_failure.py"
    assert not [s for s in steps if "upload" in s.get("uses", "")]
