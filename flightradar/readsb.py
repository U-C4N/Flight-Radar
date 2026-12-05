"""Client for community ADS-B aggregators serving the readsb "ac" format (adsb.fi, adsb.lol)."""

from __future__ import annotations

import math
import os
import time
from typing import Any, Callable

import requests

from flightradar.geo import KM_PER_NM
from flightradar.models import Aircraft, FetchResult, RateLimited, SourceError

USER_AGENT = "Flight-Radar/2.0"
FT_TO_M = 0.3048
KNOTS_TO_KMH = KM_PER_NM
FPM_TO_MS = FT_TO_M / 60.0

PROVIDERS: dict[str, dict[str, Any]] = {
    "adsbfi": {
        "url": "https://opendata.adsb.fi/api/v3/lat/{lat}/lon/{lon}/dist/{dist}",
        "max_nm": 250,
        "min_interval_s": 1.0,
        "attribution": "Data: adsb.fi (https://adsb.fi)",
    },
    "adsblol": {
        "url": "https://api.adsb.lol/v2/point/{lat}/{lon}/{dist}",
        "max_nm": 250,
        "min_interval_s": 180.0,
        "min_interval_keyed_s": 90.0,
        "key_env": "ADSBLOL_API_KEY",
        "key_header": "x-api-key",
        "attribution": "Data: adsb.lol (ODbL)",
    },
}


def _float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def parse_readsb(payload: dict, fetched_at: float, source: str) -> list[Aircraft]:
    """Turn a readsb answer into Aircraft; skips entries without hex or position."""
    payload = payload if isinstance(payload, dict) else {}
    entries = payload.get("ac") or []
    now_ms = _float(payload.get("now"))
    now_s = now_ms / 1000.0 if now_ms is not None else fetched_at
    result: list[Aircraft] = []
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict):
            continue
        hex_code = _str(e.get("hex"))
        if hex_code is not None:
            hex_code = hex_code.lstrip("~").lower() or None
        lat, lon = _float(e.get("lat")), _float(e.get("lon"))
        if hex_code is None or lat is None or lon is None:
            continue

        alt_baro = e.get("alt_baro")
        on_ground = isinstance(alt_baro, str) and alt_baro.strip().lower() == "ground"
        if on_ground:
            baro_alt_m: float | None = 0.0
        else:
            feet = _float(alt_baro)
            baro_alt_m = feet * FT_TO_M if feet is not None else None
        geom = _float(e.get("alt_geom"))
        gs = _float(e.get("gs"))
        rate = _float(e.get("baro_rate"))
        seen = _float(e.get("seen"))
        if seen is None:
            seen = _float(e.get("seen_pos"))

        result.append(
            Aircraft(
                icao24=hex_code,
                callsign=_str(e.get("flight")),
                lat=lat,
                lon=lon,
                baro_alt_m=baro_alt_m,
                geo_alt_m=geom * FT_TO_M if geom is not None else None,
                on_ground=on_ground,
                speed_kmh=gs * KNOTS_TO_KMH if gs is not None else None,
                track_deg=_float(e.get("track")),
                vertical_rate_ms=rate * FPM_TO_MS if rate is not None else None,
                squawk=_str(e.get("squawk")),
                category=_str(e.get("category")),
                registration=_str(e.get("r")),
                type_code=_str(e.get("t")),
                last_contact=now_s - seen if seen is not None else None,
                source=source,
            )
        )
    return result


def radius_nm(range_km: float, max_nm: int) -> int:
    """km -> whole nautical miles, rounded up, at least 1, at most max_nm."""
    nm = math.ceil(max(float(range_km), 0.0) / KM_PER_NM - 1e-9)
    return max(1, min(int(max_nm), nm))


class ReadsbClient:
    def __init__(
        self,
        provider: str = "adsbfi",
        session: Any = None,
        timeout: float = 15,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if provider not in PROVIDERS:
            raise ValueError(f"unknown readsb provider: {provider!r}")
        self.provider = provider
        self._info = PROVIDERS[provider]
        self.session = session if session is not None else requests.Session()
        self.timeout = timeout
        self.clock = clock
        self.sleep = sleep
        key_env = self._info.get("key_env")
        self._api_key = (os.environ.get(key_env) or None) if key_env else None
        self.attribution: str = self._info["attribution"]
        if self._api_key and "min_interval_keyed_s" in self._info:
            self.min_interval_s: float = float(self._info["min_interval_keyed_s"])
        else:
            self.min_interval_s = float(self._info["min_interval_s"])
        self._last_request_at: float | None = None

    def __repr__(self) -> str:  # never show the key
        return f"ReadsbClient(provider={self.provider!r}, keyed={bool(self._api_key)})"

    def _wait_turn(self) -> None:
        if self._last_request_at is None:
            return
        wait = self.min_interval_s - (self.clock() - self._last_request_at)
        if wait > 0:
            self.sleep(wait)

    def fetch_area(self, lat: float, lon: float, range_km: float) -> FetchResult:
        url = self._info["url"].format(
            lat=f"{lat:.4f}", lon=f"{lon:.4f}", dist=radius_nm(range_km, self._info["max_nm"])
        )
        headers = {"User-Agent": USER_AGENT}
        if self._api_key:
            headers[self._info["key_header"]] = self._api_key

        self._wait_turn()
        self._last_request_at = self.clock()  # failed requests count against the limit too
        name = self.provider
        try:
            resp = self.session.get(url, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise SourceError(f"{name} request failed: {exc.__class__.__name__}") from exc

        if resp.status_code == 429:
            retry = None
            value = resp.headers.get("Retry-After") if resp.headers is not None else None
            try:
                retry = float(value) if value is not None else None
            except (TypeError, ValueError):
                retry = None
            raise RateLimited(f"{name} rate limit reached (HTTP 429)", retry_after_s=retry)
        if resp.status_code != 200:
            raise SourceError(f"{name} returned HTTP {resp.status_code}")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise SourceError(f"{name} answer is not valid JSON") from exc
        if not isinstance(payload, dict):
            raise SourceError(f"{name} answer has an unexpected shape")

        fetched_at = self.clock()
        return FetchResult(
            aircraft=parse_readsb(payload, fetched_at, name),
            fetched_at=fetched_at,
            source=name,
        )
