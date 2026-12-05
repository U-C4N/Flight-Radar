"""Geometry helpers: great-circle distances, bearings, bounding boxes and sky look angles.

Standard library only. Distances in km, heights in metres, angles in degrees.
"""

from __future__ import annotations

import math
from typing import Any

EARTH_RADIUS_KM = 6371.0088  # mean Earth radius
WGS84_A = 6378137.0  # m
WGS84_F = 1 / 298.257223563
WGS84_E2 = WGS84_F * (2 - WGS84_F)
KM_PER_NM = 1.852

_COMPASS_8 = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
_COMPASS_16 = (
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
)


def _norm_lon(lon: float) -> float:
    """Normalise a longitude to [-180, 180)."""
    return (lon + 180.0) % 360.0 - 180.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km on a sphere of mean Earth radius."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    a = min(1.0, max(0.0, a))
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial great-circle bearing in [0, 360), 0 = true north, clockwise."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    b = math.degrees(math.atan2(x, y)) % 360.0
    return 0.0 if b >= 360.0 else b


def destination_point(lat: float, lon: float, bearing_deg: float, distance_km: float) -> tuple[float, float]:
    """Point reached by travelling distance_km from (lat, lon) on the initial bearing."""
    d = distance_km / EARTH_RADIUS_KM
    p1, l1 = math.radians(lat), math.radians(lon)
    th = math.radians(bearing_deg)
    sin_p2 = math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(th)
    p2 = math.asin(min(1.0, max(-1.0, sin_p2)))
    l2 = l1 + math.atan2(
        math.sin(th) * math.sin(d) * math.cos(p1),
        math.cos(d) - math.sin(p1) * math.sin(p2),
    )
    return math.degrees(p2), _norm_lon(math.degrees(l2))


def bbox_from_radius(lat: float, lon: float, radius_km: float) -> tuple[float, float, float, float]:
    """(lamin, lomin, lamax, lomax) bounding the circle, after Matuschek.

    Only a pre-filter: callers must still filter by haversine distance.
    """
    r = radius_km / EARTH_RADIUS_KM
    lat_r = math.radians(lat)
    lat_min = lat_r - r
    lat_max = lat_r + r
    half_pi = math.pi / 2
    if lat_min > -half_pi and lat_max < half_pi:
        ratio = min(1.0, math.sin(r) / math.cos(lat_r))
        dlon = math.degrees(math.asin(ratio))
        lomin, lomax = lon - dlon, lon + dlon
        if lomin < -180.0 or lomax > 180.0:
            lomin, lomax = -180.0, 180.0
        return math.degrees(lat_min), lomin, math.degrees(lat_max), lomax
    lamin = max(-90.0, math.degrees(lat_min))
    lamax = min(90.0, math.degrees(lat_max))
    return lamin, -180.0, lamax, 180.0


def geodetic_to_ecef(lat: float, lon: float, h_m: float) -> tuple[float, float, float]:
    """WGS84 geodetic coordinates to Earth-centred Earth-fixed metres."""
    p, l = math.radians(lat), math.radians(lon)
    sp, cp = math.sin(p), math.cos(p)
    n = WGS84_A / math.sqrt(1 - WGS84_E2 * sp * sp)
    x = (n + h_m) * cp * math.cos(l)
    y = (n + h_m) * cp * math.sin(l)
    z = (n * (1 - WGS84_E2) + h_m) * sp
    return x, y, z


def azimuth_elevation(
    obs_lat: float, obs_lon: float, obs_h_m: float,
    tgt_lat: float, tgt_lon: float, tgt_h_m: float,
) -> tuple[float, float, float]:
    """(azimuth_deg [0, 360), elevation_deg [-90, 90], slant_range_km) from observer to target."""
    ox, oy, oz = geodetic_to_ecef(obs_lat, obs_lon, obs_h_m)
    tx, ty, tz = geodetic_to_ecef(tgt_lat, tgt_lon, tgt_h_m)
    dx, dy, dz = tx - ox, ty - oy, tz - oz
    p, l = math.radians(obs_lat), math.radians(obs_lon)
    sp, cp, sl, cl = math.sin(p), math.cos(p), math.sin(l), math.cos(l)
    e = -sl * dx + cl * dy
    n = -sp * cl * dx - sp * sl * dy + cp * dz
    u = cp * cl * dx + cp * sl * dy + sp * dz
    az = math.degrees(math.atan2(e, n)) % 360.0
    if az >= 360.0:
        az = 0.0
    el = math.degrees(math.atan2(u, math.hypot(e, n)))
    rng = math.sqrt(dx * dx + dy * dy + dz * dz) / 1000.0
    return az, el, rng


def compass_point(bearing_deg: float, points: int = 8) -> str:
    """Compass name for a bearing; points is 8 or 16."""
    names = _COMPASS_16 if points == 16 else _COMPASS_8
    sector = 360.0 / len(names)
    idx = int(((bearing_deg % 360.0) + sector / 2) // sector) % len(names)
    return names[idx]


def closest_approach(
    obs_lat: float, obs_lon: float, ac_lat: float, ac_lon: float,
    speed_kmh: float | None, track_deg: float | None,
) -> tuple[float, float]:
    """(minutes_to_cpa >= 0, cpa_distance_km) on a local flat east/north plane around the observer."""
    dist = haversine_km(obs_lat, obs_lon, ac_lat, ac_lon)
    if not speed_kmh or track_deg is None or dist == 0.0:
        return 0.0, dist
    b = math.radians(initial_bearing_deg(obs_lat, obs_lon, ac_lat, ac_lon))
    px, py = dist * math.sin(b), dist * math.cos(b)
    t = math.radians(track_deg)
    vx, vy = speed_kmh * math.sin(t), speed_kmh * math.cos(t)
    hours = -(px * vx + py * vy) / (vx * vx + vy * vy)
    if hours <= 0.0:
        return 0.0, dist
    cpa = math.hypot(px + vx * hours, py + vy * hours)
    return hours * 60.0, cpa


def enrich(ac: Any, obs_lat: float, obs_lon: float, obs_alt_m: float = 0.0) -> None:
    """Set distance_km, bearing_deg, azimuth_deg and elevation_deg on a duck-typed aircraft."""
    ac.distance_km = haversine_km(obs_lat, obs_lon, ac.lat, ac.lon)
    ac.bearing_deg = initial_bearing_deg(obs_lat, obs_lon, ac.lat, ac.lon)
    alt = getattr(ac, "altitude_m", None)
    if alt is None:
        ac.azimuth_deg = ac.bearing_deg
        ac.elevation_deg = None
    else:
        az, el, _ = azimuth_elevation(obs_lat, obs_lon, obs_alt_m, ac.lat, ac.lon, alt)
        ac.azimuth_deg = az
        ac.elevation_deg = el
