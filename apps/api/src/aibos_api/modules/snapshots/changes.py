"""What a draft changes from the live version (T307): a pure diff of two documents.

Neither side is typed: each is the document as JSON, so a version-1 document can be
compared with one of a later schema that has more sections, and a section this file has
never heard of is still compared. The rules are the same everywhere:

- a list of entries is matched by its weekday (`day`), its date (`date`) or else its
  `id`, so a day deleted and typed in again is one change. An entry only in the draft is
  `added`, only in the live one `removed`; in both, each field that differs is one
  `changed` row with its value before and after;
- an added or removed entry has one row per field it states (no source); no row is ever
  about an id;
- a one-row section (`location`, `preferences`) or the business facts is compared
  field by field; a section that appears or disappears is all its fields added or
  removed;
- a nested value is flattened to a dotted field (`price.amount`); a list of words is
  one text, joined with a comma; every value is shown as text (`true`, `180.00`).

`item` names the entry for a person (its name, question, topic, weekday or date) and is
None for a one-row section. Nothing here reads the database; the values are Brain text
the caller shows only to a member of the business.
"""

from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict

_KEYS = ("day", "date", "id")
_NAMES = ("name", "question", "topic", "day", "date")
# Fields that tell a person nothing: an id never (a day deleted and typed in again has
# another one), a source only when the whole entry is added or removed.
_QUIET = {"source"}


class ChangeKind(StrEnum):
    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"


class Change(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ChangeKind
    section: str
    item: str | None
    field: str
    before: str | None
    after: str | None


class Changes(BaseModel):
    """`rows` in the document's section order, entries in the draft's order; empty when
    nothing differs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rows: list[Change]


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ", ".join(str(_text(v)) for v in value if v is not None) or None
    return str(value)


def _flat(value: Mapping[str, Any], prefix: str = "") -> dict[str, str | None]:
    found: dict[str, str | None] = {}
    for name, inner in value.items():
        path = f"{prefix}{name}"
        if isinstance(inner, Mapping):
            found.update(_flat(inner, f"{path}."))
        else:
            found[path] = _text(inner)
    return found


def _item(entry: Mapping[str, Any]) -> str | None:
    for name in _NAMES:
        if entry.get(name) is not None:
            return str(entry[name])
    return None


def _key(entry: Mapping[str, Any]) -> str:
    for name in _KEYS:
        if entry.get(name) is not None:
            return f"{name}:{entry[name]}"
    return "row:" + repr(sorted(_flat(entry).items()))


def _fields(
    kind: ChangeKind,
    section: str,
    item: str | None,
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
    *,
    quiet: bool,
) -> list[Change]:
    """One row per field that differs (a changed entry) or that is stated (an added or
    a removed one)."""
    was, now = _flat(before or {}), _flat(after or {})
    rows: list[Change] = []
    for name in [*was, *(n for n in now if n not in was)]:
        if name == "id" or (quiet and name in _QUIET):
            continue
        old, new = was.get(name), now.get(name)
        if old == new:
            continue
        rows.append(
            Change(
                kind=kind, section=section, item=item, field=name, before=old, after=new
            )
        )
    return rows


def _entries(section: str, before: list[Any], after: list[Any]) -> list[Change]:
    old = {_key(e): e for e in before if isinstance(e, Mapping)}
    new = {_key(e): e for e in after if isinstance(e, Mapping)}
    rows: list[Change] = []
    for key, entry in new.items():
        if key not in old:
            rows += _fields(
                ChangeKind.ADDED, section, _item(entry), None, entry, quiet=True
            )
        else:
            rows += _fields(
                ChangeKind.CHANGED, section, _item(entry), old[key], entry, quiet=False
            )
    for key, entry in old.items():
        if key not in new:
            rows += _fields(
                ChangeKind.REMOVED, section, _item(entry), entry, None, quiet=True
            )
    return rows


def _entries_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(e, Mapping) for e in value)


def _section(name: str, before: Any, after: Any) -> list[Change]:
    shown = after if after is not None else before
    if isinstance(shown, list):
        return _entries(name, before or [], after or [])
    if isinstance(shown, Mapping):
        if all(_entries_list(v) for v in shown.values()):
            # `hours`: a section of lists. Its lists are compared by their own names.
            keys = [
                *(before or {}),
                *(k for k in (after or {}) if k not in (before or {})),
            ]
            return [
                row
                for key in keys
                for row in _section(
                    f"{name}.{key}", (before or {}).get(key), (after or {}).get(key)
                )
            ]
        kind = (
            ChangeKind.ADDED
            if before is None
            else ChangeKind.REMOVED
            if after is None
            else ChangeKind.CHANGED
        )
        return _fields(
            kind, name, None, before, after, quiet=kind != ChangeKind.CHANGED
        )
    return []


def diff_documents(
    live: Mapping[str, Any] | None, draft: Mapping[str, Any]
) -> Changes | None:
    """None before the first publish (`live` is None): there is nothing to compare."""
    if live is None:
        return None
    names = [*draft, *(n for n in live if n not in draft)]
    rows = [
        row
        for name in names
        if name != "schema_version"
        for row in _section(name, live.get(name), draft.get(name))
    ]
    return Changes(rows=rows)
