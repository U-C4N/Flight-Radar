import json
from pathlib import Path

import pytest

from flightradar import opensky
from flightradar.models import Aircraft, FetchResult, RateLimited, SourceError
from flightradar.opensky import (
    DAILY_CREDITS,
    STATES_URL,
    TOKEN_URL,
    OpenSkyClient,
    credit_cost,
    parse_states,
)

FIXTURE = Path(__file__).parent / "fixtures" / "opensky_states.json"


def load_payload():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- fakes


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}
        self.text = json.dumps(self._payload)

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, get_responses=None, post_responses=None):
        self.get_responses = list(get_responses or [])
        self.post_responses = list(post_responses or [])
        self.gets = []
        self.posts = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.gets.append({"url": url, "params": params, "headers": dict(headers or {}), "timeout": timeout})
        return self.get_responses.pop(0)

    def post(self, url, data=None, headers=None, timeout=None):
        self.posts.append({"url": url, "data": data, "headers": dict(headers or {}), "timeout": timeout})
        return self.post_responses.pop(0)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def ok(payload=None, headers=None):
    return FakeResponse(200, payload if payload is not None else load_payload(), headers)


def token(value="tok1", expires_in=1800):
    return FakeResponse(200, {"access_token": value, "expires_in": expires_in, "token_type": "Bearer"})


BOX = (40.5, 28.5, 41.5, 29.5)


# ---------------------------------------------------------------- parse_states


def test_parse_states_skips_state_without_position():
    aircraft = parse_states(load_payload(), fetched_at=5.0)
    assert [a.icao24 for a in aircraft] == ["4bb1c5", "4ba9e3", "4b8463"]


def test_parse_states_conversions():
    a = parse_states(load_payload(), fetched_at=5.0)[0]
    assert a.callsign == "THY7AB"
    assert a.origin_country == "Turkey"
    assert a.lat == pytest.approx(41.1201)
    assert a.lon == pytest.approx(28.8146)
    assert a.baro_alt_m == pytest.approx(3048.0)
    assert a.geo_alt_m == pytest.approx(3124.2)
    assert a.speed_kmh == pytest.approx(120.5 * 3.6)
    assert a.track_deg == pytest.approx(245.3)
    assert a.vertical_rate_ms == pytest.approx(-6.5)
    assert a.squawk == "4521"
    assert a.category == "4"
    assert a.last_contact == pytest.approx(1764935999)
    assert a.on_ground is False
    assert a.source == "opensky"


def test_parse_states_nulls_and_ground():
    aircraft = parse_states(load_payload(), fetched_at=5.0)
    nulls = aircraft[1]
    assert nulls.baro_alt_m is None and nulls.geo_alt_m is None
    assert nulls.altitude_m is None
    assert nulls.vertical_rate_ms is None
    assert nulls.squawk is None
    ground = aircraft[2]
    assert ground.on_ground is True
    assert ground.callsign is None
    assert ground.label == "4B8463"
    assert ground.category == "17"


def test_parse_states_null_states_and_missing_category():
    assert parse_states({"time": 1, "states": None}, fetched_at=1.0) == []
    assert parse_states({}, fetched_at=1.0) == []
    state = load_payload()["states"][0][:17]
    (a,) = parse_states({"states": [state]}, fetched_at=1.0)
    assert a.category is None


def test_parse_states_lowercases_icao():
    state = load_payload()["states"][0]
    state[0] = "4BB1C5"
    (a,) = parse_states({"states": [state]}, fetched_at=1.0)
    assert a.icao24 == "4bb1c5"


# ---------------------------------------------------------------- Aircraft


def test_aircraft_altitude_label_to_dict():
    a = Aircraft(icao24="abc123", callsign=None, lat=41.0, lon=29.0, baro_alt_m=1000.0)
    assert a.altitude_m == 1000.0
    a.geo_alt_m = 1100.0
    assert a.altitude_m == 1100.0
    assert a.label == "ABC123"
    b = Aircraft(icao24="abc123", callsign="THY1", lat=41.0, lon=29.0)
    assert b.label == "THY1"
    d = a.to_dict()
    json.dumps(d)
    assert d["altitude_m"] == 1100.0
    assert d["label"] == "ABC123"
    for key in ("icao24", "callsign", "lat", "lon", "on_ground", "speed_kmh", "source",
                "distance_km", "bearing_deg", "azimuth_deg", "elevation_deg", "registration",
                "type_code", "category", "last_contact"):
        assert key in d


def test_fetch_result_defaults():
    r = FetchResult(aircraft=[], fetched_at=1.0)
    assert r.credits_remaining is None and r.credits_cost == 0 and r.source == "opensky"


def test_rate_limited_is_source_error():
    e = RateLimited("slow down", retry_after_s=30.0)
    assert isinstance(e, SourceError)
    assert e.retry_after_s == 30.0
    assert RateLimited("x").retry_after_s is None


# ---------------------------------------------------------------- fetch_bbox


def test_fetch_bbox_anonymous_params_and_headers():
    session = FakeSession([ok(headers={"X-Rate-Limit-Remaining": "397"})])
    client = OpenSkyClient(session=session, clock=Clock())
    assert client.authenticated is False
    result = client.fetch_bbox(*BOX)
    assert len(session.gets) == 1
    call = session.gets[0]
    assert call["url"] == STATES_URL
    assert call["params"] == {"lamin": 40.5, "lomin": 28.5, "lamax": 41.5, "lomax": 29.5, "extended": 1}
    assert "Authorization" not in call["headers"]
    assert call["headers"]["User-Agent"] == "Flight-Radar/2.0"
    assert call["timeout"] == 15
    assert session.posts == []
    assert result.credits_remaining == 397
    assert result.credits_cost == 1
    assert result.fetched_at == 1000.0
    assert result.source == "opensky"
    assert len(result.aircraft) == 3


def test_fetch_bbox_missing_credit_header_is_none():
    session = FakeSession([ok()])
    result = OpenSkyClient(session=session, clock=Clock()).fetch_bbox(*BOX)
    assert result.credits_remaining is None


def test_fetch_bbox_token_reused_and_renewed():
    clock = Clock()
    session = FakeSession(
        get_responses=[ok(), ok(), ok()],
        post_responses=[token("tok1", 1800), token("tok2", 1800)],
    )
    client = OpenSkyClient("id", "secret", session=session, clock=clock, cache_ttl_s=0)
    assert client.authenticated is True
    client.fetch_bbox(*BOX)
    assert len(session.posts) == 1
    post = session.posts[0]
    assert post["url"] == TOKEN_URL
    assert post["data"] == {"grant_type": "client_credentials", "client_id": "id", "client_secret": "secret"}
    assert session.gets[0]["headers"]["Authorization"] == "Bearer tok1"

    clock.t += 1000  # well inside 1800 - 60
    client.fetch_bbox(*BOX)
    assert len(session.posts) == 1
    assert session.gets[1]["headers"]["Authorization"] == "Bearer tok1"

    clock.t += 800  # 1800 s after the first token: inside the 60 s refresh window
    client.fetch_bbox(*BOX)
    assert len(session.posts) == 2
    assert session.gets[2]["headers"]["Authorization"] == "Bearer tok2"


def test_fetch_bbox_401_refreshes_token_once():
    session = FakeSession(
        get_responses=[FakeResponse(401), ok()],
        post_responses=[token("old"), token("new")],
    )
    client = OpenSkyClient("id", "secret", session=session, clock=Clock())
    result = client.fetch_bbox(*BOX)
    assert len(result.aircraft) == 3
    assert len(session.posts) == 2
    assert session.gets[1]["headers"]["Authorization"] == "Bearer new"


def test_fetch_bbox_429_raises_rate_limited():
    session = FakeSession([FakeResponse(429, headers={"X-Rate-Limit-Retry-After-Seconds": "3600"})])
    client = OpenSkyClient(session=session, clock=Clock())
    with pytest.raises(RateLimited) as info:
        client.fetch_bbox(*BOX)
    assert info.value.retry_after_s == 3600.0


def test_fetch_bbox_500_raises_source_error():
    session = FakeSession([FakeResponse(500)])
    client = OpenSkyClient(session=session, clock=Clock())
    with pytest.raises(SourceError) as info:
        client.fetch_bbox(*BOX)
    assert not isinstance(info.value, RateLimited)


def test_fetch_bbox_network_error_raises_source_error():
    import requests

    class Boom(FakeSession):
        def get(self, *a, **kw):
            raise requests.ConnectionError("down")

    client = OpenSkyClient(session=Boom(), clock=Clock())
    with pytest.raises(SourceError):
        client.fetch_bbox(*BOX)


def test_fetch_bbox_cache_within_ttl():
    clock = Clock()
    session = FakeSession([ok(), ok()])
    client = OpenSkyClient(session=session, clock=clock, cache_ttl_s=10.0)
    first = client.fetch_bbox(*BOX)
    clock.t += 5
    second = client.fetch_bbox(40.5001, 28.4999, 41.5, 29.5)  # same box at 3 decimals
    assert len(session.gets) == 1
    assert second is first
    clock.t += 6
    client.fetch_bbox(*BOX)
    assert len(session.gets) == 2


def test_from_env(monkeypatch):
    monkeypatch.setenv("OPENSKY_CLIENT_ID", "abc")
    monkeypatch.setenv("OPENSKY_CLIENT_SECRET", "xyz")
    assert OpenSkyClient.from_env(session=FakeSession()).authenticated is True
    monkeypatch.delenv("OPENSKY_CLIENT_SECRET")
    assert OpenSkyClient.from_env(session=FakeSession()).authenticated is False


# ---------------------------------------------------------------- credits


@pytest.mark.parametrize(
    "dlat, dlon, cost",
    [
        (1, 1, 1),
        (5, 5, 1),
        (5, 5.01, 2),
        (10, 10, 2),
        (10, 10.01, 3),
        (20, 20, 3),
        (20, 20.01, 4),
        (180, 360, 4),
    ],
)
def test_credit_cost_tiers(dlat, dlon, cost):
    assert credit_cost(40.0, 28.0, 40.0 + dlat, 28.0 + dlon) == cost


def test_daily_credits():
    assert DAILY_CREDITS == {"anonymous": 400, "registered": 4000, "feeder": 8000}
    assert opensky.TOKEN_URL.startswith("https://auth.opensky-network.org/")
