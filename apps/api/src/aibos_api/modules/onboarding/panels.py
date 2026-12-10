"""What the model may put in an answer panel, and what code keeps of it (T225 P7, P8,
`docs/plan/setup-ux-plan.md` 5.2).

A panel is a faster way to type: buttons or fields the owner taps or fills, sent as one
plain sentence through today's path. THE MODEL NEVER WRITES A POLICY TERM. The catalog
holds the kinds, the options and their labels; the model may only turn the panel on for
the requirement it asks and, for a `multi` that allows it, add at most three short
names of ways to pay. Those names are checked here, by code, and one that fails is
dropped alone; a panel the catalog does not allow is dropped whole. The question stays
either way.

Pure: no database, no model, no clock. The reason a panel or an option did not survive
is a short code (`panel_dropped` on the reply row), never the model's text.
"""

import re
from dataclasses import dataclass

from aibos_api.modules.brain.catalog import MAX_EXTRAS, Requirement
from aibos_api.modules.onboarding.prompts import PanelOut
from aibos_api.modules.onboarding.said import claims_a_record, normal

MIN_OPTION_CHARS = 1
MAX_OPTION_CHARS = 24

NO_PANEL = "no_panel"
WRONG_KIND = "wrong_kind"
EXTRAS_NOT_ALLOWED = "extras_not_allowed"
OPTION_DROPPED = "option_dropped"

# Hebrew letters, spaces and the marks a name uses (geresh, gershayim, the ASCII quotes
# and hyphen, maqaf). So no digit at all, no URL, e-mail, markup or Latin letter.
_ALLOWED = re.compile(r"[א-ת׳״ '\"\-־]+")
_HEBREW_LETTER = re.compile(r"[א-ת]")
_WORDS = re.compile(r"[ \-־]+")

# An option is never an action: the forms of these words (a leading ו, ש or כש allowed,
# and the verb's prefixes and endings) are refused as whole words, so an option never
# reads as "publish", "approve" or "delete". "אשראי" is not one of them. A stem is also
# written without its final letter (פרסמ, עדכנ, סמנ) for the forms that add an ending.
_STEMS = (
    "פרסם",
    "פרסמ",
    "פרסום",
    "אשר",
    "אישר",
    "אישור",
    "מחק",
    "מחוק",
    "מחיק",
    "בטל",
    "ביטול",
    "שלח",
    "שלוח",
    "שליח",
    "דלג",
    "דילוג",
    "סמן",
    "סמנ",
    "סימון",
    "עדכן",
    "עדכנ",
    "עדכון",
    "שמור",
    "שמר",
    "שמיר",
    "וסף",
    "וסיף",
    "וספ",
    "פעל",
    "פעיל",
    "לחץ",
    "לחצ",
    "לחוץ",
    "לחיצ",
)
_ACTION = re.compile(
    r"(?:ו?(?:כש|ש)?[הלתינאמ]{0,2}(?:"
    + "|".join(_STEMS)
    + r")(?:ו|י|נה|ים|ות|ה|ת|תי|נו|תם|תן)?"
    + r"|[ושכלבה]{0,3}כפתור(?:ים|ות)?)"
)


def has_action_word(text: str) -> bool:
    return any(_ACTION.fullmatch(word) for word in _WORDS.split(text))


def clean_option(text: str) -> str | None:
    """The option as it would be kept (normalised), or None when it fails P7: 1 to 24
    characters of Hebrew letters, spaces and geresh, gershayim, quotes, hyphen or maqaf
    only; no action word; nothing the interview's own check reads as a claim that
    something was recorded or done."""
    plain = normal(text)
    if not MIN_OPTION_CHARS <= len(plain) <= MAX_OPTION_CHARS:
        return None
    if _ALLOWED.fullmatch(plain) is None or _HEBREW_LETTER.search(plain) is None:
        return None
    if has_action_word(plain) or claims_a_record(plain):
        return None
    return plain


@dataclass(frozen=True)
class Checked:
    """`panel`: what stays, or None. `code`: why something did not stay, or None.
    `dropped`: how many extra options were left out (a log line's count)."""

    panel: PanelOut | None
    code: str | None = None
    dropped: int = 0


def check(out: PanelOut | None, requirement: Requirement | None) -> Checked:
    """The panel the model asked for, against the requirement it asks about. No panel
    asked is no drop. Otherwise, panel-level first: the requirement has none
    (`no_panel`), it is another kind (`wrong_kind`, case does not matter), or extras
    were added where the catalog does not allow them (`extras_not_allowed`): the panel
    goes. Then each extra alone: the first `MAX_EXTRAS` that pass are kept, in order,
    without repeats; any other is left out and the code is `option_dropped`."""
    if out is None:
        return Checked(None)
    spec = None if requirement is None else requirement.panel
    if spec is None:
        return Checked(None, NO_PANEL)
    if out.kind.strip().casefold() != spec.kind.value:
        return Checked(None, WRONG_KIND)
    if out.extra_options and not spec.extras:
        return Checked(None, EXTRAS_NOT_ALLOWED)
    kept: list[str] = []
    for option in out.extra_options:
        clean = clean_option(option)
        if clean is not None and clean not in kept and len(kept) < MAX_EXTRAS:
            kept.append(clean)
    dropped = len(out.extra_options) - len(kept)
    return Checked(
        PanelOut(kind=spec.kind.value, extra_options=kept),
        OPTION_DROPPED if dropped else None,
        dropped,
    )


def accept(
    out: PanelOut | None, requirement: Requirement | None
) -> tuple[PanelOut | None, str | None]:
    """`check` as the pair the turn stores: the accepted panel and the drop code."""
    checked = check(out, requirement)
    return checked.panel, checked.code
