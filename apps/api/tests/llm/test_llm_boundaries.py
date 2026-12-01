"""Static checks: the provider SDK and its HTTP library stay inside the adapter (AC 14),
and a cassette never holds a secret (AC 13)."""

import ast
import json
import re
from pathlib import Path

import pytest
from aibos_api.modules.llm import LLMRequest

LLM_TESTS = Path(__file__).resolve().parent
REPO = LLM_TESTS.parents[3]
SOURCE_ROOTS = (REPO / "apps/api/src", REPO / "apps/workers/src")
# The only files that may import the provider SDK or its HTTP library.
ALLOWED = {
    "apps/api/src/aibos_api/modules/llm/_claude.py",
    "apps/api/src/aibos_api/modules/llm/recording.py",
}
FORBIDDEN_ROOTS = {"anthropic", "httpx2", "httpcore2"}


def provider_imports(root: Path, repo: Path) -> list[str]:
    """`path: module` for every import of a provider library under `root`."""
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            for name in names:
                if name.split(".")[0] in FORBIDDEN_ROOTS:
                    found.append(f"{path.relative_to(repo).as_posix()}: {name}")
    return found


def test_only_the_adapter_files_import_the_provider_sdk_or_httpx2() -> None:
    for root in SOURCE_ROOTS:
        assert root.is_dir(), root
    offenders = [
        line
        for root in SOURCE_ROOTS
        for line in provider_imports(root, REPO)
        if line.split(":")[0] not in ALLOWED
    ]
    assert offenders == []
    # the allowed files really do import it, so the check is not vacuous
    assert {
        line.split(":")[0]
        for root in SOURCE_ROOTS
        for line in provider_imports(root, REPO)
    } == ALLOWED


@pytest.mark.parametrize(
    "planted",
    [
        "import anthropic\n",
        "from anthropic import AsyncAnthropic\n",
        "import httpx2 as h\n",
        "from httpx2 import Client\n",
        "import anthropic.types\n",
    ],
)
def test_the_import_scan_finds_a_planted_import(tmp_path: Path, planted: str) -> None:
    (tmp_path / "sneaky.py").write_text(planted, encoding="utf-8")
    (tmp_path / "fine.py").write_text("import json\nimport httpx\n", encoding="utf-8")
    assert [line.split(": ")[0] for line in provider_imports(tmp_path, tmp_path)] == [
        "sneaky.py"
    ]


def test_the_request_model_still_has_no_sampling_or_tool_choice_field() -> None:
    assert not {"temperature", "top_p", "top_k", "tool_choice"} & set(
        LLMRequest.model_fields
    )


# --- AC 13: the cassette secret scan -------------------------------------------------

SECRET_PATTERNS = (
    re.compile(r"x-api-key", re.IGNORECASE),
    re.compile(r"authorization", re.IGNORECASE),
    re.compile(r"sk-ant-"),
    re.compile(r"\bBearer\s", re.IGNORECASE),  # a bare auth value, any header name
)


def data_files(root: Path) -> list[Path]:
    """Every file under `root` that is not Python source or bytecode: a cassette in any
    format (.json, .yaml, .jsonl, ...) or any data file next to the tests."""
    return sorted(
        path
        for path in root.rglob("*")
        if path.is_file()
        and path.suffix not in (".py", ".pyc")
        and "__pycache__" not in path.parts
    )


def secret_findings(root: Path) -> list[str]:
    findings: list[str] = []
    for path in data_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        findings += [
            f"{path.name}: {pattern.pattern}"
            for pattern in SECRET_PATTERNS
            if pattern.search(text)
        ]
    return findings


def test_committed_cassettes_hold_no_key_and_no_auth_header() -> None:
    cassettes = sorted((LLM_TESTS / "cassettes").glob("*.json"))
    assert cassettes, (
        "no cassettes: the replay stage must not pass with nothing to replay"
    )
    assert secret_findings(LLM_TESTS) == []  # every data file under tests/llm
    for path in cassettes:
        document = json.loads(path.read_text(encoding="utf-8"))
        # a stand-in is for the days before the recording session, never to be shipped
        assert document["source"] == "recorded", path.name
        for entry in document["entries"]:
            assert "headers" not in entry["request"]


@pytest.mark.parametrize(
    "planted",
    [
        '{"x-api-key": "k"}',
        '{"X-API-KEY": "k"}',
        '{"Authorization": "Bearer k"}',
        '{"authorization": "k"}',
        '{"text": "sk-ant-api03-abcdef"}',
        '{"value": "Bearer abc123"}',
    ],
)
def test_the_secret_scan_catches_each_planted_secret(
    tmp_path: Path, planted: str
) -> None:
    (tmp_path / "clean.json").write_text('{"entries": []}', encoding="utf-8")
    (tmp_path / "dirty.json").write_text(planted, encoding="utf-8")
    findings = secret_findings(tmp_path)
    assert findings and all(f.startswith("dirty.json") for f in findings)


@pytest.mark.parametrize("name", ["case.yaml", "case.yml", "case.jsonl", "notes.txt"])
def test_the_secret_scan_reads_every_data_file_not_only_json(
    tmp_path: Path, name: str
) -> None:
    (tmp_path / "cassettes").mkdir()
    (tmp_path / "cassettes" / name).write_text("x-api-key: k\n", encoding="utf-8")
    (tmp_path / "helper.py").write_text(
        "# sk-ant- is fine in source\n", encoding="utf-8"
    )
    assert secret_findings(tmp_path) == [f"{name}: x-api-key"]
