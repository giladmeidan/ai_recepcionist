"""The v2 setup engine has no salon words (T233, design §5.3 item 3, criterion 16).

The engine files of the v2 turn hold no requirement id, no `EntryKind` value and no
vertical word in a string or a name: the vertical reaches them only through the
template (`brain/catalog.py`), so a second vertical is added by data and domain code and
never by changing the orchestration. The check parses each file with `ast` and reads the
string constants that are not docstrings and the names `EntryKind.<X>`; comments and
docstrings may explain. A planted failure proves the checker can fail.

The files are those of the v2 turn as they exist; each later step that adds one
(`onboarding/agent.py`, `reply.py`, `confirm.py` ...) is checked from its first
commit. `prompts.py` also holds v1's text, so of it only the v2 constants and the v2
functions that build the prompts are read (T340): a listed name that is gone, or a
listed function that uses a function of the file that is not read, is a finding."""

import ast
import json
import re
from pathlib import Path

from aibos_api.modules.brain.catalog import TEMPLATE_PATH
from aibos_api.modules.brain.models import EntryKind

SRC = Path(__file__).resolve().parents[1] / "src/aibos_api/modules"
# The v2 functions of `prompts.py`: the request builders and what they call.
V2_FUNCTIONS = (
    "extract_request_v2",
    "reply_request",
    "panel_note",
    "extract_rules_v9",
    "reply_rules_v2",
    "part_mark",
    "_noun",
)
# What those call that v1 calls too: not read (`render_brain` names the entry kinds).
SHARED_WITH_V1 = ("_block", "escape", "render_brain")
# The v2 engine files, and for a file that also holds v1 text the names of the
# module-level constants and functions that are v2's (those of `prompts.py`).
ENGINE_FILES: dict[str, tuple[str, ...] | None] = {
    "onboarding/agent.py": None,
    "onboarding/reply.py": None,
    "onboarding/confirm.py": None,
    "onboarding/context.py": None,
    "onboarding/prompts.py": (
        "DATA_RULE_V2",
        "EXTRACT_RULES_V9",
        "REPLY_RULES_V3",
        "REPLY_RULES_V4",
        "REPLY_RULES_V5",
        *V2_FUNCTIONS,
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
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            first = node.body[0] if node.body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                found.add(id(first.value))
    return found


def _top_level(tree: ast.Module) -> list[tuple[str, ast.stmt]]:
    """The module's functions and assigned names, each with its statement."""
    named: list[tuple[str, ast.stmt]] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            named.append((node.name, node))
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            named += [(t.id, node) for t in targets if isinstance(t, ast.Name)]
    return named


def findings(source: str, only: tuple[str, ...] | None = None) -> list[str]:
    """What in the source is forbidden: a requirement id in a string, a string that is
    an `EntryKind` value, the name `EntryKind.<X>`, a vertical word in a string. One
    finding for each place. `only`: the names of the module-level constants and
    functions to read (the rest of the file is v1's); also found: a name of `only` that
    the file does not have, and a function of the file that a read one uses and that is
    neither read nor `SHARED_WITH_V1`. A constant of the file that a read function uses
    is read too."""
    tree = ast.parse(source)
    scope: list[ast.AST] = [tree]
    out: list[str] = []
    if only is not None:
        named = _top_level(tree)
        scope = [node for name, node in named if name in only]
        out += [f'"{n}" is not in the file' for n in only if n not in dict(named)]
        constants = {
            n for n, node in named if isinstance(node, ast.Assign | ast.AnnAssign)
        }
        used = {
            node.id
            for root in scope
            for node in ast.walk(root)
            if isinstance(node, ast.Name)
        }
        unread = (
            (used & (set(dict(named)) - constants)) - set(only) - set(SHARED_WITH_V1)
        )
        out += [f'"{n}" is used but not read' for n in sorted(unread)]
        # A constant that a read function uses is read with it, listed or not.
        extra = (used & constants) - set(only)
        scope += [node for name, node in named if name in extra]
    skip = _docstrings(tree)
    ids = requirement_ids()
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


PLANTED_BUILDERS = '''
def _noun(catalog):
    return "a salon"
def panel_note(rid):
    return f"; the salon panel of {rid}"
def reply_request(catalog):
    """A docstring may say salon."""  # a comment may too: salon
    return escape(_noun(catalog)) + panel_note("x") + "for the salon"
def ask_request(catalog):
    return "salon"
'''


def test_a_salon_word_in_a_listed_function_is_found_and_v1s_is_not() -> None:
    only = ("reply_request", "panel_note", "_noun")
    found = findings(PLANTED_BUILDERS, only)
    assert sorted(found) == [
        f'vertical word "salon" (line {line})' for line in (3, 5, 8)
    ], found  # `ask_request` (line 10) is v1's: not listed, not called, not read


def test_a_listed_name_that_is_gone_or_a_call_of_an_unread_function_is_found() -> None:
    source = (
        "def build():\n    return helper() + escape('x')\ndef helper():\n    pass\n"
    )
    assert findings(source, only=("build",)) == ['"helper" is used but not read']
    assert findings(source, only=("build", "helper")) == []
    assert findings(source, only=("build", "helper", "gone")) == [
        '"gone" is not in the file'
    ]


def test_a_constant_and_an_async_helper_of_a_read_function_are_not_missed() -> None:
    source = (
        "HINT = 'for the salon'\nV1 = 'salon'\n"
        "async def helper():\n    pass\n"
        "def build():\n    return HINT, helper()\n"
    )
    assert findings(source, only=("build",)) == [
        '"helper" is used but not read',
        'vertical word "salon" (line 1)',
    ]


def test_the_v2_engine_files_have_no_salon_words() -> None:
    for name, only in ENGINE_FILES.items():
        path = SRC / name
        if not path.exists():  # not written yet: a later step adds it and is checked
            continue
        assert findings(path.read_text(encoding="utf-8"), only) == [], name


def test_the_v2_prompt_constants_are_the_ones_the_check_reads() -> None:
    """The constants listed here are exactly `prompts.V2_CONSTANTS` (a new v2 prompt
    constant is added to both, or the check would not read it)."""
    from aibos_api.modules.onboarding.prompts import V2_CONSTANTS

    names = ENGINE_FILES["onboarding/prompts.py"] or ()
    assert set(names) - set(V2_FUNCTIONS) == set(V2_CONSTANTS)
