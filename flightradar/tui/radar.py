"""RadarView: a phosphor radar scope drawn with braille dots.

Top view: the observer in the centre, north up, rings at 1/4, 1/2, 3/4 and the full
range, the alert radius as a dashed amber ring. Sky view: the zenith in the centre,
the horizon at the edge, azimuth around (north up), radial position
``(90 - elevation) / 90``. A sweep turns once every 4 s with a fading trail; blips
brighten when the sweep passes over them and then dim again.
"""

from __future__ import annotations

import math
import time
from typing import Any, Iterable

from rich.cells import cell_len
from rich.style import Style
from rich.text import Text
from textual.reactive import reactive
from textual.timer import Timer
from textual.widget import Widget

from ..i18n import t
from .braille import BrailleCanvas

# -- palette (spec section 13.1, dark theme) -----------------------------------
BG = "#0B1220"
PANEL = "#111A2E"
BORDER = "#1E2A44"
TEXT = "#E6EDF7"
MUTED = "#8A97B0"
PHOSPHOR = "#3DDC97"
PHOSPHOR_DIM = "#1F6F52"
AMBER = "#FFB547"
RED = "#FF5D5D"
CYAN = "#4CC9F0"

ALTITUDE_BANDS: tuple[tuple[float, str], ...] = (
    (1000.0, "#FF8A5B"),
    (3000.0, "#FFD166"),
    (6000.0, "#3DDC97"),
    (9000.0, "#4CC9F0"),
)
ALTITUDE_HIGH = "#A78BFA"
ALTITUDE_UNKNOWN = "#8A97B0"

SWEEP_PERIOD_S = 4.0
FRAME_S = 1 / 15          # 15 frames/s is smooth for a 4 s sweep and cheap to draw
TRAIL_STEPS = 14
TRAIL_STEP_DEG = 3.0
SKY_RINGS_DEG = (60.0, 30.0, 0.0)


def altitude_color(alt_m: float | None) -> str:
    """Blip colour for an altitude in metres (spec section 13.1 bands)."""
    if alt_m is None:
        return ALTITUDE_UNKNOWN
    for limit, color in ALTITUDE_BANDS:
        if alt_m < limit:
            return color
    return ALTITUDE_HIGH


def blend(color: str, other: str, weight: float) -> str:
    """Mix two #RRGGBB colours; ``weight`` 1 gives ``color``, 0 gives ``other``."""
    w = max(0.0, min(1.0, weight))
    a = int(color[1:], 16)
    b = int(other[1:], 16)
    parts = []
    for shift in (16, 8, 0):
        ca, cb = (a >> shift) & 0xFF, (b >> shift) & 0xFF
        parts.append(round(ca * w + cb * (1 - w)))
    return "#{:02X}{:02X}{:02X}".format(*parts)


def put_text(canvas: BrailleCanvas, col: int, row: int, s: str, color: str | None = None) -> None:
    """Write ``s`` on the canvas by terminal cell width.

    A wide character (CJK) takes its cell and the next one; the next cell holds an
    empty string so every canvas line keeps exactly ``canvas.cols`` cells. Characters
    that would cross the canvas edge are left out, and a wide character that is
    partly overwritten is removed whole.
    """
    if row < 0 or row >= canvas.rows:
        return
    grid = canvas._text[row]
    for ch in s:
        width = cell_len(ch)
        if width <= 0:
            continue
        if col + width > canvas.cols:
            break
        if col >= 0:
            for c in range(col, col + width):
                _free_cell(grid, c)
            grid[col] = (ch, color)
            for c in range(col + 1, col + width):
                grid[c] = ("", color)
        col += width


def _free_cell(grid: list, col: int) -> None:
    """Remove the whole character that covers ``col`` (no-op on an empty cell)."""
    cell = grid[col]
    if cell is None:
        return
    start = col
    while start > 0 and grid[start] is not None and grid[start][0] == "":
        start -= 1
    end = start + 1
    while end < len(grid) and grid[end] is not None and grid[end][0] == "":
        end += 1
    for c in range(start, end):
        grid[c] = None


def format_km(km: float) -> str:
    if abs(km - round(km)) < 0.05:
        return f"{round(km):d}"
    return f"{km:.1f}"


class RadarView(Widget):
    """The radar scope. Set the data attributes; the widget redraws itself."""

    DEFAULT_CSS = """
    RadarView {
        background: #0B1220;
        overflow: hidden;
    }
    """

    view: reactive[str] = reactive("top")
    range_km: reactive[float] = reactive(30.0)
    radius_km: reactive[float] = reactive(10.0)
    selected: reactive[str | None] = reactive(None)
    sweep_deg: reactive[float] = reactive(0.0)
    aircraft: reactive[list] = reactive(list, always_update=True)
    inside: reactive[set] = reactive(set, always_update=True)
    approaching: reactive[dict] = reactive(dict, always_update=True)

    def __init__(self, *, lang: str = "en", animate: bool = True, name: str | None = None,
                 id: str | None = None, classes: str | None = None) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self._lang = lang
        self._animate = bool(animate)
        self._timer: Timer | None = None
        self._t0 = time.monotonic()
        self._styles: dict[str | None, Style] = {}

    @property
    def lang(self) -> str:
        return self._lang

    @lang.setter
    def lang(self, value: str) -> None:
        """Change the scope's language: new title, letters and ring labels."""
        self._lang = value
        if self.is_mounted:
            self._update_title()
            self.refresh()

    # ``animate`` is a plain bool here (spec section 11). It shadows Widget.animate(),
    # which Textual only uses for animated scrolling; the scope never scrolls.
    @property
    def animate(self) -> bool:  # type: ignore[override]
        return self._animate

    @animate.setter
    def animate(self, value: bool) -> None:
        self._animate = bool(value)
        if self.is_mounted:
            self._sync_timer()

    # -- lifecycle -------------------------------------------------------------

    def on_mount(self) -> None:
        self._update_title()
        self._sync_timer()

    def _sync_timer(self) -> None:
        if self._animate and self._timer is None:
            self._t0 = time.monotonic() - self.sweep_deg / 360.0 * SWEEP_PERIOD_S
            self._timer = self.set_interval(FRAME_S, self._tick)
        elif not self._animate and self._timer is not None:
            self._timer.stop()
            self._timer = None

    def _tick(self) -> None:
        elapsed = time.monotonic() - self._t0
        self.sweep_deg = (elapsed / SWEEP_PERIOD_S * 360.0) % 360.0

    def watch_view(self) -> None:
        self._update_title()

    def watch_range_km(self) -> None:
        self._update_title()

    def _update_title(self) -> None:
        if self.view == "sky":
            self.border_title = f"{t('panel.radar', self.lang)} · {t('view.sky', self.lang)}"
        else:
            self.border_title = (f"{t('panel.radar', self.lang)} · {t('view.top', self.lang)} · "
                                 f"{format_km(self.range_km)} {t('unit.km', self.lang)}")

    def set_data(self, *, aircraft: Iterable[Any] | None = None, inside: set[str] | None = None,
                 approaching: dict[str, float] | None = None, range_km: float | None = None,
                 radius_km: float | None = None, selected: str | None | object = ...) -> None:
        if aircraft is not None:
            self.aircraft = list(aircraft)
        if inside is not None:
            self.inside = set(inside)
        if approaching is not None:
            self.approaching = dict(approaching)
        if range_km is not None:
            self.range_km = float(range_km)
        if radius_km is not None:
            self.radius_km = float(radius_km)
        if selected is not ...:
            self.selected = selected  # type: ignore[assignment]

    # -- rendering -------------------------------------------------------------

    def render(self) -> Text:
        canvas = self.render_canvas()
        out = Text(no_wrap=True, overflow="crop", end="")
        rows = canvas.cells()
        for i, row in enumerate(rows):
            run: list[str] = []
            run_color: str | None = None
            for ch, color in row:
                if ch == " ":
                    color = None
                if color != run_color and run:
                    out.append("".join(run), self._style(run_color))
                    run = []
                run_color = color
                run.append(ch)
            if run:
                out.append("".join(run), self._style(run_color))
            if i < len(rows) - 1:
                out.append("\n")
        return out

    def _style(self, color: str | None) -> Style:
        style = self._styles.get(color)
        if style is None:
            style = Style(color=color) if color else Style()
            self._styles[color] = style
        return style

    def render_canvas(self, cols: int | None = None, rows: int | None = None) -> BrailleCanvas:
        """Draw the scope on a fresh canvas of ``cols`` x ``rows`` cells (default: widget size)."""
        if cols is None or rows is None:
            size = self.content_size
            cols = size.width if cols is None else cols
            rows = size.height if rows is None else rows
        canvas = BrailleCanvas(cols, rows)
        if canvas.cols < 10 or canvas.rows < 5:
            return canvas
        cx = canvas.width // 2
        cy = canvas.height // 2
        radius = max(4, min(cx - 6, cy - 5))
        sky = self.view == "sky"
        lang = self.lang
        animate = self._animate

        blips = self._blips(cx, cy, radius, sky)
        blip_cells = {(int(b["x"]) >> 1, int(b["y"]) >> 2) for b in blips}

        # rings and crosshair
        if sky:
            fracs = [(90.0 - el) / 90.0 for el in SKY_RINGS_DEG]
        else:
            fracs = [0.25, 0.5, 0.75, 1.0]
        ring_color = PHOSPHOR_DIM
        faint = blend(PHOSPHOR_DIM, BG, 0.45)
        canvas.line(cx - radius, cy, cx + radius, cy, faint, dash=1)
        canvas.line(cx, cy - radius, cx, cy + radius, faint, dash=1)
        for frac in fracs:
            color = blend(PHOSPHOR, PHOSPHOR_DIM, 0.35) if frac >= 0.999 else ring_color
            canvas.circle(cx, cy, radius * frac, color)

        # sweep trail and beam
        sweep = self.sweep_deg
        for k in range(TRAIL_STEPS, 0, -1):
            ang = math.radians(sweep - k * TRAIL_STEP_DEG)
            fade = (1.0 - k / (TRAIL_STEPS + 1)) ** 1.6
            color = blend(PHOSPHOR, BG, 0.12 + 0.6 * fade)
            # start each trail line a little further out so the wedge does not
            # turn into a solid blob near the centre; older lines are dotted
            r_in = radius * (0.1 + 0.025 * k)
            s, c = math.sin(ang), math.cos(ang)
            canvas.line(cx + r_in * s, cy - r_in * c, cx + radius * s, cy - radius * c, color,
                        dash=0 if k <= TRAIL_STEPS // 3 else 1)
        beam = math.radians(sweep)
        canvas.line(cx, cy, cx + radius * math.sin(beam), cy - radius * math.cos(beam),
                    blend("#FFFFFF", PHOSPHOR, 0.25))

        # alert radius: dashed amber ring (top view)
        alert_r = None
        if not sky and self.range_km > 0:
            alert_r = radius * self.radius_km / self.range_km
            if alert_r <= radius * 1.001:
                canvas.circle(cx, cy, alert_r, AMBER, dash=2)
            else:
                alert_r = None

        # observer / zenith mark
        for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
            canvas.set(cx + dx, cy + dy, TEXT)

        # blips: dot cluster + heading tick
        for b in blips:
            x, y, color = b["x"], b["y"], b["color"]
            for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
                canvas.set(x + dx, y + dy, color)
            track = b["track"]
            if track is not None and not sky:
                tr = math.radians(track)
                for d in (2.0, 3.0, 4.0):
                    canvas.set(x + 0.5 + d * math.sin(tr), y + 0.5 - d * math.cos(tr), color)

        # -- text overlays -----------------------------------------------------
        def free(col: int, row: int, length: int) -> bool:
            if row < 0 or row >= canvas.rows or col < 0 or col + length > canvas.cols:
                return False
            return all(not canvas.has_text(c, row) and (c, row) not in blip_cells
                       for c in range(col, col + length))

        # cardinal letters just outside the outer ring
        mid_col, mid_row = cx >> 1, cy >> 2
        top_row = max(0, ((cy - radius) >> 2) - 1)
        bottom_row = min(canvas.rows - 1, ((cy + radius) >> 2) + 1)
        east_col = min(canvas.cols - 1, ((cx + radius) >> 1) + 2)
        west_col = max(0, ((cx - radius) >> 1) - 2)
        for key, col, row, color in (("N", mid_col, top_row, PHOSPHOR), ("S", mid_col, bottom_row, MUTED),
                                     ("E", east_col, mid_row, MUTED), ("W", west_col, mid_row, MUTED)):
            letter = t("compass." + key, lang)
            width = cell_len(letter)
            start = col - (width - 1) // 2 if key in ("N", "S") else (
                col if key == "E" else col - width + 1)
            start = max(0, min(start, canvas.cols - width))
            put_text(canvas, start, row, letter, color)

        # ring labels on the north-east diagonal
        label_ang = math.radians(32.0)
        for i, frac in enumerate(fracs):
            if sky:
                label = f"{SKY_RINGS_DEG[i]:.0f}°"
                if SKY_RINGS_DEG[i] <= 0:
                    continue
            else:
                label = f"{format_km(self.range_km * frac)} {t('unit.km', lang)}"
            r = radius * frac
            col = int(cx + r * math.sin(label_ang)) // 2 + 1
            row = int(cy - r * math.cos(label_ang)) // 4
            if free(col, row, cell_len(label)):
                put_text(canvas, col, row, label, blend(PHOSPHOR, PHOSPHOR_DIM, 0.3))
        if alert_r is not None:
            label = f"{format_km(self.radius_km)} {t('unit.km', lang)}"
            ang = math.radians(212.0)
            col = int(cx + alert_r * math.sin(ang)) // 2 - cell_len(label)
            row = int(cy - alert_r * math.cos(ang)) // 4
            if free(col, row, cell_len(label)):
                put_text(canvas, col, row, label, AMBER)

        # blip labels, most important first
        for b in sorted(blips, key=lambda b: b["priority"]):
            col = int(b["x"]) >> 1
            row = int(b["y"]) >> 2
            label = b["label"]
            width = cell_len(label)
            if b["selected"]:
                if 0 <= col - 1:
                    put_text(canvas, col - 1, row, "[", CYAN)
                if col + 1 < canvas.cols:
                    put_text(canvas, col + 1, row, "]", CYAN)
                right, left = col + 2, col - 2 - width
            else:
                right, left = col + 1, col - width
            if free(right, row, width):
                put_text(canvas, right, row, label, b["label_color"])
            elif free(left, row, width):
                put_text(canvas, left, row, label, b["label_color"])

        return canvas

    def _blips(self, cx: int, cy: int, radius: int, sky: bool) -> list[dict]:
        out: list[dict] = []
        rng = self.range_km if self.range_km > 0 else 1.0
        for ac in self.aircraft:
            icao = getattr(ac, "icao24", "")
            if sky:
                el = getattr(ac, "elevation_deg", None)
                az = getattr(ac, "azimuth_deg", None)
                if az is None:
                    az = getattr(ac, "bearing_deg", None)
                if el is None or az is None or el < 0:
                    continue
                r = radius * (90.0 - min(el, 90.0)) / 90.0
                ang = az
            else:
                dist = getattr(ac, "distance_km", None)
                ang = getattr(ac, "bearing_deg", None)
                if dist is None or ang is None or dist > rng:
                    continue
                r = radius * dist / rng
            rad = math.radians(ang)
            x = cx + r * math.sin(rad) - 0.5
            y = cy - r * math.cos(rad) - 0.5
            is_inside = icao in self.inside
            is_near = icao in self.approaching
            is_selected = icao == self.selected and icao != ""
            color = RED if is_inside else altitude_color(getattr(ac, "altitude_m", None))
            if self._animate:
                behind = (self.sweep_deg - ang) % 360.0
                glow = 1.0 if behind < 20.0 else max(0.5, 1.0 - (behind - 20.0) / 340.0 * 0.5)
                color = blend(color, BG, glow)
            if is_selected:
                label_color, priority = CYAN, 0
            elif is_inside:
                label_color, priority = RED, 1
            elif is_near:
                label_color, priority = AMBER, 2
            else:
                label_color, priority = MUTED, 3
            out.append({
                "x": int(math.floor(x + 0.5)), "y": int(math.floor(y + 0.5)), "color": color,
                "track": getattr(ac, "track_deg", None), "label": str(getattr(ac, "label", icao)),
                "label_color": label_color, "priority": (priority, getattr(ac, "distance_km", 0) or 0),
                "selected": is_selected,
            })
        return out
