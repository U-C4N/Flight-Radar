import types

import pytest

from flightradar import i18n, languages
from flightradar.i18n import STRINGS, available_languages, compass, t, table

NEW_KEYS = ("key.language", "help.language", "lang.title", "lang.hint", "lang.current",
            "event.lang_changed")


@pytest.fixture
def fresh_cache(monkeypatch):
    """Forget every lazily loaded locale (restored after the test)."""
    for code in list(STRINGS):
        if code not in ("en", "tr"):
            monkeypatch.delitem(STRINGS, code)
    monkeypatch.setattr(i18n, "_FAILED", set())


def _no_locales(monkeypatch):
    def fail(name, *a, **kw):
        raise ModuleNotFoundError(name)
    monkeypatch.setattr(i18n.importlib, "import_module", fail)


def test_languages_present():
    assert {"en", "tr"} <= set(STRINGS)
    assert set(STRINGS) <= set(languages.LANGS)
    assert i18n.DEFAULT_LANG == languages.DEFAULT_LANG == "en"


@pytest.mark.parametrize("key", NEW_KEYS)
def test_new_keys_in_en_and_tr(key):
    assert STRINGS["en"][key].strip() and STRINGS["tr"][key].strip()


def test_new_key_values():
    assert t("key.language") == "language" and t("key.language", "tr") == "dil"
    assert t("help.language") == "l  choose the interface language"
    assert t("help.language", "tr") == "l  arayüz dilini seç"
    assert t("lang.title", "tr") == "Dil"
    assert t("event.lang_changed", "en", name="Deutsch") == "Language set to Deutsch."
    assert t("event.lang_changed", "tr", name="Deutsch") == "Dil Deutsch olarak ayarlandı."


def test_en_and_tr_same_key_order():
    assert list(STRINGS["en"]) == list(STRINGS["tr"])


def test_missing_locale_falls_back_to_english(monkeypatch, fresh_cache):
    _no_locales(monkeypatch)
    assert t("mode.alert", "de") == "ALERT"
    assert t("event.lang_changed", "ja", name="X") == "Language set to X."
    assert table("de") == {}
    assert "de" not in STRINGS
    assert available_languages() == ("en", "tr")


def test_broken_locale_falls_back_to_english(monkeypatch, fresh_cache):
    def broken(name, *a, **kw):
        raise SyntaxError("bad locale")
    monkeypatch.setattr(i18n.importlib, "import_module", broken)
    assert t("mode.alert", "fr") == "ALERT"
    bad = types.ModuleType("flightradar.locales.es")
    bad.STRINGS = ["not", "a", "dict"]
    monkeypatch.setattr(i18n.importlib, "import_module", lambda name, *a, **kw: bad)
    assert table("es") == {}


def test_locale_is_loaded_lazily_and_cached(monkeypatch, fresh_cache):
    calls = []
    fake = types.ModuleType("flightradar.locales.de")
    fake.STRINGS = {"mode.alert": "ALARM-DE"}

    def load(name, *a, **kw):
        calls.append(name)
        return fake
    monkeypatch.setattr(i18n.importlib, "import_module", load)
    assert t("mode.alert", "de_DE") == "ALARM-DE"
    assert t("mode.idle", "de") == "IDLE"  # key missing in the locale -> English
    assert table("de") == {"mode.alert": "ALARM-DE"}
    assert calls == ["flightradar.locales.de"]
    assert "de" in STRINGS


def test_table_unknown_and_known():
    assert table("xx") == {}
    assert table("en") is STRINGS["en"]
    assert table("tr_TR") is STRINGS["tr"]


def test_available_languages_order():
    codes = available_languages()
    assert codes[:2] == ("en", "tr")
    assert list(codes) == [c for c in languages.LANGS if c in codes]


def test_identical_key_sets():
    en, tr = set(STRINGS["en"]), set(STRINGS["tr"])
    assert en == tr, (sorted(en - tr), sorted(tr - en))


def test_no_empty_strings():
    for lang, table in STRINGS.items():
        for key, value in table.items():
            assert isinstance(value, str), (lang, key)
            assert value.strip(), (lang, key)


def test_placeholders_match_between_languages():
    import string

    fmt = string.Formatter()
    for key, en in STRINGS["en"].items():
        en_fields = {f for _, f, _, _ in fmt.parse(en) if f}
        tr_fields = {f for _, f, _, _ in fmt.parse(STRINGS["tr"][key]) if f}
        assert en_fields == tr_fields, key


@pytest.mark.parametrize("key", [
    "app.title", "col.callsign", "col.distance", "col.look", "col.altitude", "col.speed", "col.type",
    "mode.alert", "mode.near", "mode.idle", "mode.quiet", "mode.rate-limited", "mode.error",
    "key.quit", "key.refresh", "key.radius", "key.range", "key.view", "key.mute", "key.help",
    "event.enter", "event.exit", "notify.title", "notify.message", "error.no_location",
])
def test_required_keys(key):
    assert key in STRINGS["en"]


def test_t_basic_and_format():
    assert t("mode.alert") == "ALERT"
    assert t("mode.alert", "tr") == "ALARM"
    title = t("notify.title", "en", label="THY7AB", distance="4.2")
    assert "THY7AB" in title and "4.2 km" in title


def test_t_fallback_chain(monkeypatch):
    monkeypatch.setitem(STRINGS["en"], "only.en", "English only {x}")
    # missing in Turkish -> English
    assert t("only.en", "tr", x=1) == "English only 1"
    # unknown language -> English
    assert t("mode.idle", "xx") == t("mode.idle", "en")
    # unknown key -> the key itself
    assert t("no.such.key", "tr") == "no.such.key"
    # missing placeholder values never raise
    assert t("notify.title", "en") == STRINGS["en"]["notify.title"]


def test_t_accepts_locale_tags():
    assert t("mode.alert", "tr_TR") == "ALARM"
    assert t("mode.alert", "TR-tr") == "ALARM"
    assert t("mode.alert", None) == "ALERT"


@pytest.mark.parametrize("bearing,en,tr", [
    (0, "N", "K"), (45, "NE", "KD"), (90, "E", "D"), (135, "SE", "GD"),
    (180, "S", "G"), (225, "SW", "GB"), (270, "W", "B"), (315, "NW", "KB"),
    (359, "N", "K"), (22.4, "N", "K"), (22.6, "NE", "KD"),
])
def test_compass_8(bearing, en, tr):
    assert compass(bearing) == en
    assert compass(bearing, "tr") == tr


def test_compass_16():
    assert compass(22.5, "en", points=16) == "NNE"
    assert compass(22.5, "tr", points=16) == "KKD"
    assert compass(292.5, "tr", points=16) == "BKB"
    assert compass(202.5, "tr", points=16) == "GGB"


def test_compass_none():
    assert compass(None) == "—"
