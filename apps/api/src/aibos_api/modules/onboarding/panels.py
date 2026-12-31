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

from aibos_api.core.quotes import normal
from aibos_api.modules.brain.catalog import MAX_EXTRAS, Requirement
from aibos_api.modules.onboarding.prompts import MalformedPanel, PanelOut
from aibos_api.modules.onboarding.said import claims_a_record

MIN_OPTION_CHARS = 1
MAX_OPTION_CHARS = 24

NO_PANEL = "no_panel"
WRONG_KIND = "wrong_kind"
EXTRAS_NOT_ALLOWED = "extras_not_allowed"
OPTION_DROPPED = "option_dropped"
MALFORMED = "malformed"

# Hebrew letters, spaces and the marks a name uses (geresh, gershayim, the ASCII quotes
# and hyphen, maqaf). So no digit at all, no URL, e-mail, markup or Latin letter.
_ALLOWED = re.compile(r"[א-ת׳״ '\"\-־]+")
_HEBREW_LETTER = re.compile(r"[א-ת]")
_KIND_BREAK = re.compile(r"[\s\-]+")
_WORD_BREAK = re.compile(r"[ \-־]+")
_MARKS = re.compile("[׳״'\"]")

# A name is a name, not a term: two words at most ("העברה בנקאית", "פיי בוקס"), and
# none of the words of a condition, an amount or a refund. The cap does most of the
# work; this list is the short tail of what one word can still say.
MAX_WORDS = 2
_STOP_WORDS = (
    "בלבד",
    "רק",
    "עד",
    "בלי",
    "ללא",
    "לא",
    "אין",
    "יש",
    "מראש",
    "עמלה",
    "עמלות",
    "החזר",
    "החזרים",
    "להחזיר",
    "תשלום",
    "תשלומים",
    "קבוע",
    "קבועות",
    "קבועים",
    "לקוחות",
    "לקוחה",
    "הנחה",
    "הנחות",
    "חובה",
    "מעל",
    "מתחת",
    "לפחות",
    "מקסימום",
    "מינימום",
    "פחות",
    "יותר",
    "של",
    "חינם",
    "אם",
    "כל",
    "חצי",
    "אחוז",
    "אחוזים",
    "שקל",
    "שקלים",
)
_STOP = re.compile(r"[ושכלבמה]{0,2}(?:" + "|".join(_STOP_WORDS) + ")")

# An option is never an action: the forms of these roots are refused as whole words, so
# an option never reads as "publish", "approve" or "delete". "אשראי" is not one of them.
# A root is its radicals with a vav or yod allowed between any two (פירסום, בוטל,
# מאושר, שולח, הופעל), in either spelling of a final letter, behind up to four prefix
# letters (ו ש כ ל ב ה מ ת י נ א: "ושיפרסם", "מבוטל", "הו", "מו") and before the
# endings a verb or a noun takes. Geresh, gershayim and quotes are taken out first
# (פר׳סם, "פרסם").
_FINAL_FORM = {
    c: f"[{a}{b}]" for a, b in ("מם", "נן", "צץ", "פף", "כך") for c in (a, b)
}
_ROOTS = (
    "פרסם",
    "אשר",
    "מחק",
    "בטל",
    "שלח",
    "דלג",
    "סמן",
    "עדכן",
    "שמר",
    "וסף",  # הוסף, תוסיף, להוסיף, הוספה
    "פעל",
    "לחצ",
    "כפתר",
)


def _root(radicals: str) -> str:
    return "[וי]{0,2}".join(_FINAL_FORM.get(c, c) for c in radicals)


_ACTION = re.compile(
    "[ושכלבהמתינא]{0,4}(?:"
    + "|".join(_root(r) for r in _ROOTS)
    + ")(?:ים|ות|נה|תי|נו|תם|תן|ו|י|ה|ת|ך)?"
)


def words_of(text: str) -> list[str]:
    return [w for w in _WORD_BREAK.split(_MARKS.sub("", text)) if w]


def has_action_word(text: str) -> bool:
    return any(_ACTION.fullmatch(word) for word in words_of(text))


def has_a_term(text: str) -> bool:
    """More than two words, or a word of a condition, an amount or a refund."""
    words = words_of(text)
    return len(words) > MAX_WORDS or any(_STOP.fullmatch(w) for w in words)


def clean_option(text: str) -> str | None:
    """The option as it would be kept (normalised), or None when it fails P7: 1 to 24
    characters of Hebrew letters, spaces and geresh, gershayim, quotes, hyphen or maqaf
    only; two words at most and none of a condition; no action word; nothing the
    interview's own check reads as a claim that something was recorded or done."""
    plain = normal(text)
    if not MIN_OPTION_CHARS <= len(plain) <= MAX_OPTION_CHARS:
        return None
    if _ALLOWED.fullmatch(plain) is None or _HEBREW_LETTER.search(plain) is None:
        return None
    if has_action_word(plain) or has_a_term(plain) or claims_a_record(plain):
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
    asked is no drop. Otherwise, panel-level first: its shape was wrong (`malformed`;
    the question stays), the requirement has none (`no_panel`), it is another kind
    (`wrong_kind`, case, space and hyphen do not matter), or extras
    were added where the catalog does not allow them (`extras_not_allowed`): the panel
    goes. Then each extra alone: the first `MAX_EXTRAS` that pass are kept, in order,
    without repeats; any other is left out and the code is `option_dropped`."""
    if out is None:
        return Checked(None)
    if isinstance(out, MalformedPanel):
        return Checked(None, MALFORMED)
    spec = None if requirement is None else requirement.panel
    if spec is None:
        return Checked(None, NO_PANEL)
    if _KIND_BREAK.sub("_", out.kind.strip().casefold()) != spec.kind.value:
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
