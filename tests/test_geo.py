import math
from types import SimpleNamespace

import pytest

from flightradar import geo


def test_constants():
    assert geo.KM_PER_NM == 1.852
    assert geo.EARTH_RADIUS_KM == 6371.0088


def test_haversine_istanbul_ankara():
    d = geo.haversine_km(41.0082, 28.9784, 39.9334, 32.8597)
    assert abs(d - 350) <= 2


def test_haversine_zero():
    assert geo.haversine_km(10, 20, 10, 20) == pytest.approx(0.0, abs=1e-9)


def test_bearing_east():
    assert geo.initial_bearing_deg(0, 0, 0, 1) == pytest.approx(90.0)


def test_bearing_range():
    b = geo.initial_bearing_deg(0, 0, -0.001, -0.0001)
    assert 0 <= b < 360
    assert b > 180
    assert geo.initial_bearing_deg(0, 0, 1, 0) == pytest.approx(0.0)


def test_elevation_straight_up():
    az, el, rng = geo.azimuth_elevation(41, 29, 0, 41, 29, 10000)
    assert el > 89.9
    assert rng == pytest.approx(10.0, abs=0.01)


def test_elevation_100km_north():
    lat2, lon2 = geo.destination_point(41, 29, 0, 100)
    az, el, rng = geo.azimuth_elevation(41, 29, 0, lat2, lon2, 10000)
    assert az == pytest.approx(0.0, abs=0.1) or az == pytest.approx(360.0, abs=0.1)
    assert 0 <= az < 360
    assert 5.0 < el < 5.5
    assert rng == pytest.approx(100.5, abs=1.0)


def test_bbox_equator():
    lamin, lomin, lamax, lomax = geo.bbox_from_radius(0, 0, 111.195)
    for v in (lamax, lomax):
        assert v == pytest.approx(1.0, abs=0.01)
    for v in (lamin, lomin):
        assert v == pytest.approx(-1.0, abs=0.01)


def test_bbox_istanbul_250():
    lamin, lomin, lamax, lomax = geo.bbox_from_radius(41, 29, 250)
    assert (lamax - 41) == pytest.approx(2.25, abs=0.02)
    assert (41 - lamin) == pytest.approx(2.25, abs=0.02)
    assert (lomax - 29) == pytest.approx(2.98, abs=0.03)
    assert (29 - lomin) == pytest.approx(2.98, abs=0.03)


def test_bbox_reaches_pole():
    lamin, lomin, lamax, lomax = geo.bbox_from_radius(89.5, 10, 200)
    assert (lomin, lomax) == (-180, 180)
    assert lamax == 90
    lamin, lomin, lamax, lomax = geo.bbox_from_radius(-89.5, 10, 200)
    assert (lomin, lomax) == (-180, 180)
    assert lamin == -90


def test_bbox_crosses_antimeridian():
    lamin, lomin, lamax, lomax = geo.bbox_from_radius(0, 179.5, 200)
    assert (lomin, lomax) == (-180, 180)
    lamin, lomin, lamax, lomax = geo.bbox_from_radius(10, -179.8, 100)
    assert (lomin, lomax) == (-180, 180)


@pytest.mark.parametrize("lat", [-90, -89.99, -60, 0, 60, 89.99, 90])
@pytest.mark.parametrize("radius", [1, 100, 5000, 30000])
def test_bbox_latitudes_in_range(lat, radius):
    lamin, lomin, lamax, lomax = geo.bbox_from_radius(lat, 0, radius)
    assert -90 <= lamin <= lamax <= 90
    assert -180 <= lomin <= lomax <= 180


@pytest.mark.parametrize(
    "bearing,points,expected",
    [
        (0, 8, "N"), (22.4, 8, "N"), (22.6, 8, "NE"), (180, 8, "S"), (359, 8, "N"),
        (0, 16, "N"), (22.4, 16, "NNE"), (22.6, 16, "NNE"), (180, 16, "S"), (359, 16, "N"),
    ],
)
def test_compass_point(bearing, points, expected):
    assert geo.compass_point(bearing, points) == expected


def test_compass_default_is_8():
    assert geo.compass_point(90) == "E"
    assert geo.compass_point(-90) == "W"
    assert geo.compass_point(720 + 45) == "NE"


@pytest.mark.parametrize("bearing", [0, 45, 133.3, 270, 359.9])
@pytest.mark.parametrize("dist", [0.5, 15, 250, 1000])
def test_destination_roundtrip(bearing, dist):
    lat2, lon2 = geo.destination_point(41.0, 29.0, bearing, dist)
    assert geo.haversine_km(41.0, 29.0, lat2, lon2) == pytest.approx(dist, rel=1e-6, abs=1e-6)


def test_destination_normalises_longitude():
    lat2, lon2 = geo.destination_point(0, 179.9, 90, 100)
    assert -180 <= lon2 < 180


def test_closest_approach_head_on():
    lat, lon = geo.destination_point(41.0, 29.0, 0, 30)  # 30 km north
    dist = geo.haversine_km(41.0, 29.0, lat, lon)
    minutes, cpa = geo.closest_approach(41.0, 29.0, lat, lon, 600, 180)
    assert cpa == pytest.approx(0.0, abs=0.05)
    assert minutes == pytest.approx(dist / 600 * 60, rel=1e-3)


def test_closest_approach_flying_away():
    lat, lon = geo.destination_point(41.0, 29.0, 0, 30)
    dist = geo.haversine_km(41.0, 29.0, lat, lon)
    minutes, cpa = geo.closest_approach(41.0, 29.0, lat, lon, 600, 0)
    assert minutes == 0.0
    assert cpa == pytest.approx(dist, rel=1e-3)


@pytest.mark.parametrize("speed", [None, 0])
def test_closest_approach_no_speed(speed):
    lat, lon = geo.destination_point(41.0, 29.0, 90, 20)
    dist = geo.haversine_km(41.0, 29.0, lat, lon)
    minutes, cpa = geo.closest_approach(41.0, 29.0, lat, lon, speed, 270)
    assert minutes == 0.0
    assert cpa == pytest.approx(dist, rel=1e-3)


def test_closest_approach_track_none():
    minutes, cpa = geo.closest_approach(41.0, 29.0, 41.1, 29.0, 600, None)
    assert minutes == 0.0


def test_closest_approach_passing_by():
    # 30 km north, 5 km east, flying due south -> passes 5 km east of observer
    lat, lon = geo.destination_point(41.0, 29.0, 0, 30)
    lat, lon = geo.destination_point(lat, lon, 90, 5)
    minutes, cpa = geo.closest_approach(41.0, 29.0, lat, lon, 600, 180)
    assert cpa == pytest.approx(5.0, abs=0.1)
    assert minutes == pytest.approx(3.0, abs=0.05)


def test_enrich_without_altitude():
    lat, lon = geo.destination_point(41.0, 29.0, 90, 10)
    ac = SimpleNamespace(lat=lat, lon=lon, altitude_m=None)
    geo.enrich(ac, 41.0, 29.0)
    assert ac.distance_km == pytest.approx(10.0, rel=1e-4)
    assert ac.bearing_deg == pytest.approx(90.0, abs=0.1)
    assert ac.azimuth_deg == pytest.approx(90.0, abs=0.1)
    assert ac.elevation_deg is None


def test_enrich_with_altitude():
    lat, lon = geo.destination_point(41.0, 29.0, 0, 100)
    ac = SimpleNamespace(lat=lat, lon=lon, altitude_m=10000.0)
    geo.enrich(ac, 41.0, 29.0, 0.0)
    assert 5.0 < ac.elevation_deg < 5.5
    assert ac.distance_km == pytest.approx(100.0, rel=1e-4)
