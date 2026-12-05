"""Rules every flightradar/locales/<code>.py must follow (spec section 5)."""
import importlib
import string

import pytest
from rich.cells import cell_len

from flightradar import languages
from flightradar.i18n import _EN

CODES = [c for c in languages.LANGS if c not in ("en", "tr")]
COMPASS_8 = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
COMPASS_16 = ("NNE", "ENE", "ESE", "SSE", "SSW", "WSW", "WNW", "NNW")
KEEP = ("km", "ICAO", "ntfy", "JSONL", "CSV", "·", "↑", "↓", "●", "◆", "▲", "▼", "✈")
_FMT = string.Formatter()


def _fields(text):
    return sorted(f for _, f, _, _ in _FMT.parse(text) if f is not None)


@pytest.fixture(params=CODES, ids=[f"locale_{c}" for c in CODES])
def locale(request):
    code = request.param
    module = importlib.import_module(f"flightradar.locales.{code}")
    return code, module


def test_locale_rules(locale):
    code, module = locale
    assert (module.__doc__ or "").strip(), f"{code}: missing docstring"
    assert "\n" not in module.__doc__.strip(), f"{code}: docstring must be one line"
    strings = module.STRINGS
    assert isinstance(strings, dict)

    # 1. same keys, same order, non-empty values
    missing = [k for k in _EN if k not in strings]
    extra = [k for k in strings if k not in _EN]
    assert not missing and not extra, (code, missing, extra)
    assert list(strings) == list(_EN), f"{code}: key order differs from _EN"
    for key, value in strings.items():
        assert isinstance(value, str) and value.strip(), (code, key)

    # 2. same placeholders
    for key, en in _EN.items():
        assert _fields(strings[key]) == _fields(en), (code, key, strings[key])

    # 3. help lines keep the key part and the double space
    for key, en in _EN.items():
        if not key.startswith("help.") or key in ("help.title", "help.sky"):
            continue
        prefix = en.split("  ", 1)[0] + "  "
        assert strings[key].startswith(prefix), (code, key, strings[key])
        assert strings[key][len(prefix):].strip(), (code, key)

    # 4. brand, units and symbols
    assert strings["app.title"] == "FLIGHT-RADAR", code
    for key, en in _EN.items():
        for token in KEEP:
            if en.count(token) and token not in strings[key]:
                pytest.fail(f"{code} {key}: {token!r} missing in {strings[key]!r}")

    # 5. cell widths
    for point in COMPASS_8:
        value = strings["compass." + point]
        assert cell_len(value) <= 4, (code, point, value)
    for point in COMPASS_16:
        value = strings["compass." + point]
        assert cell_len(value) <= 6, (code, point, value)
    for key, value in strings.items():
        if key.startswith("col."):
            assert cell_len(value) <= 9, (code, key, value)
