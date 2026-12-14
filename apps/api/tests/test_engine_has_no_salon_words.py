"""The v2 setup engine has no salon words (T233, design §5.3 item 3, criterion 16).

The engine files of the v2 turn hold no requirement id, no `EntryKind` value and no
vertical word in a string or a name: the vertical reaches them only through the
template (`brain/catalog.py`), so a second vertical is added by data and domain code and
never by changing the orchestration. The check parses each file with `ast` and reads the
string constants that are not docstrings and the names `EntryKind.<X>`; comments and
docstrings may explain. A planted failure proves the checker can fail.

The files are those of the v2 turn as they exist; each later step that adds one
(`onboarding/agent.py`, `reply.py`, `confirm.py` ...) is checked from its first
commit."""

import ast
import json
import re
from pathlib import Path

from aibos_api.modules.brain.catalog import TEMPLATE_PATH
from aibos_api.modules.brain.models import EntryKind

SRC = Path(__file__).resolve().parents[1] / "src/aibos_api/modules"
# The v2 engine files, and for a file that also holds v1 text the names of the
# module-level constants that are v2's (the v2 prompt constants of `prompts.py`).
ENGINE_FILES: dict[str, tuple[str, ...] | None] = {
    "onboarding/agent.py": None,
    "onboarding/reply.py": None,
    "onboarding/confirm.py": None,
    "onboarding/context.py": None,
    "onboarding/prompts.py": (
        "DATA_RULE_V2",
        "EXTRACT_RULES_V8",
        "REPLY_RULES_V3",
        "REPLY_RULES_V4",
        "REPLY_RULES_V5",
    ),
}
VERTICAL_WORDS = (
    "salon",
    "hair",
    "beauty",
    "haircut",
    "barber",
    "סלון",
    "מספרה",
    "תספורת",
    "פן",
    "צבע",
    "החלקה",
)
_KIND_NAMES = {kind.name for kind in EntryKind}
_KIND_VALUES = {kind.value for kind in EntryKind}


def requirement_ids() -> set[str]:
    data = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    return {r["id"] for r in data["requirements"]}


def _vertical_word(text: str) -> str | None:
    for word in VERTICAL_WORDS:
        letters = "א-ת" if re.search("[א-ת]", word) else "A-Za-z"
        if re.search(
            rf"(?<![{letters}]){re.escape(word)}(?![{letters}])", text, re.IGNORECASE
        ):
            return word
    return None


def _docstrings(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef):
            first = node.body[0] if node.body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                found.add(id(first.value))
    return found


def findings(source: str, only: tuple[str, ...] | None = None) -> list[str]:
    """What in the source is forbidden: a requirement id in a string, a string that is
    an `EntryKind` value, the name `EntryKind.<X>`, a vertical word in a string. One
    finding for each place. `only`: the names of the module-level constants to read (the
    rest of the file is v1's)."""
    tree = ast.parse(source)
    scope: list[ast.AST] = [tree]
    if only is not None:
        scope = [
            node
            for node in tree.body
            if isinstance(node, ast.Assign | ast.AnnAssign)
            and any(
                isinstance(t, ast.Name) and t.id in only
                for t in (
                    node.targets if isinstance(node, ast.Assign) else [node.target]
                )
            )
        ]
    skip = _docstrings(tree)
    ids = requirement_ids()
    out: list[str] = []
    for root in scope:
        for node in ast.walk(root):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "EntryKind"
                and node.attr in _KIND_NAMES
            ):
                out.append(f"EntryKind.{node.attr} (line {node.lineno})")
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in skip
            ):
                text = node.value
                hit = next((i for i in ids if i in text), None)
                if hit is not None:
                    out.append(f'requirement id "{hit}" (line {node.lineno})')
                elif text.strip() in _KIND_VALUES:
                    out.append(f'entry kind "{text.strip()}" (line {node.lineno})')
                else:
                    word = _vertical_word(text)
                    if word is not None:
                        out.append(f'vertical word "{word}" (line {node.lineno})')
    return out


PLANTED = """
def f():
    rid = "hours.friday"
    kind = EntryKind.SERVICE
    noun = "salon"
    return rid, kind, noun
"""
CLEAN = '''
"""A docstring may say salon, hours.friday and EntryKind.SERVICE."""
# a comment may too: salon
def f(catalog):
    return catalog.topic_of("units.count"), "fee", f"about {catalog.noun}"
'''


def test_the_checker_finds_each_kind_of_salon_word_and_nothing_in_a_clean_file() -> (
    None
):
    planted = findings(PLANTED)
    assert len(planted) == 3, planted
    assert any("hours.friday" in p for p in planted)
    assert any("EntryKind.SERVICE" in p for p in planted)
    assert any('"salon"' in p for p in planted)
    assert findings(CLEAN) == []


def test_an_entry_kind_value_and_a_hebrew_vertical_word_are_found() -> None:
    assert len(findings('x = "service"\ny = "הלקוחה רוצה פן"')) == 2
    assert findings('x = "פנים"') == []  # a word that only contains one is not it


def test_a_constant_name_limits_the_check_to_the_v2_constants() -> None:
    source = 'V1 = "salon"\nV2 = "a business"\n'
    assert findings(source) != []
    assert findings(source, only=("V2",)) == []


def test_the_v2_engine_files_have_no_salon_words() -> None:
    for name, only in ENGINE_FILES.items():
        path = SRC / name
        if not path.exists():  # not written yet: a later step adds it and is checked
            continue
        assert findings(path.read_text(encoding="utf-8"), only) == [], name


def test_the_v2_prompt_constants_are_the_ones_the_check_reads() -> None:
    """The names listed here are exactly `prompts.V2_CONSTANTS` (a new v2 prompt
    constant is added to both, or the check would not read it)."""
    from aibos_api.modules.onboarding.prompts import V2_CONSTANTS

    names = ENGINE_FILES["onboarding/prompts.py"] or ()
    assert set(names) == set(V2_CONSTANTS)
    tree = ast.parse((SRC / "onboarding/prompts.py").read_text(encoding="utf-8"))
    assigned = {
        t.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        for t in node.targets
        if isinstance(t, ast.Name)
    }
    assert set(names) <= assigned  # a misspelt name would check nothing
