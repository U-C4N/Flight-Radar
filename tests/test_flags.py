from flightradar import flags

CODES = ["en", "tr", "de", "fr", "es", "it", "pt", "nl", "pl", "sv",
         "fi", "el", "cs", "ro", "hu", "uk", "ru", "zh", "ja", "ko"]


def _spans_style(text, pos):
    for span in text.spans:
        if span.start <= pos < span.end:
            return str(span.style)
    return None


def test_codes():
    assert list(flags.FLAGS) == CODES


def test_maps_shape():
    for rows in flags.FLAGS.values():
        assert len(rows) == 6
        for r in rows:
            assert len(r) == 9 and all(c in flags.PALETTE for c in r)


def test_france():
    t = flags.flag_text("fr")
    lines = t.plain.split("\n")
    assert len(lines) == 3 and all(l == "\u2580" * 9 for l in lines)
    b = flags.PALETTE["B"]
    assert _spans_style(t, 0) == f"{b} on {b}"


def test_germany():
    t = flags.flag_text("de")
    k, y = flags.PALETTE["K"], flags.PALETTE["Y"]
    assert _spans_style(t, 0) == f"{k} on {k}"
    assert _spans_style(t, 20) == f"{y} on {y}"


def test_unknown_is_en():
    assert flags.flag_text("xx") == flags.flag_text("en")


def test_mini():
    m = flags.flag_mini("de")
    assert m.plain == "\u2580" * 3
