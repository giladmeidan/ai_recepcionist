"""How a Brain entry is written into a `proposals` row: its JSON form and its match key.

Shared by the files of this module that write the table (`owner`, `suggest`, `review`),
so it imports none of them and not `brain.writes`.
"""

import json
import unicodedata
from collections.abc import Mapping
from typing import Any

from aibos_api.modules.brain.models import Entry, EntryKind
from aibos_api.modules.brain.service import TABLES, entry_of

# The `proposals.match_key` check allows 600 characters.
MATCH_KEY_MAX = 600
# The fields that name an entry of the kind; the first that is given is the key. The two
# one-row kinds have none: the kind itself is their key.
KEY_FIELDS: dict[EntryKind, tuple[str, ...]] = {
    EntryKind.LOCATION: (),
    EntryKind.HOURS: ("weekday", "on_date"),
    EntryKind.SERVICE: ("name",),
    EntryKind.EMPLOYEE: ("name",),
    EntryKind.POLICY: ("topic",),
    EntryKind.FAQ: ("question",),
    EntryKind.PREFERENCES: (),
    EntryKind.CONFIGURATION: (),
}


def match_key(kind: EntryKind, fields: Mapping[str, Any]) -> str | None:
    """What names an entry, in the form two sources are compared by: one Unicode form,
    lower case, invisible marks removed, every run of spaces one space. `fields` is an
    entry or a suggestion in its JSON form. None when nothing is left to compare (a name
    stored before the text rules can be one invisible mark) or no key field is given.

    It says "the same words", not "a similar name" (T209), and it is never shown. Cut at
    the column's limit: lower case and the one Unicode form can make a text longer."""
    if not KEY_FIELDS[kind]:
        return kind.value
    value = next((fields[f] for f in KEY_FIELDS[kind] if fields.get(f) is not None), "")
    kept = "".join(c for c in str(value) if unicodedata.category(c) != "Cf")
    words = unicodedata.normalize("NFC", kept.casefold()).split()
    return " ".join(words)[:MATCH_KEY_MAX].rstrip() or None


def entry_json(entry: Entry) -> dict[str, Any]:
    """The whole entry, with its `source`, `updated_at` and (where it has one) `id`:
    what `before` and `after` hold."""
    return entry.model_dump(mode="json")


def entry_from(kind: EntryKind, stored: Any) -> Entry | None:
    """`before` or `after` read back, as a Brain row is read: with no text rules."""
    return None if stored is None else entry_of(TABLES[kind], stored)


def same_entry(now: Entry | None, left: Entry | None) -> bool:
    """The row is what a change left: its fields, its id and its source, whenever that
    was."""
    if now is None or left is None:
        return now is left
    hidden = {"updated_at"}
    return now.model_dump(exclude=hidden) == left.model_dump(exclude=hidden)


def json_text(value: Mapping[str, Any] | None) -> str | None:
    """For a `cast(:x as jsonb)` parameter; None is SQL NULL."""
    return None if value is None else json.dumps(value, ensure_ascii=False)
