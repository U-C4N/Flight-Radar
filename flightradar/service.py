"""Radar service: one poll = fetch, enrich, geofence, log, notify, plan the next poll.

Shared by the TUI, the headless CLI loop and (through ``nearby``/``make_source``)
the web app. ``flightradar.readsb`` is imported lazily inside ``make_source`` so
this module imports without it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Protocol

from . import geo
from .alerts import AlertEvent, GeofenceTracker
from .i18n import UNKNOWN, compass, t
from .logbook import Logbook, iso
from .models import Aircraft, FetchResult, RateLimited
from .notify import Notification, Notifier
from .opensky import OpenSkyClient

RADIUS_MIN_KM = 0.5
RADIUS_MAX_KM = 250.0
RANGE_MAX_KM = 250.0
APPROACH_WINDOW_MIN = 10.0
MIN_INTERVAL_FLOOR_S = 10.0
DAY_S = 86400.0
ADSBLOL_KEYLESS_INTERVAL_S = 180.0
OPENSKY_ATTRIBUTION = "Data: The OpenSky Network"

# base intervals (s): (readsb, authenticated OpenSky, anonymous OpenSky)
_BASE_INTERVALS: dict[str, tuple[float, float, float]] = {
    "alert": (10.0, 15.0, 30.0),
    "near": (15.0, 30.0, 60.0),
    "idle": (30.0, 60.0, 300.0),
    "quiet": (900.0, 900.0, 900.0),
    "error": (60.0, 60.0, 60.0),
}
_RATE_LIMITED_DEFAULT_S = 600.0
_EVENT_TIME_FIELDS = ("ts", "entered_at", "exited_at")


@dataclass
class RadarConfig:
    lat: float
    lon: float
    alt_m: float = 0.0
    radius_km: float = 10.0            # alert radius, 0.5–250
    range_km: float | None = None      # radar/query range; None → min(250, max(30, 3 * radius_km))
    max_alt_m: float | None = None
    include_ground: bool = False
    source: str = "adsbfi"             # "adsbfi" | "adsblol" | "opensky"
    log_path: Path | None = None       # None → no logging
    sound: bool = True
    desktop: bool = True
    ntfy_topic: str | None = None
    lang: str = "en"                   # one of languages.LANGS
    quiet_hours: tuple[int, int] | None = None   # local hours [start, end), no polling inside

    @property
    def effective_range_km(self) -> float:
        if self.range_km is None:
            return float(min(RANGE_MAX_KM, max(30.0, 3.0 * self.radius_km)))
        return float(max(self.range_km, self.radius_km))


@dataclass
class Snapshot:
    aircraft: list[Aircraft]           # within range, sorted by distance, enriched
    inside: set[str]
    approaching: dict[str, float]      # icao24 → minutes to closest approach
    events: list[AlertEvent]
    fetched_at: float | None
    credits_remaining: int | None
    next_poll_s: float
    mode: str                          # "alert" | "near" | "idle" | "quiet" | "rate-limited" | "error"
    error: str | None = None
    source: str = ""                   # provider key of the source in use
    attribution: str = ""              # credit line to show


class AreaSource(Protocol):
    def fetch_area(self, lat: float, lon: float, range_km: float) -> FetchResult: ...


class OpenSkySource:
    """Adapter: radius → bounding box → ``OpenSkyClient.fetch_bbox``."""

    attribution: str = OPENSKY_ATTRIBUTION
    provider: str = "opensky"

    def __init__(self, client: OpenSkyClient | None = None) -> None:
        self.client = client if client is not None else OpenSkyClient.from_env()

    @property
    def authenticated(self) -> bool:
        return bool(getattr(self.client, "authenticated", False))

    @property
    def min_interval_s(self) -> float:
        return 5.0 if self.authenticated else 10.0

    def fetch_area(self, lat: float, lon: float, range_km: float) -> FetchResult:
        return self.client.fetch_bbox(*geo.bbox_from_radius(lat, lon, range_km))


def make_source(name: str) -> AreaSource:
    """Build the data source for a provider key."""
    if name == "opensky":
        return OpenSkySource(OpenSkyClient.from_env())
    if name in ("adsbfi", "adsblol"):
        from .readsb import ReadsbClient  # lazy: built by another module, optional at import

        return ReadsbClient(provider=name)
    raise ValueError(f"unknown source: {name!r} (use adsbfi, adsblol or opensky)")


def nearby(source: AreaSource, lat: float, lon: float, range_km: float, alt_m: float = 0.0) -> FetchResult:
    """Fetch, enrich every aircraft, keep those within range_km, sort by distance."""
    result = source.fetch_area(lat, lon, range_km)
    kept: list[Aircraft] = []
    for ac in result.aircraft:
        geo.enrich(ac, lat, lon, alt_m)
        if ac.distance_km is not None and ac.distance_km <= range_km:
            kept.append(ac)
    kept.sort(key=lambda a: a.distance_km)
    return replace(result, aircraft=kept)


def next_interval(*, mode: str, source: str, authenticated: bool, credits_remaining: int | None,
                  cost: int = 1, retry_after_s: float | None = None, min_interval_s: float = 0.0) -> float:
    """Seconds until the next poll (spec section 9)."""
    if source == "adsblol" and min_interval_s <= 0:
        min_interval_s = ADSBLOL_KEYLESS_INTERVAL_S  # unknown key state: assume keyless

    if mode == "rate-limited":
        result = float(retry_after_s) if retry_after_s is not None else _RATE_LIMITED_DEFAULT_S
    else:
        column = 0 if source != "opensky" else (1 if authenticated else 2)
        result = _BASE_INTERVALS.get(mode, _BASE_INTERVALS["idle"])[column]
        if source == "opensky" and credits_remaining is not None:
            calls_left = max(int(credits_remaining) // max(int(cost), 1), 1)
            floor = DAY_S / calls_left
            if mode in ("alert", "near"):
                floor /= 4.0
            result = max(result, floor)

    result = max(result, float(min_interval_s or 0.0))
    return float(max(result, MIN_INTERVAL_FLOOR_S))


def _in_quiet_hours(quiet: tuple[int, int] | None, hour: int) -> bool:
    if not quiet:
        return False
    start, end = int(quiet[0]) % 24, int(quiet[1]) % 24
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def _fmt(value: float | None, spec: str) -> str:
    return UNKNOWN if value is None else format(value, spec)


class RadarService:
    def __init__(self, config: RadarConfig, *, source: AreaSource | None = None, tracker: Any = None,
                 logbook: Any = None, notifier: Any = None, clock: Callable[[], float] = time.time) -> None:
        self.config = config
        self.source = source if source is not None else make_source(config.source)
        self.tracker = tracker if tracker is not None else GeofenceTracker(
            config.radius_km, max_altitude_m=config.max_alt_m, include_ground=config.include_ground)
        if logbook is None and config.log_path is not None:
            logbook = Logbook(config.log_path)
        self.logbook = logbook
        self.notifier = notifier if notifier is not None else Notifier(
            desktop=config.desktop, sound=config.sound, ntfy_topic=config.ntfy_topic)
        self.clock = clock
        self.last: Snapshot | None = None
        self._started = False
        self._stopped = False
        self._alerts = 0
        self._aircraft: list[Aircraft] = []
        self._fetched_at: float | None = None
        self._credits_remaining: int | None = None
        self._credits_cost = 1

    # -- source facts ----------------------------------------------------------

    @property
    def source_key(self) -> str:
        if isinstance(self.source, OpenSkySource):
            return "opensky"
        provider = getattr(self.source, "provider", None)
        return provider if isinstance(provider, str) and provider else self.config.source

    @property
    def authenticated(self) -> bool:
        return bool(getattr(self.source, "authenticated", False))

    @property
    def attribution(self) -> str:
        return str(getattr(self.source, "attribution", "") or "")

    # -- public ----------------------------------------------------------------

    def poll(self) -> Snapshot:
        now = self.clock()
        if not self._started:
            self._write_start(now)

        if _in_quiet_hours(self.config.quiet_hours, time.localtime(now).tm_hour):
            return self._finish(mode="quiet", aircraft=[], inside=set(), approaching={}, events=[])

        cfg = self.config
        try:
            result = nearby(self.source, cfg.lat, cfg.lon, cfg.effective_range_km, cfg.alt_m)
        except RateLimited as exc:
            return self._finish(mode="rate-limited", aircraft=self._aircraft,
                                inside=set(self.tracker.inside), approaching={}, events=[],
                                error=str(exc) or "rate limited", retry_after_s=exc.retry_after_s)
        except Exception as exc:  # SourceError, network errors, bad payloads: never crash the UI
            return self._finish(mode="error", aircraft=self._aircraft,
                                inside=set(self.tracker.inside), approaching={}, events=[],
                                error=str(exc) or type(exc).__name__)

        self._aircraft = result.aircraft
        self._fetched_at = result.fetched_at
        if result.credits_remaining is not None:
            self._credits_remaining = result.credits_remaining
        self._credits_cost = result.credits_cost or 1

        events = self.tracker.update(result.aircraft, now)
        by_icao = {a.icao24: a for a in result.aircraft}
        for event in events:
            self._log_event(event)
            if event.kind == "enter":
                self._alerts += 1
                self._notify(event, by_icao.get(event.icao24))

        inside = set(self.tracker.inside)
        approaching = self._approaching(result.aircraft, inside)
        if inside:
            mode = "alert"
        elif approaching or any(self._eligible(a) and a.distance_km <= 2 * cfg.radius_km
                                for a in result.aircraft):
            mode = "near"
        else:
            mode = "idle"
        return self._finish(mode=mode, aircraft=result.aircraft, inside=inside,
                            approaching=approaching, events=events)

    def set_radius(self, km: float) -> None:
        km = float(min(RADIUS_MAX_KM, max(RADIUS_MIN_KM, km)))
        self.config.radius_km = km
        if self.config.range_km is not None and self.config.range_km < km:
            self.config.range_km = km
        if hasattr(self.tracker, "set_radius"):
            self.tracker.set_radius(km)
        else:
            self.tracker.radius_km = km

    def set_range(self, km: float) -> None:
        self.config.range_km = float(min(RANGE_MAX_KM, max(self.config.radius_km, km)))

    def close(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        if self._started and self.logbook is not None:
            self.logbook.append({"kind": "stop", "ts": iso(self.clock()), "alerts": self._alerts,
                                 "radius_km": self.config.radius_km})
        closer = getattr(self.source, "close", None)
        if callable(closer):
            try:
                closer()
            except Exception:
                pass

    # -- internals -------------------------------------------------------------

    def _write_start(self, now: float) -> None:
        self._started = True
        if self.logbook is None:
            return
        cfg = self.config
        self.logbook.append({
            "kind": "start", "ts": iso(now), "lat": cfg.lat, "lon": cfg.lon,
            "radius_km": cfg.radius_km, "range_km": cfg.effective_range_km, "source": self.source_key,
        })

    def _log_event(self, event: AlertEvent) -> None:
        if self.logbook is None:
            return
        record = event.to_dict()
        for key in _EVENT_TIME_FIELDS:
            if isinstance(record.get(key), (int, float)):
                record[key] = iso(record[key])
        self.logbook.append(record)

    def _notify(self, event: AlertEvent, ac: Aircraft | None) -> None:
        if self.notifier is None:
            return
        lang = self.config.lang
        title = t("notify.title", lang, label=event.label, distance=f"{event.distance_km:.1f}")
        message = t("notify.message", lang,
                    compass=compass(event.bearing_deg, lang),
                    elevation=_fmt(event.elevation_deg, ".0f"),
                    altitude=_fmt(event.altitude_m, ".0f"),
                    speed=_fmt(ac.speed_kmh if ac is not None else None, ".0f"))
        priority = "high" if event.min_distance_km <= event.radius_km / 2 else "default"
        try:
            self.notifier.notify(Notification(title=title, message=message, priority=priority))
        except Exception:
            pass  # notifications never break polling

    def _eligible(self, ac: Aircraft) -> bool:
        if ac.distance_km is None:
            return False
        if ac.on_ground and not self.config.include_ground:
            return False
        alt = ac.altitude_m
        if self.config.max_alt_m is not None and alt is not None and alt > self.config.max_alt_m:
            return False
        return True

    def _approaching(self, aircraft: list[Aircraft], inside: set[str]) -> dict[str, float]:
        cfg = self.config
        out: dict[str, float] = {}
        for ac in aircraft:
            if ac.icao24 in inside or not self._eligible(ac) or ac.distance_km <= cfg.radius_km:
                continue
            minutes, cpa_km = geo.closest_approach(cfg.lat, cfg.lon, ac.lat, ac.lon,
                                                   ac.speed_kmh, ac.track_deg)
            if 0.0 < minutes <= APPROACH_WINDOW_MIN and cpa_km <= cfg.radius_km:
                out[ac.icao24] = minutes
        return out

    def _finish(self, *, mode: str, aircraft: list[Aircraft], inside: set[str],
                approaching: dict[str, float], events: list[AlertEvent], error: str | None = None,
                retry_after_s: float | None = None) -> Snapshot:
        source_key = self.source_key
        snap = Snapshot(
            aircraft=list(aircraft),
            inside=inside,
            approaching=approaching,
            events=events,
            fetched_at=self._fetched_at,
            credits_remaining=self._credits_remaining,
            next_poll_s=next_interval(
                mode=mode, source=source_key, authenticated=self.authenticated,
                credits_remaining=self._credits_remaining, cost=self._credits_cost,
                retry_after_s=retry_after_s,
                min_interval_s=float(getattr(self.source, "min_interval_s", 0.0) or 0.0)),
            mode=mode,
            error=error,
            source=source_key,
            attribution=self.attribution,
        )
        self.last = snap
        return snap
