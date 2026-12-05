"""Shared data model for every flight data source."""

from __future__ import annotations

from dataclasses import dataclass, fields


@dataclass(slots=True)
class Aircraft:
    icao24: str                      # lower-case hex
    callsign: str | None             # stripped; None when empty
    lat: float
    lon: float
    baro_alt_m: float | None = None
    geo_alt_m: float | None = None
    on_ground: bool = False
    speed_kmh: float | None = None   # ground speed
    track_deg: float | None = None   # true track, 0 = north
    vertical_rate_ms: float | None = None
    squawk: str | None = None
    origin_country: str | None = None
    category: str | None = None      # e.g. "A3" (readsb) or OpenSky's numeric category as a string
    registration: str | None = None  # readsb "r"
    type_code: str | None = None     # readsb "t", e.g. "A321"
    last_contact: float | None = None  # Unix s
    source: str = "opensky"
    distance_km: float | None = None   # set by geo.enrich
    bearing_deg: float | None = None
    azimuth_deg: float | None = None
    elevation_deg: float | None = None

    @property
    def altitude_m(self) -> float | None:
        """Geometric altitude when known, otherwise barometric."""
        return self.geo_alt_m if self.geo_alt_m is not None else self.baro_alt_m

    @property
    def label(self) -> str:
        return self.callsign or self.icao24.upper()

    def to_dict(self) -> dict:
        data = {f.name: getattr(self, f.name) for f in fields(self)}
        data["altitude_m"] = self.altitude_m
        data["label"] = self.label
        return data


@dataclass
class FetchResult:
    aircraft: list[Aircraft]
    fetched_at: float                # Unix s, local clock
    credits_remaining: int | None = None
    credits_cost: int = 0
    source: str = "opensky"


class SourceError(Exception):
    """A data source failed (network, HTTP error, bad payload)."""


class RateLimited(SourceError):
    """The source refused the call because of a rate or credit limit."""

    def __init__(self, message: str, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s
