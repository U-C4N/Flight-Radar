"""The 20 interface languages, in picker order (English first and the default)."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str      # "de"
    native: str    # "Deutsch"
    english: str   # "German"


LANGUAGES: tuple[Language, ...] = (
    Language("en", "English", "English"),
    Language("tr", "Türkçe", "Turkish"),
    Language("de", "Deutsch", "German"),
    Language("fr", "Français", "French"),
    Language("es", "Español", "Spanish"),
    Language("it", "Italiano", "Italian"),
    Language("pt", "Português", "Portuguese"),
    Language("nl", "Nederlands", "Dutch"),
    Language("pl", "Polski", "Polish"),
    Language("sv", "Svenska", "Swedish"),
    Language("fi", "Suomi", "Finnish"),
    Language("el", "Ελληνικά", "Greek"),
    Language("cs", "Čeština", "Czech"),
    Language("ro", "Română", "Romanian"),
    Language("hu", "Magyar", "Hungarian"),
    Language("uk", "Українська", "Ukrainian"),
    Language("ru", "Русский", "Russian"),
    Language("zh", "简体中文", "Chinese (Simplified)"),
    Language("ja", "日本語", "Japanese"),
    Language("ko", "한국어", "Korean"),
)
LANGS: tuple[str, ...] = tuple(lang.code for lang in LANGUAGES)
DEFAULT_LANG = "en"

_BY_CODE = {lang.code: lang for lang in LANGUAGES}


def base_code(code: str | None) -> str:
    """The lower-case language part of a tag: "pt-BR" → "pt", "tr_TR.UTF-8" → "tr", None → ""."""
    if not code:
        return ""
    text = str(code).strip().replace("-", "_").split(".", 1)[0]
    return text.split("_", 1)[0].lower()


def normalize_lang(code: str | None) -> str:
    """"de_DE", "DE-de", "pt-BR", "zh_Hans_CN" → the supported code; None, "" or unknown → "en"."""
    base = base_code(code)
    return base if base in _BY_CODE else DEFAULT_LANG


def get_language(code: str | None) -> Language:
    """The Language for normalize_lang(code)."""
    return _BY_CODE[normalize_lang(code)]


def _fold(text: str) -> str:
    """Case- and accent-insensitive form of a name: "Türkçe" → "turkce"."""
    decomposed = unicodedata.normalize("NFKD", text.strip())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _names() -> dict[str, Language]:
    names: dict[str, Language] = {}
    for lang in LANGUAGES:
        for name in (lang.native, lang.english, lang.english.split(" (", 1)[0]):
            names.setdefault(_fold(name), lang)
    return names


_BY_NAME = _names()


def find_language(text: str | None) -> Language | None:
    """What a person types for a language: a code or tag ("tr", "pt-BR") or a name, native
    or English, with or without accents ("Deutsch", "turkce", "japanese"). Unknown → None."""
    if text is None or not str(text).strip():
        return None
    named = _BY_NAME.get(_fold(str(text)))
    if named is not None:
        return named
    return _BY_CODE.get(base_code(str(text)))
