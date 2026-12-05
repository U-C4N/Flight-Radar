import pytest

from flightradar import languages
from flightradar.languages import (DEFAULT_LANG, LANGS, LANGUAGES, Language, find_language,
                                   get_language, normalize_lang)

SPEC_ORDER = ("en", "tr", "de", "fr", "es", "it", "pt", "nl", "pl", "sv",
              "fi", "el", "cs", "ro", "hu", "uk", "ru", "zh", "ja", "ko")


def test_twenty_languages_in_spec_order():
    assert len(LANGUAGES) == 20
    assert LANGS == SPEC_ORDER
    assert tuple(lang.code for lang in LANGUAGES) == LANGS
    assert LANGS[0] == "en" == DEFAULT_LANG


def test_language_rows_are_complete():
    for lang in LANGUAGES:
        assert isinstance(lang, Language)
        assert lang.code and lang.native and lang.english
    assert get_language("en").native == "English"
    assert get_language("tr").native == "Türkçe"
    assert get_language("zh").english == "Chinese (Simplified)"


def test_language_is_frozen():
    with pytest.raises(Exception):
        LANGUAGES[0].code = "xx"


@pytest.mark.parametrize("raw,code", [
    ("de_DE", "de"), ("DE-de", "de"), ("pt-BR", "pt"), ("zh_Hans_CN", "zh"),
    (None, "en"), ("", "en"), ("xx", "en"), ("ko", "ko"), ("  ja  ", "ja"), ("tr_TR.UTF-8", "tr"),
])
def test_normalize_lang(raw, code):
    assert normalize_lang(raw) == code


def test_get_language():
    assert get_language("ja").native == "日本語"
    assert get_language("ko_KR").code == "ko"
    assert get_language("xx").code == "en"
    assert get_language(None) is LANGUAGES[0]


@pytest.mark.parametrize("text,code", [
    ("tr", "tr"), ("TR", "tr"), ("tr_TR.UTF-8", "tr"), ("pt-BR", "pt"), ("  ko  ", "ko"),
    ("Türkçe", "tr"), ("türkçe", "tr"), ("turkce", "tr"), ("TURKCE", "tr"), ("Turkish", "tr"),
    ("deutsch", "de"), ("german", "de"), ("español", "es"), ("espanol", "es"),
    ("Français", "fr"), ("francais", "fr"), ("ελληνικά", "el"), ("greek", "el"),
    ("日本語", "ja"), ("japanese", "ja"), ("한국어", "ko"), ("русский", "ru"),
    ("简体中文", "zh"), ("chinese", "zh"), ("Chinese (Simplified)", "zh"), ("english", "en"),
])
def test_find_language(text, code):
    assert find_language(text).code == code


@pytest.mark.parametrize("text", [None, "", "   ", "xx", "klingon", "xx_YY", "12"])
def test_find_language_unknown(text):
    assert find_language(text) is None


def test_every_language_is_found_by_its_own_names():
    for lang in LANGUAGES:
        for text in (lang.code, lang.native, lang.english, lang.native.upper(), lang.english.lower()):
            assert find_language(text) is lang, (lang.code, text)


def test_standard_library_only():
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(languages))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module.split(".")[0] in {"__future__", "dataclasses"}
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in {"dataclasses", "unicodedata"}
