"""Geofence alert state machine.

Emits one ``enter`` event when an aircraft comes within the alert radius and
one ``exit`` event when it leaves beyond ``radius + exit margin`` or goes
missing for more than ``grace_polls`` consecutive updates. Input objects are
duck-typed: ``icao24, label, distance_km, altitude_m, bearing_deg,
elevation_deg, on_ground``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable


@dataclass
class AlertEvent:
    kind: str                 # "enter" | "exit"
    icao24: str
    label: str
    ts: float                 # Unix s of the event
    distance_km: float        # distance at this update (exit: last seen distance)
    min_distance_km: float    # closest distance seen while inside
    altitude_m: float | None  # at closest approach
    bearing_deg: float | None
    elevation_deg: float | None
    radius_km: float
    entered_at: float
    exited_at: float | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.kind == "exit" and self.exited_at is not None:
            d["duration_s"] = self.exited_at - self.entered_at
        return d


@dataclass
class _Track:
    icao24: str
    label: str
    entered_at: float
    last_seen: float
    distance_km: float
    min_distance_km: float
    altitude_m: float | None
    bearing_deg: float | None
    elevation_deg: float | None
    misses: int = 0


class GeofenceTracker:
    def __init__(
        self,
        radius_km: float,
        exit_margin_km: float | None = None,
        grace_polls: int = 2,
        max_altitude_m: float | None = None,
        include_ground: bool = False,
    ) -> None:
        self.radius_km = float(radius_km)
        self._exit_margin_km = exit_margin_km
        self.grace_polls = grace_polls
        self.max_altitude_m = max_altitude_m
        self.include_ground = include_ground
        self._tracks: dict[str, _Track] = {}

    @property
    def exit_margin_km(self) -> float:
        if self._exit_margin_km is not None:
            return float(self._exit_margin_km)
        return max(0.5, 0.1 * self.radius_km)

    @exit_margin_km.setter
    def exit_margin_km(self, value: float | None) -> None:
        self._exit_margin_km = value

    def set_radius(self, km: float) -> None:
        self.radius_km = float(km)

    @property
    def inside(self) -> set[str]:
        return set(self._tracks)

    def _eligible(self, ac: Any) -> bool:
        if getattr(ac, "distance_km", None) is None:
            return False
        if getattr(ac, "on_ground", False) and not self.include_ground:
            return False
        alt = getattr(ac, "altitude_m", None)
        if self.max_altitude_m is not None and alt is not None and alt > self.max_altitude_m:
            return False
        return True

    def _event(self, kind: str, tr: _Track, ts: float, exited_at: float | None = None) -> AlertEvent:
        return AlertEvent(
            kind=kind,
            icao24=tr.icao24,
            label=tr.label,
            ts=ts,
            distance_km=tr.distance_km,
            min_distance_km=tr.min_distance_km,
            altitude_m=tr.altitude_m,
            bearing_deg=tr.bearing_deg,
            elevation_deg=tr.elevation_deg,
            radius_km=self.radius_km,
            entered_at=tr.entered_at,
            exited_at=exited_at,
        )

    def update(self, aircraft: Iterable[Any], now: float) -> list[AlertEvent]:
        events: list[AlertEvent] = []
        seen: set[str] = set()
        exit_limit = self.radius_km + self.exit_margin_km

        for ac in aircraft:
            if not self._eligible(ac):
                continue
            key = ac.icao24
            if key in seen:
                continue
            seen.add(key)
            dist = float(ac.distance_km)
            label = getattr(ac, "label", None) or key
            tr = self._tracks.get(key)
            if tr is None:
                if dist <= self.radius_km:
                    tr = _Track(
                        icao24=key,
                        label=label,
                        entered_at=now,
                        last_seen=now,
                        distance_km=dist,
                        min_distance_km=dist,
                        altitude_m=getattr(ac, "altitude_m", None),
                        bearing_deg=getattr(ac, "bearing_deg", None),
                        elevation_deg=getattr(ac, "elevation_deg", None),
                    )
                    self._tracks[key] = tr
                    events.append(self._event("enter", tr, now))
                continue

            tr.misses = 0
            tr.last_seen = now
            tr.distance_km = dist
            tr.label = label
            if dist < tr.min_distance_km:
                tr.min_distance_km = dist
                tr.altitude_m = getattr(ac, "altitude_m", None)
                tr.bearing_deg = getattr(ac, "bearing_deg", None)
                tr.elevation_deg = getattr(ac, "elevation_deg", None)
            if dist > exit_limit:
                del self._tracks[key]
                events.append(self._event("exit", tr, now, exited_at=now))

        for key in list(self._tracks):
            if key in seen:
                continue
            tr = self._tracks[key]
            tr.misses += 1
            if tr.misses > self.grace_polls:
                del self._tracks[key]
                events.append(self._event("exit", tr, now, exited_at=tr.last_seen))

        return events
