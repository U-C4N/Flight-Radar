import asyncio

from rich.cells import cell_len

from flightradar import i18n
from flightradar.i18n import t
from flightradar.languages import LANGUAGES
from flightradar.tui import radar as radar_mod
from flightradar.tui.app import FlightRadarApp
from flightradar.tui.language import (LanguageCard, LanguagePickerApp, LanguageScreen,
                                      pick_language)
from flightradar.tui.radar import RadarView
from tests.test_tui import FakeService, _aircraft, _log_text, _settle

SIZE = (120, 40)


def _run(scenario):
    asyncio.run(scenario())


def _header(app):
    return app.query_one("#brand").content.plain + " " + app.query_one("#clock").content.plain


def _first_header(app):
    table = app.query_one("#table")
    return table.ordered_columns[0].label.plain


def _cards(screen):
    return list(screen.query(LanguageCard))


def _focused_code(app):
    focused = app.screen.focused
    assert isinstance(focused, LanguageCard)
    return focused.code


def test_l_opens_picker_with_twenty_cards():
    fake = FakeService()

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False)
        async with app.run_test(size=SIZE) as pilot:
            await _settle(pilot)
            await pilot.press("l")
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, LanguageScreen)
            cards = _cards(screen)
            assert len(cards) == 20
            assert [c.code for c in cards] == [lang.code for lang in LANGUAGES]
            for card, lang in zip(cards, LANGUAGES):
                text = card.render().plain
                assert "▀" in text
                assert lang.native in text
                assert lang.code in text
            current = [c for c in cards if c.has_class("-current")]
            assert [c.code for c in current] == ["en"]
            assert t("lang.current", "en") in current[0].render().plain
            assert t("lang.current", "en") not in cards[1].render().plain
            assert _focused_code(app) == "en"
            panel = screen.query_one("#lang-panel")
            assert panel.border_title == t("lang.title", "en")
            assert panel.border_subtitle == t("lang.hint", "en")
            await pilot.press("escape")
            await pilot.pause()

    _run(scenario)


def test_right_enter_switches_to_turkish():
    fake = FakeService()
    calls = []

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False, on_lang_change=calls.append)
        async with app.run_test(size=SIZE) as pilot:
            await _settle(pilot)
            assert "EN" in _header(app)
            assert _first_header(app) == t("col.callsign", "en")
            app.selected = "4b1805"
            app._rebuild_table()
            await pilot.press("l")
            await pilot.pause()
            await pilot.press("right")
            await pilot.pause()
            assert _focused_code(app) == "tr"
            await pilot.press("enter")
            await pilot.pause()
            assert not isinstance(app.screen, LanguageScreen)
            assert app.lang == "tr"
            assert _first_header(app) == t("col.callsign", "tr")
            assert fake.config.lang == "tr"
            assert calls == ["tr"]
            assert t("event.lang_changed", "tr", name="Türkçe") in app.event_lines
            assert "Dil Türkçe" in _log_text(app)
            assert "TR" in _header(app)
            radar = app.query_one(RadarView)
            assert radar.lang == "tr"
            assert t("panel.radar", "tr") in radar.border_title
            # the table is refilled and keeps the selection
            table = app.query_one("#table")
            assert table.row_count == 2
            assert app.selected == "4b1805"
            assert table.cursor_row == 1
            assert app.query_one("#selected").border_title == t("panel.selected", "tr")
            assert t("key.language", "tr") in app.query_one("#keys").content.plain

    _run(scenario)


def test_escape_leaves_everything():
    fake = FakeService()
    calls = []

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False, on_lang_change=calls.append)
        async with app.run_test(size=SIZE) as pilot:
            await _settle(pilot)
            before = list(app.event_lines)
            await pilot.press("l")
            await pilot.pause()
            await pilot.press("right", "right")
            await pilot.press("escape")
            await pilot.pause()
            assert len(app.screen_stack) == 1
            assert app.lang == "en"
            assert fake.config.lang == "en"
            assert calls == []
            assert app.event_lines == before
            assert _first_header(app) == t("col.callsign", "en")

    _run(scenario)


def test_choosing_current_language_does_nothing():
    fake = FakeService()
    calls = []

    async def scenario():
        app = FlightRadarApp(fake, lang="tr", animate=False, on_lang_change=calls.append)
        async with app.run_test(size=SIZE) as pilot:
            await _settle(pilot)
            before = list(app.event_lines)
            await pilot.press("l")
            await pilot.pause()
            assert _focused_code(app) == "tr"
            current = [c for c in _cards(app.screen) if c.has_class("-current")]
            assert [c.code for c in current] == ["tr"]
            assert t("lang.current", "tr") in current[0].render().plain
            await pilot.press("enter")
            await pilot.pause()
            assert len(app.screen_stack) == 1
            assert app.lang == "tr"
            assert calls == []
            assert app.event_lines == before

    _run(scenario)


def test_arrow_keys_move_focus():
    fake = FakeService()

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False)
        async with app.run_test(size=SIZE) as pilot:
            await _settle(pilot)
            await pilot.press("l")
            await pilot.pause()
            codes = [lang.code for lang in LANGUAGES]
            await pilot.press("left")
            assert _focused_code(app) == codes[0]  # clamped
            await pilot.press("down")
            assert _focused_code(app) == codes[5]
            await pilot.press("down", "down")
            assert _focused_code(app) == codes[15]
            await pilot.press("down")
            assert _focused_code(app) == codes[19]  # clamped
            await pilot.press("up")
            assert _focused_code(app) == codes[14]
            await pilot.press("right")
            assert _focused_code(app) == codes[15]
            await pilot.press("escape")
            await pilot.pause()
            assert len(app.screen_stack) == 1

    _run(scenario)


def test_click_on_card_returns_code():
    fake = FakeService()
    calls = []

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False, on_lang_change=calls.append)
        async with app.run_test(size=SIZE) as pilot:
            await _settle(pilot)
            await pilot.press("l")
            await pilot.pause()
            await pilot.click("#lang-de")
            await pilot.pause()
            assert app.lang == "de"
            assert calls == ["de"]
            assert "DE" in _header(app)

    _run(scenario)


def test_switch_to_language_without_table(monkeypatch):
    """A code whose locale module is missing still switches; texts fall back to English."""
    monkeypatch.delitem(i18n.STRINGS, "de", raising=False)
    monkeypatch.setattr(i18n, "_FAILED", {"de"})
    fake = FakeService()
    calls = []

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False, on_lang_change=calls.append)
        async with app.run_test(size=SIZE) as pilot:
            await _settle(pilot)
            app.set_language("de_DE")
            await pilot.pause()
            assert app.lang == "de"
            assert fake.config.lang == "de"
            assert calls == ["de"]
            assert _first_header(app) == t("col.callsign", "en")
            assert "DE" in _header(app)
            assert "Language set to Deutsch." in app.event_lines

    _run(scenario)


def test_q_closes_picker_without_quitting():
    fake = FakeService()

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False)
        async with app.run_test(size=SIZE) as pilot:
            await _settle(pilot)
            await pilot.press("l")
            await pilot.pause()
            await pilot.press("q")
            await pilot.pause()
            assert app.is_running
            assert len(app.screen_stack) == 1
            assert fake.closed == 0

    _run(scenario)


def test_help_lists_language_key():
    fake = FakeService()

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False)
        async with app.run_test(size=SIZE) as pilot:
            await _settle(pilot)
            await pilot.press("question_mark")
            await pilot.pause()
            text = app.screen.query_one("#help").content.plain
            assert t("help.language", "en").partition("  ")[2] in text

    _run(scenario)


ZH = {"compass.N": "北", "compass.S": "南", "compass.E": "东", "compass.W": "西",
      "unit.km": "公里"}


def _zh_t(monkeypatch):
    real = radar_mod.t

    def fake_t(key, lang="en", **kw):
        if lang == "zh" and key in ZH:
            return ZH[key]
        return real(key, lang, **kw)

    monkeypatch.setattr(radar_mod, "t", fake_t)


def test_radar_zh_letters_stay_inside(monkeypatch):
    _zh_t(monkeypatch)
    radar = RadarView(lang="zh", animate=False)
    radar.range_km = 40.0
    radar.radius_km = 10.0
    radar.aircraft = _aircraft()
    radar.inside = {"4ba9c1"}
    for cols, rows in ((60, 30), (41, 21), (24, 12), (30, 30)):
        canvas = radar.render_canvas(cols=cols, rows=rows)
        lines = canvas.lines()
        assert len(lines) == rows
        for line in lines:
            assert cell_len(line) == cols, (cols, rows, line)
        text = "\n".join(lines)
        for letter in ("北", "南", "东", "西"):
            assert text.count(letter) == 1, (cols, rows, letter)
    canvas = radar.render_canvas(cols=60, rows=30)
    assert "公里" in "\n".join(canvas.lines())


def test_radar_zh_renders_in_app(monkeypatch):
    _zh_t(monkeypatch)
    fake = FakeService()

    async def scenario():
        app = FlightRadarApp(fake, lang="zh", animate=False)
        async with app.run_test(size=SIZE) as pilot:
            await _settle(pilot)
            radar = app.query_one(RadarView)
            width = radar.content_size.width
            rendered = radar.render()
            for line in rendered.split("\n"):
                assert cell_len(line.plain) <= width
            assert "北" in rendered.plain
            assert "ZH" in _header(app)

    _run(scenario)


# -- standalone picker (``flightradar lang``) -----------------------------------

def test_picker_app_returns_the_chosen_code():
    async def scenario():
        app = LanguagePickerApp("en")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            assert isinstance(app.screen, LanguageScreen)
            assert len(_cards(app.screen)) == 20
            assert _focused_code(app) == "en"
            await pilot.press("right")
            await pilot.press("enter")
            await pilot.pause()
        assert app.return_value == "tr"

    _run(scenario)


def test_picker_app_starts_on_the_current_language():
    async def scenario():
        app = LanguagePickerApp("ja")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            assert _focused_code(app) == "ja"
            assert app.screen.query_one("#lang-panel").border_title == t("lang.title", "ja")
            await pilot.press("enter")
            await pilot.pause()
        assert app.return_value == "ja"

    _run(scenario)


def test_picker_app_escape_and_q_return_none():
    async def scenario(key):
        app = LanguagePickerApp("de")
        async with app.run_test(size=SIZE) as pilot:
            await pilot.pause()
            await pilot.press(key)
            await pilot.pause()
        assert app.return_value is None

    for key in ("escape", "q"):
        asyncio.run(scenario(key))


def test_pick_language_runs_the_picker_app(monkeypatch):
    seen = {}

    def fake_run(self):
        seen["lang"] = self.lang
        return "ko"

    monkeypatch.setattr(LanguagePickerApp, "run", fake_run)
    assert pick_language("de_DE") == "ko"
    assert seen == {"lang": "de"}
