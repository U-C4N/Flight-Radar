"""OpenSky Network REST client (/states/all with OAuth2 client credentials)."""

from __future__ import annotations

import os
import time
from typing import Any, Callable

import requests

from flightradar.models import Aircraft, FetchResult, RateLimited, SourceError

STATES_URL = "https://opensky-network.org/api/states/all"
TOKEN_URL = (
    "https://auth.opensky-network.org/auth/realms/opensky-network/"
    "protocol/openid-connect/token"
)
USER_AGENT = "Flight-Radar/2.0"
DAILY_CREDITS = {"anonymous": 400, "registered": 4000, "feeder": 8000}

REMAINING_HEADER = "X-Rate-Limit-Remaining"
RETRY_AFTER_HEADER = "X-Rate-Limit-Retry-After-Seconds"
TOKEN_REFRESH_MARGIN_S = 60.0
MS_TO_KMH = 3.6


def credit_cost(lamin: float, lomin: float, lamax: float, lomax: float) -> int:
    """Credits one /states/all call costs for a box, from its area in square degrees."""
    area = abs(lamax - lamin) * abs(lomax - lomin)
    if area <= 25:
        return 1
    if area <= 100:
        return 2
    if area <= 400:
        return 3
    return 4


def _float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def parse_states(payload: dict, fetched_at: float) -> list[Aircraft]:
    """Turn an OpenSky /states/all answer into Aircraft; skips states without position."""
    states = (payload or {}).get("states") or []
    result: list[Aircraft] = []
    for s in states:
        if not isinstance(s, (list, tuple)) or len(s) < 17:
            continue
        lat, lon = _float(s[6]), _float(s[5])
        icao = _str(s[0])
        if lat is None or lon is None or icao is None:
            continue
        velocity = _float(s[9])
        category = s[17] if len(s) > 17 else None
        result.append(
            Aircraft(
                icao24=icao.lower(),
                callsign=_str(s[1]),
                lat=lat,
                lon=lon,
                baro_alt_m=_float(s[7]),
                geo_alt_m=_float(s[13]),
                on_ground=bool(s[8]),
                speed_kmh=velocity * MS_TO_KMH if velocity is not None else None,
                track_deg=_float(s[10]),
                vertical_rate_ms=_float(s[11]),
                squawk=_str(s[14]),
                origin_country=_str(s[2]),
                category=str(category) if isinstance(category, int) and not isinstance(category, bool) else None,
                last_contact=_float(s[4]),
                source="opensky",
            )
        )
    return result


def _int_header(headers: Any, name: str) -> int | None:
    value = headers.get(name) if headers is not None else None
    try:
        return int(float(value)) if value is not None else None
    except (TypeError, ValueError):
        return None


def _float_header(headers: Any, name: str) -> float | None:
    value = headers.get(name) if headers is not None else None
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class OpenSkyClient:
    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        session: Any = None,
        timeout: float = 15,
        cache_ttl_s: float = 10.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.client_id = client_id or None
        self.client_secret = client_secret or None
        self.session = session if session is not None else requests.Session()
        self.timeout = timeout
        self.cache_ttl_s = cache_ttl_s
        self.clock = clock
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._cache: dict[tuple[float, float, float, float], FetchResult] = {}

    @classmethod
    def from_env(cls, **kw: Any) -> "OpenSkyClient":
        return cls(
            client_id=os.environ.get("OPENSKY_CLIENT_ID"),
            client_secret=os.environ.get("OPENSKY_CLIENT_SECRET"),
            **kw,
        )

    @property
    def authenticated(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def __repr__(self) -> str:  # never show the secret
        return f"OpenSkyClient(authenticated={self.authenticated})"

    # ------------------------------------------------------------ token

    def _get_token(self) -> str:
        now = self.clock()
        if self._token and now < self._token_expires_at - TOKEN_REFRESH_MARGIN_S:
            return self._token
        try:
            resp = self.session.post(
                TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
                headers={"User-Agent": USER_AGENT},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise SourceError(f"OpenSky token request failed: {exc.__class__.__name__}") from exc
        if resp.status_code != 200:
            raise SourceError(f"OpenSky token request failed: HTTP {resp.status_code}")
        try:
            data = resp.json()
            token = data["access_token"]
            expires_in = float(data.get("expires_in", 1800))
        except (ValueError, KeyError, TypeError) as exc:
            raise SourceError("OpenSky token answer is not valid") from exc
        self._token = token
        self._token_expires_at = now + expires_in
        return token

    def _drop_token(self) -> None:
        self._token = None
        self._token_expires_at = 0.0

    # ------------------------------------------------------------ states

    def _get_states(self, params: dict) -> Any:
        headers = {"User-Agent": USER_AGENT}
        if self.authenticated:
            headers["Authorization"] = f"Bearer {self._get_token()}"
        try:
            return self.session.get(STATES_URL, params=params, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise SourceError(f"OpenSky request failed: {exc.__class__.__name__}") from exc

    def fetch_bbox(self, lamin: float, lomin: float, lamax: float, lomax: float) -> FetchResult:
        key = (round(lamin, 3), round(lomin, 3), round(lamax, 3), round(lomax, 3))
        now = self.clock()
        cached = self._cache.get(key)
        if cached is not None and now - cached.fetched_at < self.cache_ttl_s:
            return cached

        params = {"lamin": lamin, "lomin": lomin, "lamax": lamax, "lomax": lomax, "extended": 1}
        resp = self._get_states(params)
        if resp.status_code == 401 and self.authenticated:
            self._drop_token()
            resp = self._get_states(params)

        if resp.status_code == 429:
            raise RateLimited(
                "OpenSky credits exhausted (HTTP 429)",
                retry_after_s=_float_header(resp.headers, RETRY_AFTER_HEADER),
            )
        if resp.status_code != 200:
            raise SourceError(f"OpenSky returned HTTP {resp.status_code}")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise SourceError("OpenSky answer is not valid JSON") from exc
        if not isinstance(payload, dict):
            raise SourceError("OpenSky answer has an unexpected shape")

        result = FetchResult(
            aircraft=parse_states(payload, now),
            fetched_at=now,
            credits_remaining=_int_header(resp.headers, REMAINING_HEADER),
            credits_cost=credit_cost(lamin, lomin, lamax, lomax),
            source="opensky",
        )
        # drop stale entries so the cache does not grow without bound
        self._cache = {k: v for k, v in self._cache.items() if now - v.fetched_at < self.cache_ttl_s}
        self._cache[key] = result
        return result
