import asyncio
import time

from flightradar.alerts import AlertEvent
from flightradar.models import Aircraft
from flightradar.notify import Notifier
from flightradar.service import RadarConfig, Snapshot
from flightradar.tui.app import FlightRadarApp
from flightradar.tui.radar import RadarView

NOW = time.time()


def _aircraft():
    inside = Aircraft(icao24="4ba9c1", callsign="THY7AB", lat=41.04, lon=28.95, baro_alt_m=3120.0,
                      speed_kmh=410.0, track_deg=120.0, vertical_rate_ms=6.0,
                      origin_country="Turkey", type_code="A321", source="adsbfi",
                      distance_km=4.2, bearing_deg=315.0, azimuth_deg=315.0, elevation_deg=38.0)
    outside = Aircraft(icao24="4b1805", callsign="PGT2NC", lat=41.0, lon=29.12, baro_alt_m=6400.0,
                       speed_kmh=620.0, track_deg=250.0, origin_country="Turkey",
                       type_code="B738", source="adsbfi",
                       distance_km=11.8, bearing_deg=90.0, azimuth_deg=90.0, elevation_deg=12.0)
    return [inside, outside]


def _snapshot():
    aircraft = _aircraft()
    enter = AlertEvent(kind="enter", icao24="4ba9c1", label="THY7AB", ts=NOW, distance_km=4.2,
                       min_distance_km=4.2, altitude_m=3120.0, bearing_deg=315.0,
                       elevation_deg=38.0, radius_km=10.0, entered_at=NOW)
    return Snapshot(aircraft=aircraft, inside={"4ba9c1"}, approaching={}, events=[enter],
                    fetched_at=NOW, credits_remaining=None, next_poll_s=30.0, mode="alert",
                    source="adsbfi", attribution="Data: adsb.fi (https://adsb.fi)")


class FakeService:
    def __init__(self):
        self.config = RadarConfig(lat=41.01, lon=28.98, radius_km=10.0, range_km=40.0)
        self.notifier = Notifier(desktop=False, sound=False)
        self.last = None
        self.polls = 0
        self.radius_calls = []
        self.range_calls = []
        self.closed = 0

    def poll(self):
        self.polls += 1
        self.last = _snapshot()
        return self.last

    def set_radius(self, km):
        self.radius_calls.append(km)
        self.config.radius_km = km

    def set_range(self, km):
        self.range_calls.append(km)
        self.config.range_km = km

    def close(self):
        self.closed += 1


async def _settle(pilot):
    await pilot.pause()
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()
    await pilot.pause()


def _log_text(app):
    log = app.query_one("#events")
    return "\n".join(strip.text for strip in log.lines)


def test_app_end_to_end():
    fake = FakeService()
    seen = {}

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False)
        async with app.run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            assert fake.polls == 1

            # the table shows both aircraft
            table = app.query_one("#table")
            assert table.row_count == 2
            rows = [" ".join(str(c) for c in table.get_row_at(i)) for i in range(table.row_count)]
            assert any("THY7AB" in r for r in rows)
            assert any("PGT2NC" in r for r in rows)
            assert any("NW 38°" in r for r in rows)  # the look column

            # the event log shows the enter event
            text = _log_text(app)
            assert "ENTER" in text and "THY7AB" in text

            # the notifier was rebuilt with a bell
            assert isinstance(fake.notifier, Notifier)
            assert fake.notifier.bell is not None

            radar = app.query_one(RadarView)
            assert radar.inside == {"4ba9c1"}
            assert len(radar.aircraft) == 2

            # + makes the alert radius bigger
            await pilot.press("plus")
            await pilot.pause()
            assert fake.radius_calls and fake.radius_calls[-1] > 10.0
            assert radar.radius_km == fake.radius_calls[-1]

            # - makes it smaller again
            await pilot.press("minus")
            await pilot.pause()
            assert fake.radius_calls[-1] < fake.radius_calls[-2]

            # ] widens the range
            await pilot.press("right_square_bracket")
            await pilot.pause()
            assert fake.range_calls and fake.range_calls[-1] > 40.0

            # v switches to the sky view and back
            assert radar.view == "top"
            await pilot.press("v")
            await pilot.pause()
            assert radar.view == "sky"
            await pilot.press("v")
            await pilot.pause()
            assert radar.view == "top"

            # m toggles mute
            assert app.muted is False
            await pilot.press("m")
            await pilot.pause()
            assert app.muted is True
            assert fake.notifier.muted is True
            await pilot.press("m")
            await pilot.pause()
            assert app.muted is False
            assert fake.notifier.muted is False

            # down selects the next aircraft
            await pilot.press("down")
            await pilot.pause()
            assert radar.selected == "4b1805"

            # ? opens the help overlay, any key closes it
            await pilot.press("question_mark")
            await pilot.pause()
            assert len(app.screen_stack) == 2
            await pilot.press("escape")
            await pilot.pause()
            assert len(app.screen_stack) == 1

            # q exits and closes the service
            await pilot.press("q")
            await pilot.pause()
            seen["running"] = app.is_running
        seen["return"] = app.return_code

    asyncio.run(scenario())
    assert fake.closed == 1
    assert seen["running"] is False


def test_sky_view_renders_without_errors():
    fake = FakeService()

    async def scenario():
        app = FlightRadarApp(fake, lang="tr", animate=False)
        async with app.run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            radar = app.query_one(RadarView)
            radar.view = "sky"
            await pilot.pause()
            lines = radar.render_canvas().lines()
            assert any(ch != " " for line in lines for ch in line)
            # Turkish compass letters on the scope and in the table
            table = app.query_one("#table")
            rows = [" ".join(str(c) for c in table.get_row_at(i)) for i in range(table.row_count)]
            assert any("KB 38°" in r for r in rows)
            await pilot.press("q")
            await pilot.pause()

    asyncio.run(scenario())
    assert fake.closed == 1


def test_top_view_scope_has_rings_labels_and_blips():
    radar = RadarView(lang="en", animate=False)
    radar.range_km = 40.0
    radar.radius_km = 10.0
    radar.aircraft = _aircraft()
    radar.inside = {"4ba9c1"}
    radar.selected = "4ba9c1"
    canvas = radar.render_canvas(cols=60, rows=30)
    text = "\n".join(canvas.lines())
    assert "40 km" in text and "20 km" in text
    assert "N" in text and "THY7AB" in text and "[" in text
    colours = {colour for row in canvas.cells() for _, colour in row if colour}
    assert "#FF5D5D" in colours  # inside-radius blip
    assert "#4CC9F0" in colours  # selection
    assert "#FFB547" in colours  # dashed alert ring


class BrokenService(FakeService):
    def poll(self):
        self.polls += 1
        raise RuntimeError("upstream down")


def test_poll_errors_are_logged_and_r_polls_again():
    fake = BrokenService()

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False)
        async with app.run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            assert app.is_running
            assert "upstream down" in _log_text(app)
            await pilot.press("r")
            await _settle(pilot)
            assert fake.polls == 2
            await pilot.press("q")
            await pilot.pause()

    asyncio.run(scenario())
    assert fake.closed == 1


def test_footer_carries_the_author_signature():
    fake = FakeService()

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False)
        async with app.run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            assert app.query_one("#byline").content.plain.strip() == "U-C4N"
            # it shares the bottom line with the data credit and never pushes the keys out
            assert app.query_one("#byline").region.y == app.size.height - 1
            assert "adsb.fi" in app.query_one("#credit").content.plain
            assert app.query_one("#keys").content.plain.strip().startswith("q ")

    asyncio.run(scenario())


def test_event_log_fits_its_panel_without_a_horizontal_scrollbar():
    fake = FakeService()

    async def scenario():
        app = FlightRadarApp(fake, lang="en", animate=False)
        async with app.run_test(size=(120, 36)) as pilot:
            await _settle(pilot)
            log = app.query_one("#events")
            assert "THY7AB" in _log_text(app)
            assert log.virtual_size.width <= log.scrollable_content_region.width
            assert not log.show_horizontal_scrollbar

    asyncio.run(scenario())
