"""stem — the door's own light stemmer for the read side.

No dependency and no language model: a handful of ordered German and English
suffixes, stripped once, over a casefolded and umlaut-folded word.  It is
deliberately coarse.  A stem that is too short costs a few extra hits, which
Owner sees and discards; a stem that is too careful loses a hit, which he never
sees.  Only `ask` uses it; `select --topic` keeps its strict substring search.
"""

from __future__ import annotations

import re

WORD = re.compile(r"[^\W_]+", re.UNICODE)

UMLAUTS = {
    "ä": "a", "ö": "o", "ü": "u", "ß": "ss",
    "á": "a", "à": "a", "â": "a", "é": "e", "è": "e", "ê": "e",
    "í": "i", "ì": "i", "î": "i", "ó": "o", "ò": "o", "ô": "o",
    "ú": "u", "ù": "u", "û": "u", "ñ": "n", "ç": "c",
}

MIN_STEM = 4
"""What must remain of a word: below this, nothing is stripped."""

# Ordered: the first suffix that fits and leaves MIN_STEM characters wins.
SUFFIXES = (
    "ierungen", "ierung", "itaeten", "itaten", "itaet", "itat",
    "heiten", "keiten", "lichen", "ischen", "ischer", "isches",
    "ungen", "heits", "keits", "liche", "ische", "ionen", "enden",
    "ismus", "ismen", "anzen", "enzen", "ances", "ences",
    "heit", "keit", "lich", "isch", "ungs", "tion", "ende",
    "isms", "ance", "ence",
    "ities", "ings", "ions", "ung", "ion", "ies", "ity", "ing", "ive", "iven", "ivem",
    "ism", "anz", "enz", "ant", "ent",
    "end", "ern", "est", "iv", "ed", "em", "en", "er", "es", "e", "s", "n",
)


def fold(text: str) -> str:
    """Casefolded, with umlauts and sharp s folded to their base letters."""
    folded = text.casefold()
    return "".join(UMLAUTS.get(char, char) for char in folded)


def stem(word: str) -> str:
    """The folded word with at most one known suffix stripped."""
    folded = fold(word)
    for suffix in SUFFIXES:
        if folded.endswith(suffix) and len(folded) - len(suffix) >= MIN_STEM:
            return folded[: -len(suffix)]
    return folded


def tokens(text: str) -> list[str]:
    """The words of a text, folded; a hyphenated compound also yields its parts.

    «Sicherheits-Sollwert» gives the compound and both parts, so that either
    side of it is found at a word start.
    """
    found: list[str] = []
    for raw in re.split(r"[\s/,;:.!?()\[\]{}«»\"'…]+", text):
        if not raw:
            continue
        parts = WORD.findall(raw)
        if not parts:
            continue
        joined = "".join(
            part if index == 0 else "-" + part for index, part in enumerate(parts)
        )
        if len(parts) > 1:
            found.append(fold(joined))
        found.extend(fold(part) for part in parts)
    return found


def leaf_tokens(text: str) -> list[str]:
    """The words of a query, folded, without the hyphenated compound itself.

    A query names parts: «Sicherheits-Sollwert» asks for «sicherheits» and
    «sollwert», and a statement wording them apart still answers.
    """
    return [fold(part) for part in WORD.findall(text)]


def forms(text: str) -> set[str]:
    """Every word of a text in both its folded and its stemmed shape."""
    out: set[str] = set()
    for token in tokens(text):
        out.add(token)
        out.add(stem(token))
    return out


def starts_a_word(query_token: str, haystack_forms: set[str]) -> bool:
    """The query's stem stands at the start of some haystack word."""
    needle = stem(query_token)
    return any(form.startswith(needle) for form in haystack_forms)


HEAD_MIN = 4
"""The shortest word looked for at the END of a longer word."""

FRONT_MIN = 3
"""What must stand before it: «Existenz» before «angst», not «ge» before «macht»."""


def ends_a_word(query_token: str, haystack_forms: set[str]) -> bool:
    """The query's stem is the head of a closed compound: «Angst» in «Existenzangst».

    German puts the head noun last, so a word asked for is often the end of a
    longer one.  A participle is not a compound: «macht» does not end «gemacht»,
    because two letters in front are a prefix and not a word.
    """
    needle = stem(query_token)
    if len(needle) < HEAD_MIN:
        return False
    return any(
        form.endswith(needle) and len(form) - len(needle) >= FRONT_MIN
        for form in haystack_forms
    )
