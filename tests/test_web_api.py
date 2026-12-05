"""Tests for the Flask API in app.py (spec section 12), with a fake data source."""

from __future__ import annotations

import time

import pytest

import app as webapp
from flightradar.models import Aircraft, FetchResult, RateLimited, SourceError
from flightradar.service import OpenSkySource

LAT, LON = 41.0, 29.0

DOCUMENTED_KEYS = {
    "flights", "count", "radius_km", "bbox", "source", "attribution", "authenticated",
    "credits_remaining", "refresh_s", "fetched_at",
}


def _aircraft() -> list[Aircraft]:
    return [
        # about 55 km north
        Aircraft("aaa001", "FAR01", LAT + 0.5, LON, baro_alt_m=9000.0, speed_kmh=800.0, track_deg=90.0,
                 origin_country="Turkey"),
        # about 11 km east
        Aircraft("aaa002", "NEAR02", LAT, LON + 0.13, geo_alt_m=3000.0, speed_kmh=400.0, track_deg=180.0,
                 origin_country="Germany"),
        # about 22 km south-west
        Aircraft("aaa003", None, LAT - 0.14, LON - 0.19, baro_alt_m=None, speed_kmh=None, track_deg=None),
        # about 330 km away: beyond every radius used here
        Aircraft("aaa004", "OUT04", LAT + 3.0, LON, baro_alt_m=11000.0),
    ]


class FakeSource:
    provider = "adsbfi"
    attribution = "Data: adsb.fi (https://adsb.fi)"
    min_interval_s = 1.0

    def __init__(self, aircraft=None, error: Exception | None = None):
        self.aircraft = aircraft if aircraft is not None else _aircraft()
        self.error = error
        self.calls: list[tuple[float, float, float]] = []

    def fetch_area(self, lat, lon, range_km):
        self.calls.append((lat, lon, range_km))
        if self.error is not None:
            raise self.error
        fresh = [Aircraft(**{k: v for k, v in a.to_dict().items() if k not in ("altitude_m", "label")})
                 for a in self.aircraft]
        return FetchResult(aircraft=fresh, fetched_at=time.time(), source=self.provider)


@pytest.fixture
def fake(monkeypatch):
    source = FakeSource()
    monkeypatch.setattr(webapp, "get_source", lambda: source)
    webapp.clear_cache()
    yield source
    webapp.clear_cache()


@pytest.fixture
def client():
    return webapp.app.test_client()


def test_api_flights_documented_shape(fake, client):
    resp = client.get(f"/api/flights?lat={LAT}&lon={LON}&radius=100")
    assert resp.status_code == 200
    body = resp.get_json()
    assert DOCUMENTED_KEYS <= set(body)
    assert body["radius_km"] == 100
    assert body["source"] == "adsbfi"
    assert body["attribution"] == "Data: adsb.fi (https://adsb.fi)"
    assert body["bbox"] is None
    assert body["authenticated"] is False
    assert body["credits_remaining"] is None
    assert body["refresh_s"] == 15
    assert isinstance(body["fetched_at"], str) and body["fetched_at"].endswith("Z")
    assert body["count"] == len(body["flights"]) == 3


def test_api_flights_compass_sorted_and_within_radius(fake, client):
    body = client.get(f"/api/flights?lat={LAT}&lon={LON}&radius=100").get_json()
    flights = body["flights"]
    distances = [f["distance_km"] for f in flights]
    assert distances == sorted(distances)
    assert all(d <= 100 for d in distances)
    assert all(f["compass"] in {"N", "NE", "E", "SE", "S", "SW", "W", "NW"} for f in flights)
    assert [f["icao24"] for f in flights] == ["aaa002", "aaa003", "aaa001"]
    assert flights[0]["compass"] == "E"
    assert flights[2]["compass"] == "N"
    for key in ("label", "altitude_m", "elevation_deg", "bearing_deg"):
        assert key in flights[0]


def test_api_flights_small_radius_filters(fake, client):
    body = client.get(f"/api/flights?lat={LAT}&lon={LON}&radius=15").get_json()
    assert [f["icao24"] for f in body["flights"]] == ["aaa002"]


def test_api_flights_250_km_asks_source_for_250(fake, client):
    resp = client.get(f"/api/flights?lat={LAT}&lon={LON}&radius=250")
    assert resp.status_code == 200
    assert fake.calls[-1][2] == pytest.approx(250.0)


def test_api_flights_defaults(fake, client):
    body = client.get(f"/api/flights?lat={LAT}&lon={LON}").get_json()
    assert body["radius_km"] == 100
    assert fake.calls[-1][2] == pytest.approx(100.0)


@pytest.mark.parametrize("query", [
    "",
    f"lon={LON}",
    f"lat={LAT}",
    f"lat=abc&lon={LON}",
    f"lat=91&lon={LON}",
    f"lat={LAT}&lon=181",
    f"lat={LAT}&lon={LON}&radius=0",
    f"lat={LAT}&lon={LON}&radius=251",
    f"lat={LAT}&lon={LON}&radius=x",
    f"lat={LAT}&lon={LON}&alt=x",
    f"lat=nan&lon={LON}",
])
def test_api_flights_bad_input_400(fake, client, query):
    resp = client.get(f"/api/flights?{query}")
    assert resp.status_code == 400
    assert "error" in resp.get_json()
    assert fake.calls == []


def test_api_flights_rate_limited_429(fake, client):
    fake.error = RateLimited("too many", retry_after_s=42.0)
    resp = client.get(f"/api/flights?lat={LAT}&lon={LON}")
    assert resp.status_code == 429
    body = resp.get_json()
    assert body["retry_after_s"] == 42.0
    assert "error" in body


def test_api_flights_source_error_502(fake, client):
    fake.error = SourceError("upstream down")
    resp = client.get(f"/api/flights?lat={LAT}&lon={LON}")
    assert resp.status_code == 502
    assert "error" in resp.get_json()


def test_api_flights_cached_per_point(fake, client):
    client.get(f"/api/flights?lat={LAT}&lon={LON}&radius=100")
    client.get(f"/api/flights?lat={LAT}&lon={LON}&radius=100")
    assert len(fake.calls) == 1
    client.get(f"/api/flights?lat={LAT}&lon={LON}&radius=50")
    assert len(fake.calls) == 2


def test_api_flights_opensky_bbox_and_refresh(monkeypatch, client):
    class FakeClient:
        authenticated = False

        def __init__(self):
            self.boxes = []

        def fetch_bbox(self, lamin, lomin, lamax, lomax):
            self.boxes.append((lamin, lomin, lamax, lomax))
            return FetchResult(aircraft=_aircraft()[:2], fetched_at=time.time(), credits_remaining=399,
                               credits_cost=1)

    source = OpenSkySource(FakeClient())
    monkeypatch.setattr(webapp, "get_source", lambda: source)
    webapp.clear_cache()
    body = client.get(f"/api/flights?lat={LAT}&lon={LON}&radius=100").get_json()
    webapp.clear_cache()
    assert body["source"] == "opensky"
    assert body["attribution"] == "Data: The OpenSky Network"
    assert body["refresh_s"] == 60
    assert body["credits_remaining"] == 399
    assert len(body["bbox"]) == 4
    lamin, lomin, lamax, lomax = body["bbox"]
    assert lamin < LAT < lamax and lomin < LON < lomax


def test_refresh_seconds_policy():
    class S:
        def __init__(self, provider, min_interval_s=0.0):
            self.provider = provider
            self.min_interval_s = min_interval_s

    assert webapp.refresh_seconds(S("adsbfi", 1.0)) == 15
    assert webapp.refresh_seconds(S("adsblol", 180.0)) == 180
    assert webapp.refresh_seconds(S("adsblol", 90.0)) == 90

    class C:
        authenticated = True

    assert webapp.refresh_seconds(OpenSkySource(C())) == 20


def test_get_source_built_once_from_env(monkeypatch):
    built = []

    def fake_make_source(name):
        built.append(name)
        return FakeSource()

    monkeypatch.setattr(webapp, "make_source", fake_make_source)
    monkeypatch.setattr(webapp, "_source", None)
    monkeypatch.setenv("FLIGHTRADAR_SOURCE", "adsblol")
    first = webapp.get_source()
    second = webapp.get_source()
    assert first is second
    assert built == ["adsblol"]

    monkeypatch.setattr(webapp, "_source", None)
    monkeypatch.delenv("FLIGHTRADAR_SOURCE")
    webapp.get_source()
    assert built[-1] == "adsbfi"


def test_legacy_get_flights_shape(fake, client):
    resp = client.post("/get_flights", json={"lat": LAT, "lon": LON, "radius": 100})
    assert resp.status_code == 200
    flights = resp.get_json()
    assert isinstance(flights, list) and len(flights) == 3
    keys = {"icao24", "callsign", "origin_country", "altitude", "velocity", "true_track",
            "latitude", "longitude", "progress"}
    for f in flights:
        assert keys <= set(f)
    by_id = {f["icao24"]: f for f in flights}
    assert by_id["aaa001"]["callsign"] == "FAR01"
    assert by_id["aaa001"]["altitude"] == "9000.0m"
    assert by_id["aaa001"]["velocity"] == "800.0 km/h"
    assert by_id["aaa001"]["true_track"] == "90.0°"
    assert by_id["aaa003"]["callsign"] == "N/A"
    assert by_id["aaa003"]["altitude"] == "N/A"
    assert by_id["aaa003"]["velocity"] == "N/A"
    assert 0 <= by_id["aaa001"]["progress"] <= 100


def test_legacy_get_flights_box_from_radius(fake, client):
    client.post("/get_flights", json={"lat": LAT, "lon": LON, "radius": 250})
    assert fake.calls[-1][2] == pytest.approx(250.0)


def test_legacy_get_flights_requires_json(fake, client):
    resp = client.post("/get_flights", data="lat=1")
    assert resp.status_code == 400


def test_index_page(client):
    assert client.get("/").status_code == 200


def test_static_js_mime_type(client):
    resp = client.get("/static/js/app.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["Content-Type"]
    resp.close()
