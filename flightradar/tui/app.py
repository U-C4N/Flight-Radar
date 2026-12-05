"""FlightRadarApp: the Textual terminal radar (spec section 11).

Layout: a header line, the radar scope on the left, the aircraft table, the
selected-aircraft panel and the event log on the right, and a footer with the keys
and a status line that ends with the data credit and the author signature. ``service.poll()`` runs in a worker thread so the UI never
blocks; the next poll is scheduled after ``snapshot.next_poll_s``.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.timer import Timer
from textual.widgets import DataTable, RichLog, Static
from textual.worker import Worker, WorkerState

from .. import __author__
from ..flags import flag_mini
from ..i18n import UNKNOWN, compass, t
from ..languages import get_language, normalize_lang
from ..notify import Notifier
from .language import LanguageScreen
from .radar import (AMBER, CYAN, MUTED, PHOSPHOR, PHOSPHOR_DIM, RED, TEXT, RadarView,
                    altitude_color, format_km)

FLASH_S = 3.0
ERROR_RETRY_S = 60.0
MAX_EVENTS = 200
RADIUS_MIN_KM = 0.5
RADIUS_MAX_KM = 250.0
RANGE_MAX_KM = 250.0

MODE_COLORS = {
    "alert": RED,
    "near": AMBER,
    "idle": PHOSPHOR,
    "quiet": MUTED,
    "rate-limited": AMBER,
    "error": RED,
    "starting": MUTED,
}


def _fmt_alt(alt: float | None) -> str:
    if alt is None:
        return UNKNOWN
    return f"{alt:,.0f}".replace(",", " ")


def _fmt_latlon(lat: float, lon: float) -> str:
    return f"{abs(lat):.2f}{'N' if lat >= 0 else 'S'} {abs(lon):.2f}{'E' if lon >= 0 else 'W'}"


def _countdown(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    return f"{s // 60}:{s % 60:02d}"


def _short_path(path: Any) -> str:
    text = str(path)
    try:
        home = str(Path.home())
    except Exception:  # pragma: no cover - no home folder
        return text
    if home and text.startswith(home):
        return "~" + text[len(home):]
    return text


def look_text(ac: Any, lang: str) -> str:
    """Where to look: compass point, elevation and an up/down arrow, e.g. ``NW 38°↑``."""
    bearing = getattr(ac, "azimuth_deg", None)
    if bearing is None:
        bearing = getattr(ac, "bearing_deg", None)
    point = compass(bearing, lang)
    el = getattr(ac, "elevation_deg", None)
    if el is None:
        return point
    return f"{point} {el:.0f}°{'↑' if el >= 0 else '↓'}"


class HelpScreen(ModalScreen[None]):
    """Key help overlay; any key closes it."""

    def __init__(self, lang: str) -> None:
        super().__init__()
        self.lang = lang

    def compose(self) -> ComposeResult:
        lang = self.lang
        body = Text()
        body.append(t("help.title", lang) + "\n\n", style=f"bold {PHOSPHOR}")
        for key in ("help.quit", "help.refresh", "help.radius", "help.range", "help.view",
                    "help.mute", "help.select", "help.language", "help.help"):
            line = t(key, lang)
            keys, _, rest = line.partition("  ")
            body.append(f"{keys:<8}", style=f"bold {CYAN}")
            body.append(rest.strip() + "\n", style=TEXT)
        body.append("\n" + t("help.sky", lang), style=MUTED)
        panel = Static(body, id="help")
        panel.border_title = t("panel.help", lang)
        panel.border_subtitle = f"esc · {t('key.close', lang)}"
        yield panel

    def on_key(self, event: events.Key) -> None:
        event.stop()
        event.prevent_default()
        self.dismiss()

    def on_click(self) -> None:
        self.dismiss()


class FlightRadarApp(App[None]):
    """Terminal radar on a ``RadarService`` (or anything with the same methods)."""

    CSS_PATH = "app.tcss"
    TITLE = "Flight-Radar"
    ENABLE_COMMAND_PALETTE = False

    BINDINGS = [
        Binding("q", "quit_radar", show=False, priority=True),
        Binding("r", "refresh", show=False),
        Binding("plus,equals_sign", "radius_up", show=False),
        Binding("minus,underscore", "radius_down", show=False),
        Binding("left_square_bracket", "range_down", show=False),
        Binding("right_square_bracket", "range_up", show=False),
        Binding("v", "toggle_view", show=False),
        Binding("m", "toggle_mute", show=False),
        Binding("question_mark", "help", show=False),
        Binding("l", "choose_language", show=False),
    ]

    def __init__(self, service: Any, lang: str = "en", poll_on_mount: bool = True,
                 animate: bool = True,
                 on_lang_change: Callable[[str], None] | None = None) -> None:
        super().__init__()
        self.service = service
        self.lang = normalize_lang(lang)
        self.on_lang_change = on_lang_change
        self.poll_on_mount = poll_on_mount
        self.animate_radar = animate
        self.muted = False
        self.selected: str | None = None
        self.snapshot: Any = None
        self._by_icao: dict[str, Any] = {}
        self._order: list[str] = []
        self._polling = False
        self._poll_timer: Timer | None = None
        self._next_poll_at: float | None = None
        self._flash_timer: Timer | None = None
        self._last_error: str | None = None
        self._closed = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ui_thread: int | None = None
        self._events: deque[Text] = deque(maxlen=MAX_EVENTS)

    # -- layout ----------------------------------------------------------------

    def compose(self) -> ComposeResult:
        with Horizontal(id="header"):
            yield Static(id="brand")
            yield Static(id="clock")
        with Horizontal(id="body"):
            yield RadarView(lang=self.lang, animate=self.animate_radar, id="radar")
            with Vertical(id="side"):
                yield DataTable(id="table", cursor_type="row", zebra_stripes=False)
                yield Static(id="selected")
                # min_width=1: RichLog's default of 78 is wider than the side panel and
                # would leave a horizontal scrollbar under the events for good
                log = RichLog(id="events", wrap=False, markup=False, auto_scroll=False,
                              max_lines=MAX_EVENTS, min_width=1)
                log.can_focus = False
                yield log
        with Vertical(id="footer"):
            yield Static(id="keys")
            with Horizontal(id="statusbar"):
                yield Static(id="status")
                yield Static(id="credit")
                yield Static(Text(f" {__author__} ", style=f"bold {PHOSPHOR} on #16213A",
                                  no_wrap=True), id="byline")

    def on_mount(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._ui_thread = threading.get_ident()
        self._install_bell()
        notifier = getattr(self.service, "notifier", None)
        self.muted = bool(getattr(notifier, "muted", False))

        lang = self.lang
        table = self.query_one("#table", DataTable)
        self._add_columns()
        table.border_title = t("panel.aircraft", lang)
        self._set_panel_titles()
        self.set_focus(table)

        cfg = self.service.config
        radar = self.query_one(RadarView)
        radar.set_data(range_km=self._range_km(), radius_km=cfg.radius_km)
        self._log(t("event.started", lang, lat=f"{cfg.lat:.4f}", lon=f"{cfg.lon:.4f}",
                    radius=format_km(cfg.radius_km), range=format_km(self._range_km()),
                    source=getattr(cfg, "source", "")), MUTED)
        self._render_selected()
        self._render_chrome()
        self.set_interval(1.0, self._every_second)
        if self.poll_on_mount:
            self.poll_now()

    def on_unmount(self) -> None:
        self._close_service()

    def _add_columns(self) -> None:
        lang = self.lang
        table = self.query_one("#table", DataTable)
        table.add_column(t("col.callsign", lang), key="callsign", width=9)
        table.add_column(t("col.distance", lang), key="distance", width=7)
        table.add_column(t("col.look", lang), key="look", width=9)
        table.add_column(t("col.altitude", lang), key="altitude", width=8)
        table.add_column(t("col.speed", lang), key="speed", width=5)
        table.add_column(t("col.type", lang), key="type", width=4)

    def _set_panel_titles(self) -> None:
        lang = self.lang
        self.query_one("#selected", Static).border_title = t("panel.selected", lang)
        self.query_one("#events", RichLog).border_title = t("panel.events", lang)

    # -- service helpers -------------------------------------------------------

    def _range_km(self) -> float:
        cfg = self.service.config
        eff = getattr(cfg, "effective_range_km", None)
        if isinstance(eff, (int, float)):
            return float(eff)
        if getattr(cfg, "range_km", None):
            return float(cfg.range_km)
        return float(min(RANGE_MAX_KM, max(30.0, 3.0 * cfg.radius_km)))

    def _install_bell(self) -> None:
        """Rebuild the service's notifier so its sound backend rings the terminal bell."""
        notifier = getattr(self.service, "notifier", None)
        if notifier is None:
            return
        if isinstance(notifier, Notifier):
            rebuilt = Notifier(desktop=notifier.desktop, sound=notifier.sound,
                               ntfy_topic=notifier.ntfy_topic, ntfy_server=notifier.ntfy_server,
                               bell=self._ring_bell, app_name=notifier.app_name,
                               session=notifier.session, platform=notifier.platform)
            rebuilt.muted = notifier.muted
            try:
                self.service.notifier = rebuilt
            except AttributeError:
                notifier.bell = self._ring_bell
        elif hasattr(notifier, "bell"):
            notifier.bell = self._ring_bell

    def _ring_bell(self) -> None:
        """``App.bell`` for any thread: the poll worker calls it off the UI thread."""
        if self._loop is None or threading.get_ident() == self._ui_thread:
            self.bell()
            return
        try:
            self._loop.call_soon_threadsafe(self.bell)
        except RuntimeError:
            pass  # the app is shutting down

    def _close_service(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.service.close()
        except Exception:
            pass

    # -- polling ---------------------------------------------------------------

    def poll_now(self) -> None:
        if self._polling or self._closed:
            return
        if self._poll_timer is not None:
            self._poll_timer.stop()
            self._poll_timer = None
        self._polling = True
        self._next_poll_at = None
        self.run_worker(self.service.poll, name="poll", group="poll", thread=True,
                        exit_on_error=False)
        self._render_chrome()

    def on_worker_state_changed(self, event: Worker.StateChanged) -> None:
        worker = event.worker
        if worker.group != "poll":
            return
        if event.state == WorkerState.SUCCESS:
            self._polling = False
            self._apply_snapshot(worker.result)
        elif event.state == WorkerState.ERROR:
            self._polling = False
            message = str(worker.error) or type(worker.error).__name__
            self._log(t("error.source_failed", self.lang, message=message), RED)
            self._schedule_poll(ERROR_RETRY_S)
            self._render_chrome()
        elif event.state == WorkerState.CANCELLED:
            self._polling = False

    def _schedule_poll(self, seconds: float) -> None:
        if self._closed:
            return
        seconds = max(1.0, float(seconds))
        if self._poll_timer is not None:
            self._poll_timer.stop()
        self._next_poll_at = time.monotonic() + seconds
        self._poll_timer = self.set_timer(seconds, self.poll_now)

    def _apply_snapshot(self, snap: Any) -> None:
        if snap is None:
            self._schedule_poll(ERROR_RETRY_S)
            return
        self.snapshot = snap
        self._by_icao = {a.icao24: a for a in snap.aircraft}
        self._order = [a.icao24 for a in snap.aircraft]
        if self.selected not in self._by_icao:
            self.selected = self._order[0] if self._order else None

        cfg = self.service.config
        radar = self.query_one(RadarView)
        radar.set_data(aircraft=snap.aircraft, inside=snap.inside, approaching=snap.approaching,
                       range_km=self._range_km(), radius_km=cfg.radius_km, selected=self.selected)
        self._rebuild_table()
        self._render_selected()

        lang = self.lang
        entered = False
        for ev in snap.events:
            stamp = time.strftime("%H:%M:%S", time.localtime(ev.ts))
            if ev.kind == "enter":
                entered = True
                el = UNKNOWN if ev.elevation_deg is None else f"{ev.elevation_deg:.0f}"
                line = t("event.enter", lang, label=ev.label, distance=f"{ev.distance_km:.1f}",
                         compass=compass(ev.bearing_deg, lang), elevation=el)
                self._log(f"{stamp} {line}", RED)
                self.notify(t("event.toast", lang, label=ev.label, radius=format_km(ev.radius_km),
                              distance=f"{ev.distance_km:.1f}"),
                            title=f"✈ {t('mode.alert', lang)}", severity="warning", timeout=6)
            else:
                line = t("event.exit", lang, label=ev.label,
                         min_distance=f"{ev.min_distance_km:.1f}")
                self._log(f"{stamp} {line}", MUTED)
        if entered:
            self._flash()

        error = getattr(snap, "error", None)
        if error and error != self._last_error:
            if snap.mode == "rate-limited":
                self._log(t("error.rate_limited", lang, seconds=int(snap.next_poll_s)), AMBER)
            else:
                self._log(t("error.source_failed", lang, message=error), RED)
        self._last_error = error

        self._schedule_poll(snap.next_poll_s)
        self._render_chrome()

    def _flash(self) -> None:
        radar = self.query_one(RadarView)
        radar.add_class("alert")
        if self._flash_timer is not None:
            self._flash_timer.stop()
        self._flash_timer = self.set_timer(FLASH_S, lambda: radar.remove_class("alert"))

    # -- table and panels ------------------------------------------------------

    def _rebuild_table(self) -> None:
        table = self.query_one("#table", DataTable)
        snap = self.snapshot
        lang = self.lang
        table.clear()
        for ac in snap.aircraft:
            icao = ac.icao24
            is_inside = icao in snap.inside
            is_near = icao in snap.approaching
            if is_inside:
                mark, style = "●", f"bold {RED}"
            elif is_near:
                mark, style = "◆", f"bold {AMBER}"
            else:
                mark, style = " ", TEXT
            callsign = Text(mark, style=style)
            callsign.append(ac.label, style=style)
            dist = Text(UNKNOWN if ac.distance_km is None else f"{ac.distance_km:.1f}",
                        style=TEXT, justify="right")
            look = Text(look_text(ac, lang), style=CYAN if ac.elevation_deg is not None and
                        ac.elevation_deg >= 0 else MUTED)
            alt = Text(_fmt_alt(ac.altitude_m), style=altitude_color(ac.altitude_m), justify="right")
            speed = Text(UNKNOWN if ac.speed_kmh is None else f"{ac.speed_kmh:.0f}",
                         style=TEXT, justify="right")
            kind = Text(ac.type_code or UNKNOWN, style=MUTED)
            table.add_row(callsign, dist, look, alt, speed, kind, key=icao)
        count = len(snap.aircraft)
        inside = len(snap.inside)
        title = f"{t('panel.aircraft', lang)} · {count}"
        if inside:
            title += f" · {t('status.inside', lang, count=inside)}"
        table.border_title = title
        if self.selected in self._by_icao:
            table.move_cursor(row=self._order.index(self.selected), animate=False)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        key = event.row_key.value if event.row_key is not None else None
        if key is None or key not in self._by_icao or key == self.selected:
            return
        self.selected = key
        self.query_one(RadarView).selected = key
        self._render_selected()

    def _render_selected(self) -> None:
        panel = self.query_one("#selected", Static)
        lang = self.lang
        ac = self._by_icao.get(self.selected) if self.selected else None
        if ac is None:
            panel.update(Text(t("sel.none", lang), style=MUTED))
            return
        snap = self.snapshot
        out = Text(no_wrap=True, overflow="ellipsis")
        out.append(ac.label, style=f"bold {CYAN}")
        extras = [x for x in (ac.type_code, ac.registration, ac.origin_country) if x]
        if extras:
            out.append("  " + " · ".join(extras), style=MUTED)
        out.append("\n")
        el = UNKNOWN if ac.elevation_deg is None else f"{ac.elevation_deg:.0f}"
        bearing = ac.azimuth_deg if ac.azimuth_deg is not None else ac.bearing_deg
        out.append(t("sel.look", lang, compass=compass(bearing, lang), elevation=el), style=f"bold {TEXT}")
        if ac.distance_km is not None:
            out.append("  ·  " + t("sel.distance", lang, distance=f"{ac.distance_km:.1f}"), style=TEXT)
        out.append("\n")
        vr = ac.vertical_rate_ms
        if ac.on_ground:
            trend = t("sel.on_ground", lang)
            arrow = "▁"
        elif vr is not None and vr > 0.5:
            trend, arrow = t("sel.climbing", lang), "↑"
        elif vr is not None and vr < -0.5:
            trend, arrow = t("sel.descending", lang), "↓"
        else:
            trend, arrow = t("sel.level", lang), "→"
        out.append(f"{arrow} " + t("sel.altitude", lang, altitude=_fmt_alt(ac.altitude_m)),
                   style=altitude_color(ac.altitude_m))
        speed = UNKNOWN if ac.speed_kmh is None else f"{ac.speed_kmh:.0f}"
        out.append("  ·  " + t("sel.speed", lang, speed=speed), style=TEXT)
        if ac.track_deg is not None:
            out.append("  ·  " + t("sel.track", lang, track=f"{ac.track_deg:.0f}"), style=TEXT)
        out.append("\n")
        if snap is not None and ac.icao24 in snap.inside:
            out.append("● " + t("sel.inside", lang), style=f"bold {RED}")
        elif snap is not None and ac.icao24 in snap.approaching:
            out.append("◆ " + t("sel.approaching", lang,
                                minutes=f"{snap.approaching[ac.icao24]:.1f}"), style=f"bold {AMBER}")
        else:
            out.append(trend, style=MUTED)
        if ac.squawk:
            out.append("  ·  " + t("sel.squawk", lang, squawk=ac.squawk), style=MUTED)
        panel.update(out)

    def _log(self, message: str, color: str = TEXT) -> None:
        """Add a line to the event log (newest first)."""
        line = Text(no_wrap=True, overflow="ellipsis")
        stamp, sep, rest = message.partition(" ")
        if sep and len(stamp) == 8 and stamp.count(":") == 2:
            line.append(stamp + " ", style=MUTED)
            line.append(rest, style=color)
        else:
            line.append(message, style=color)
        self._events.appendleft(line)
        log = self.query_one("#events", RichLog)
        log.clear()
        for item in self._events:
            log.write(item)

    @property
    def event_lines(self) -> list[str]:
        return [line.plain for line in self._events]

    # -- header and footer -----------------------------------------------------

    def _every_second(self) -> None:
        self._render_chrome()

    def _render_chrome(self) -> None:
        lang = self.lang
        cfg = self.service.config
        snap = self.snapshot
        mode = snap.mode if snap is not None else "starting"

        brand = Text(no_wrap=True, overflow="ellipsis")
        brand.append(" ✈ ", style=f"bold {PHOSPHOR}")
        brand.append(t("app.title", lang), style=f"bold {TEXT}")
        live_color = MODE_COLORS.get(mode, PHOSPHOR) if mode in ("error", "rate-limited") else (
            MUTED if mode == "quiet" else PHOSPHOR)
        live = t("header.paused", lang) if mode == "quiet" else t("header.live", lang)
        brand.append("  ◉ ", style=live_color)
        brand.append(live, style=f"bold {live_color}")
        sep = (" · ", PHOSPHOR_DIM)
        source = getattr(snap, "source", "") or getattr(cfg, "source", "")
        for part, style in (
            (_fmt_latlon(cfg.lat, cfg.lon), TEXT),
            (t("header.alert_radius", lang, radius=format_km(cfg.radius_km)), AMBER),
            (t("header.range", lang, range=format_km(self._range_km())), TEXT),
            (t("header.source", lang, source=source), MUTED),
        ):
            brand.append(*sep)
            brand.append(part, style=style)
        self.query_one("#brand", Static).update(brand)
        clock = Text(no_wrap=True)
        clock.append_text(flag_mini(lang))
        clock.append(f" {lang.upper()}", style=f"bold {TEXT}")
        clock.append("  " + time.strftime("%H:%M:%S") + " ", style=f"bold {TEXT}")
        self.query_one("#clock", Static).update(clock)

        keys = Text(no_wrap=True, overflow="ellipsis")
        mute_label = t("key.unmute", lang) if self.muted else t("key.mute", lang)
        items = [("q", t("key.quit", lang)), ("r", t("key.refresh", lang)),
                 ("+/-", t("key.radius", lang)), ("[/]", t("key.range", lang)),
                 ("v", t("key.view", lang)), ("m", mute_label), ("↑↓", t("key.select", lang)),
                 ("l", t("key.language", lang)), ("?", t("key.help", lang))]
        keys.append(" ")
        for i, (key, label) in enumerate(items):
            if i:
                keys.append(" · ", style=PHOSPHOR_DIM)
            keys.append(key, style=f"bold {PHOSPHOR}")
            keys.append(" " + label, style=MUTED)
        self.query_one("#keys", Static).update(keys)

        status = Text(no_wrap=True, overflow="ellipsis")
        color = MODE_COLORS.get(mode, MUTED)
        status.append(" ")
        status.append(f" {t('mode.' + mode, lang)} ", style=f"bold #0B1220 on {color}")
        parts: list[tuple[str, str]] = []
        if self.muted:
            parts.append((t("status.muted", lang), f"bold {AMBER}"))
        if snap is not None:
            parts.append((t("status.aircraft", lang, count=len(snap.aircraft)), TEXT))
            if snap.inside:
                parts.append((t("status.inside", lang, count=len(snap.inside)), RED))
            if snap.approaching:
                parts.append((t("status.approaching", lang, count=len(snap.approaching)), AMBER))
            if snap.credits_remaining is not None:
                parts.append((t("status.credits", lang, credits=snap.credits_remaining), TEXT))
        if self._polling:
            parts.append((t("status.polling", lang), PHOSPHOR))
        elif self._next_poll_at is not None:
            remaining = self._next_poll_at - time.monotonic()
            parts.append((t("status.next", lang, time=_countdown(remaining)), TEXT))
        log_path = getattr(cfg, "log_path", None)
        if log_path:
            parts.append((t("status.log", lang, path=_short_path(log_path)), MUTED))
        else:
            parts.append((t("status.no_log", lang), MUTED))
        for i, (text, style) in enumerate(parts):
            status.append(" · " if i else "  ", style=PHOSPHOR_DIM)
            status.append(text, style=style)
        self.query_one("#status", Static).update(status)

        attribution = getattr(snap, "attribution", "") if snap is not None else ""
        self.query_one("#credit", Static).update(
            Text(f"  {attribution} " if attribution else "", style=MUTED, no_wrap=True))

    # -- actions ---------------------------------------------------------------

    def _settings_changed(self, message: str) -> None:
        cfg = self.service.config
        self.query_one(RadarView).set_data(range_km=self._range_km(), radius_km=cfg.radius_km)
        self._log(message, AMBER)
        self._render_chrome()

    def action_radius_up(self) -> None:
        r = float(self.service.config.radius_km)
        new = 1.0 if r < 1.0 else r + (5.0 if r >= 20.0 else 1.0)
        self.service.set_radius(min(RADIUS_MAX_KM, new))
        self._settings_changed(t("event.radius_changed", self.lang,
                                 radius=format_km(self.service.config.radius_km)))

    def action_radius_down(self) -> None:
        r = float(self.service.config.radius_km)
        new = RADIUS_MIN_KM if r <= 1.0 else r - (5.0 if r > 20.0 else 1.0)
        self.service.set_radius(max(RADIUS_MIN_KM, new))
        self._settings_changed(t("event.radius_changed", self.lang,
                                 radius=format_km(self.service.config.radius_km)))

    def action_range_up(self) -> None:
        self.service.set_range(min(RANGE_MAX_KM, self._range_km() + 10.0))
        self._settings_changed(t("event.range_changed", self.lang, range=format_km(self._range_km())))

    def action_range_down(self) -> None:
        cfg = self.service.config
        self.service.set_range(max(float(cfg.radius_km), self._range_km() - 10.0))
        self._settings_changed(t("event.range_changed", self.lang, range=format_km(self._range_km())))

    def action_toggle_view(self) -> None:
        radar = self.query_one(RadarView)
        radar.view = "sky" if radar.view == "top" else "top"

    def action_toggle_mute(self) -> None:
        self.muted = not self.muted
        notifier = getattr(self.service, "notifier", None)
        if notifier is not None:
            try:
                notifier.muted = self.muted
            except AttributeError:
                pass
        self._log(t("event.muted" if self.muted else "event.unmuted", self.lang), AMBER)
        self._render_chrome()

    def action_refresh(self) -> None:
        self.poll_now()

    def action_help(self) -> None:
        if not isinstance(self.screen, HelpScreen):
            self.push_screen(HelpScreen(self.lang))

    def action_choose_language(self) -> None:
        if not isinstance(self.screen, (HelpScreen, LanguageScreen)):
            self.push_screen(LanguageScreen(self.lang), self._language_chosen)

    def _language_chosen(self, code: str | None) -> None:
        if code is not None:
            self.set_language(code)

    def set_language(self, code: str) -> None:
        """Switch the interface language; the current language changes nothing."""
        code = normalize_lang(code)
        if code == self.lang:
            return
        self.lang = code
        cfg = getattr(self.service, "config", None)
        if cfg is not None:
            try:
                cfg.lang = code  # notifications follow the new language
            except AttributeError:
                pass

        self.query_one(RadarView).lang = code

        table = self.query_one("#table", DataTable)
        table.clear(columns=True)
        self._add_columns()
        if self.snapshot is not None:
            self._rebuild_table()
        else:
            table.border_title = t("panel.aircraft", code)
        self._set_panel_titles()
        self._render_selected()
        self._render_chrome()

        self._log(t("event.lang_changed", code, name=get_language(code).native), AMBER)
        if self.on_lang_change is not None:
            try:
                self.on_lang_change(code)
            except Exception as exc:  # saving must never take the radar down
                self._log(f"{type(exc).__name__}: {exc}", RED)

    def action_quit_radar(self) -> None:
        if isinstance(self.screen, (HelpScreen, LanguageScreen)):
            self.screen.dismiss()
            return
        self._close_service()
        self.exit()

    async def action_quit(self) -> None:
        self._close_service()
        self.exit()
