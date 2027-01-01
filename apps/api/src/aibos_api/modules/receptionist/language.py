"""The language of a reply, decided by code from the customer's own letters (T105 F2).

A model told "answer in the language of the last message" still answered an English
customer in Hebrew when everything around the message (the chat, the greeting, the
salon's data) was Hebrew. So code decides, and the prompt only says which language:
`<reply_language>English</reply_language>`, in the last user message beside the clock,
never in the system text (the cached prefix and the earlier messages stay the same).

The rules, in this order:

1. The latest customer message of the chat that has a letter decides. A phone number, an
   emoji or a lone "?" has none, so the search goes back to an earlier message. So does
   a line code put in the log in place of a message (`NOT_THEIRS`: a voice note, T386):
   it is English, and the customer wrote none of it.
2. Any Hebrew letter makes it Hebrew: Hebrew with English words in it is Hebrew.
3. Otherwise, the first language of the salon (its `languages`, Hebrew first) whose
   script is among the letters of that message. A salon with `he, en, fr` answers Latin
   letters in English, one with `he, fr, en` in French.
4. Anything else (a script the salon has no language for, a code we know no script
   for, no letters at all) is Hebrew.

The customer cannot fake the tag: it is written by code from letters, and the customer's
text goes into the prompt with `<` escaped, so it cannot hold a tag of its own.
"""

import re
import unicodedata
from collections.abc import Sequence

HEBREW = "he"

# The allowed language codes are any two lowercase letters (`brain.models.Language`);
# these are the ones we know a script and a name for. Another code is never matched.
SCRIPT_AND_NAME: dict[str, tuple[str, str]] = {
    "he": ("HEBREW", "Hebrew"),
    "en": ("LATIN", "English"),
    "ar": ("ARABIC", "Arabic"),
    "ru": ("CYRILLIC", "Russian"),
    "uk": ("CYRILLIC", "Ukrainian"),
    "fr": ("LATIN", "French"),
    "es": ("LATIN", "Spanish"),
    "de": ("LATIN", "German"),
    "it": ("LATIN", "Italian"),
    "pt": ("LATIN", "Portuguese"),
}
# The markers of `whatsapp_texts` ("[The customer sent a message that is not text.]").
NOT_THEIRS = re.compile(r"\[The customer[^\[\]]*\]")
_SCRIPTS = frozenset(script for script, _ in SCRIPT_AND_NAME.values())


def scripts_of(text: str) -> set[str]:
    """The scripts of the letters in `text` (only the four we serve; digits, marks,
    emoji and punctuation are not letters)."""
    found: set[str] = set()
    for char in text:
        if not char.isalpha():
            continue
        script = unicodedata.name(char, "").split(" ", 1)[0]
        if script in _SCRIPTS:
            found.add(script)
        else:
            found.add("OTHER")
    return found


def reply_language(customer_texts: Sequence[str], allowed: Sequence[str]) -> str:
    """The English name of the language to reply in. `customer_texts` are the customer's
    messages of the chat, oldest first, the one being answered last."""
    for text in reversed(customer_texts):
        scripts = scripts_of(NOT_THEIRS.sub(" ", text))
        if not scripts:
            continue  # no letters in this one: go back
        if "HEBREW" in scripts:
            return SCRIPT_AND_NAME[HEBREW][1]
        for code in allowed:
            known = SCRIPT_AND_NAME.get(code)
            if known is not None and known[0] in scripts:
                return known[1]
        break  # the latest message with letters is in a language the salon lacks
    return SCRIPT_AND_NAME[HEBREW][1]


def reply_language_block(name: str) -> str:
    """Our own line for the last user message, beside `<current_time>`."""
    return f"<reply_language>{name}</reply_language>"
