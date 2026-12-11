"""Place names shown as "English (local)", e.g. "Dubai (دبي)" or "Karachi (کراچی)".

English always comes first and is never missing: name:en, then int_name, then a Latin name, then a
transliteration of the local name (Unidecode). The local name is added in brackets only when it is
written in another script (Arabic, Urdu, Cyrillic, Chinese, Devanagari...) and differs from English.
"""

import re

try:  # optional: turns "دبي" into "dby" when OpenStreetMap has no English name at all
    from unidecode import unidecode as _unidecode
except ImportError:  # pragma: no cover - the app still works, only the last fallback is skipped
    _unidecode = None

_NON_LATIN = re.compile(r"[^\u0000-ɏḀ-ỿ -⁯]")
_ASCII_WORD = re.compile(r"[A-Za-z]")


def is_latin(text: str) -> bool:
    """True when text uses Latin letters only (English names, with accents allowed)."""
    return not _NON_LATIN.search(text)


def transliterate(text: str) -> str:
    """Latin spelling of a non-Latin name, or "" when it cannot be made readable."""
    if not _unidecode:
        return ""
    value = " ".join(_unidecode(text).split())
    if not _ASCII_WORD.search(value):
        return ""
    return value[:1].upper() + value[1:]


def bilingual(english: str, local: str) -> str:
    """ "English (local)" when local is non-Latin and different; otherwise just the English name."""
    english, local = english.strip(), local.strip()
    if not english:
        english = local if is_latin(local) else transliterate(local)
    if not english:
        return local
    if local and not is_latin(local) and local.casefold() not in english.casefold():
        return f"{english} ({local})"
    return english


def english_from_tags(tags: dict) -> str:
    """English name from OpenStreetMap tags; transliterated when no English name is mapped."""
    for key in ("name:en", "int_name", "name"):
        value = str(tags.get(key) or "").strip()
        if value and is_latin(value):
            return value
    return transliterate(str(tags.get("name") or ""))


def label_from_tags(tags: dict) -> str:
    """ "English (local)" from OpenStreetMap tags, or "" when the feature has no name."""
    return bilingual(english_from_tags(tags), str(tags.get("name") or ""))
