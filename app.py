"""Flight-Radar web app on the shared flightradar core (spec section 12)."""

from __future__ import annotations

import math
import mimetypes
import os
import threading
import time
from typing import Any

from flask import Flask, jsonify, render_template, request

from flightradar import geo
from flightradar.logbook import iso
from flightradar.models import FetchResult, RateLimited, SourceError
from flightradar.service import OpenSkySource, make_source, nearby

# Windows registries sometimes map .js to text/plain, which breaks ES modules.
mimetypes.add_type("text/javascript", ".js")

app = Flask(__name__)

DEFAULT_SOURCE = "adsbfi"
DEFAULT_RADIUS_KM = 100.0
RADIUS_MIN_KM = 1.0
RADIUS_MAX_KM = 250.0
CACHE_TTL_S = 10.0

_source: Any = None
_source_lock = threading.Lock()
_cache: dict[tuple, tuple[float, FetchResult]] = {}
_cache_lock = threading.Lock()


def get_source():
    """The data source, built once from FLIGHTRADAR_SOURCE (tests monkeypatch this)."""
    global _source
    if _source is None:
        with _source_lock:
            if _source is None:
                _source = make_source(os.environ.get("FLIGHTRADAR_SOURCE") or DEFAULT_SOURCE)
    return _source


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def source_key(source) -> str:
    if isinstance(source, OpenSkySource):
        return "opensky"
    provider = getattr(source, "provider", None)
    if isinstance(provider, str) and provider:
        return provider
    return os.environ.get("FLIGHTRADAR_SOURCE") or DEFAULT_SOURCE


def refresh_seconds(source) -> int:
    """Client refresh interval the server recommends for this source."""
    key = source_key(source)
    if key == "opensky":
        return 20 if getattr(source, "authenticated", False) else 60
    if key == "adsblol":
        return int(math.ceil(float(getattr(source, "min_interval_s", 180.0) or 180.0)))
    return 15


def _fetch(source, lat: float, lon: float, radius_km: float, alt_m: float) -> FetchResult:
    """nearby() with a short shared cache per rounded (lat, lon, radius)."""
    # Never ask the source again sooner than it allows (adsb.lol: 90-180 s), at least every 10 s.
    ttl = max(CACHE_TTL_S, float(getattr(source, "min_interval_s", 0.0) or 0.0))
    key = (id(source), round(lat, 3), round(lon, 3), round(radius_km, 1), round(alt_m))
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None and now - hit[0] < ttl:
            return hit[1]
        for k in [k for k, (ts, _) in _cache.items() if now - ts >= ttl]:
            del _cache[k]
    result = nearby(source, lat, lon, radius_km, alt_m)
    with _cache_lock:
        _cache[key] = (time.monotonic(), result)
    return result


class BadRequest(ValueError):
    pass


def _number(raw: Any, name: str, default: float | None = None) -> float:
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        if default is None:
            raise BadRequest(f"missing parameter: {name}")
        return float(default)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise BadRequest(f"invalid number for {name}: {raw!r}") from None
    if not math.isfinite(value):
        raise BadRequest(f"invalid number for {name}: {raw!r}")
    return value


def _parse_point(get) -> tuple[float, float, float, float]:
    lat = _number(get("lat"), "lat")
    lon = _number(get("lon"), "lon")
    radius = _number(get("radius"), "radius", DEFAULT_RADIUS_KM)
    alt = _number(get("alt"), "alt", 0.0)
    if not -90.0 <= lat <= 90.0:
        raise BadRequest("lat must be between -90 and 90")
    if not -180.0 <= lon <= 180.0:
        raise BadRequest("lon must be between -180 and 180")
    if not RADIUS_MIN_KM <= radius <= RADIUS_MAX_KM:
        raise BadRequest(f"radius must be between {RADIUS_MIN_KM:g} and {RADIUS_MAX_KM:g} km")
    return lat, lon, radius, alt


def _source_error_response(exc: Exception):
    if isinstance(exc, RateLimited):
        return jsonify({"error": str(exc) or "rate limited", "retry_after_s": exc.retry_after_s}), 429
    return jsonify({"error": str(exc) or type(exc).__name__}), 502


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/flights", methods=["GET"])
def api_flights():
    try:
        lat, lon, radius, alt = _parse_point(request.args.get)
    except BadRequest as exc:
        return jsonify({"error": str(exc)}), 400

    source = get_source()
    try:
        result = _fetch(source, lat, lon, radius, alt)
    except SourceError as exc:
        return _source_error_response(exc)
    except Exception as exc:  # network errors and bad payloads are upstream failures
        return jsonify({"error": str(exc) or type(exc).__name__}), 502

    flights = []
    for ac in result.aircraft:
        item = ac.to_dict()
        item["compass"] = geo.compass_point(ac.bearing_deg) if ac.bearing_deg is not None else None
        flights.append(item)

    key = source_key(source)
    bbox = list(geo.bbox_from_radius(lat, lon, radius)) if key == "opensky" else None
    radius_out: float | int = int(radius) if float(radius).is_integer() else radius
    return jsonify({
        "flights": flights,
        "count": len(flights),
        "radius_km": radius_out,
        "bbox": bbox,
        "source": key,
        "attribution": str(getattr(source, "attribution", "") or ""),
        "authenticated": bool(getattr(source, "authenticated", False)),
        "credits_remaining": result.credits_remaining,
        "refresh_s": refresh_seconds(source),
        "fetched_at": iso(result.fetched_at),
    })


# Deprecated: kept for v1.3 clients; use GET /api/flights instead.
@app.route("/get_flights", methods=["POST"])
def get_flights():
    if not request.is_json:
        return jsonify({"error": "Request must be JSON"}), 400
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request must be a JSON object"}), 400
    try:
        lat = _number(data.get("lat"), "lat", 0.0)
        lon = _number(data.get("lon"), "lon", 0.0)
        radius = _number(data.get("radius"), "radius", DEFAULT_RADIUS_KM)
    except BadRequest as exc:
        return jsonify({"error": str(exc)}), 400
    lat = max(-90.0, min(90.0, lat))
    lon = max(-180.0, min(180.0, lon))
    radius = max(RADIUS_MIN_KM, min(RADIUS_MAX_KM, radius))

    try:
        result = _fetch(get_source(), lat, lon, radius, 0.0)
    except SourceError as exc:
        return _source_error_response(exc)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500

    flight_data = []
    for ac in result.aircraft:
        alt = ac.baro_alt_m if ac.baro_alt_m is not None else ac.geo_alt_m
        flight_data.append({
            "icao24": ac.icao24,
            "callsign": ac.callsign or "N/A",
            "origin_country": ac.origin_country,
            "altitude": f"{alt}m" if alt else "N/A",
            "velocity": f"{round(float(ac.speed_kmh), 2)} km/h" if ac.speed_kmh else "N/A",
            "true_track": f"{ac.track_deg}°" if ac.track_deg else "N/A",
            "latitude": ac.lat,
            "longitude": ac.lon,
            "progress": calculate_progress(ac.lat, ac.lon, ac.track_deg or 0),
        })
    return jsonify(flight_data)


def calculate_progress(lat, lon, heading):
    """v1.3 pseudo progress figure, kept for old clients."""
    distance_from_equator = abs(lat) / 90
    distance_from_prime_meridian = abs(lon) / 180
    heading_factor = (heading % 90) / 90
    progress = (distance_from_equator + distance_from_prime_meridian + heading_factor) / 3
    return min(round(progress * 100, 2), 100)


if __name__ == "__main__":
    app.run(debug=True)
