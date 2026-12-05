import json
from pathlib import Path

import pytest
import requests

from flightradar.models import FetchResult, RateLimited, SourceError
from flightradar.readsb import PROVIDERS, ReadsbClient, parse_readsb

FIXTURE = Path(__file__).parent / "fixtures" / "readsb_point.json"
NOW_S = 1764936000.0


def load_payload():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- fakes


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None, bad_json=False):
        self.status_code = status_code
        self._payload = payload if payload is not None else {"ac": [], "now": 0}
        self.headers = headers or {}
        self._bad_json = bad_json

    def json(self):
        if self._bad_json:
            raise ValueError("not json")
        return self._payload


class FakeSession:
    def __init__(self, responses=None, exc=None):
        self.responses = list(responses or [])
        self.exc = exc
        self.gets = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.gets.append({"url": url, "headers": dict(headers or {}), "timeout": timeout})
        if self.exc is not None:
            raise self.exc
        return self.responses.pop(0) if self.responses else FakeResponse()


class Clock:
    def __init__(self, t=1000.0):
        self.t = t
        self.sleeps = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv("ADSBLOL_API_KEY", raising=False)


def make_client(provider="adsbfi", responses=None, clock=None, **kw):
    clock = clock or Clock()
    session = FakeSession(responses)
    client = ReadsbClient(provider=provider, session=session, clock=clock, sleep=clock.sleep, **kw)
    return client, session, clock


# ---------------------------------------------------------------- parsing


def by_icao(aircraft):
    return {a.icao24: a for a in aircraft}


def test_parse_skips_entry_without_position():
    ac = parse_readsb(load_payload(), 0.0, "adsbfi")
    assert len(ac) == 3
    assert "4b8e11" not in by_icao(ac)


def test_parse_unit_conversions_and_fields():
    a = by_icao(parse_readsb(load_payload(), 0.0, "adsbfi"))["4bb1c5"]
    assert a.callsign == "THY4KZ"
    assert a.lat == pytest.approx(41.0712) and a.lon == pytest.approx(28.9934)
    assert a.baro_alt_m == pytest.approx(3048.0)
    assert a.geo_alt_m == pytest.approx(10350 * 0.3048)
    assert a.speed_kmh == pytest.approx(300 * 1.852)
    assert a.vertical_rate_ms == pytest.approx(-1000 * 0.3048 / 60)
    assert a.track_deg == pytest.approx(87.5)
    assert a.squawk == "4521"
    assert a.category == "A3"
    assert a.registration == "TC-JTJ"
    assert a.type_code == "A321"
    assert a.on_ground is False


def test_parse_ground():
    a = by_icao(parse_readsb(load_payload(), 0.0, "adsbfi"))["4baa01"]
    assert a.on_ground is True
    assert a.baro_alt_m == 0
    assert a.geo_alt_m is None
    assert a.vertical_rate_ms is None


def test_parse_non_icao_hex():
    a = by_icao(parse_readsb(load_payload(), 0.0, "adsbfi"))["2a3f01"]
    assert a.callsign is None
    assert a.baro_alt_m == pytest.approx(1500 * 0.3048)
    assert a.registration is None and a.type_code is None


def test_parse_last_contact_from_now_and_seen():
    ac = by_icao(parse_readsb(load_payload(), 5.0, "adsbfi"))
    assert ac["4bb1c5"].last_contact == pytest.approx(NOW_S - 0.2)
    assert ac["2a3f01"].last_contact == pytest.approx(NOW_S - 4.5)


def test_parse_last_contact_falls_back_to_fetched_at():
    payload = {"ac": [{"hex": "abc123", "lat": 1.0, "lon": 2.0, "seen": 3.0}]}
    (a,) = parse_readsb(payload, 100.0, "adsblol")
    assert a.last_contact == pytest.approx(97.0)


@pytest.mark.parametrize("source", ["adsbfi", "adsblol"])
def test_parse_sets_source(source):
    ac = parse_readsb(load_payload(), 0.0, source)
    assert ac and all(a.source == source for a in ac)


def test_parse_tolerates_bad_types_and_empty():
    payload = {"ac": [{"hex": "ABC123", "lat": "x", "lon": 2.0},
                      {"hex": "def456", "lat": 1.0, "lon": 2.0, "alt_baro": "weird", "gs": None,
                       "flight": 42, "seen": "?"},
                      "junk", {"lat": 1.0, "lon": 2.0}]}
    (a,) = parse_readsb(payload, 10.0, "adsbfi")
    assert a.icao24 == "def456"
    assert a.baro_alt_m is None and a.speed_kmh is None and a.callsign is None
    assert a.on_ground is False
    assert parse_readsb({"ac": None}, 0.0, "adsbfi") == []
    assert parse_readsb({}, 0.0, "adsbfi") == []


def test_parse_lowercases_hex():
    (a,) = parse_readsb({"ac": [{"hex": "4BB1C5", "lat": 1.0, "lon": 2.0}]}, 0.0, "adsbfi")
    assert a.icao24 == "4bb1c5"


# ---------------------------------------------------------------- providers


def test_providers_facts():
    assert set(PROVIDERS) == {"adsbfi", "adsblol"}
    fi, lol = PROVIDERS["adsbfi"], PROVIDERS["adsblol"]
    assert fi["max_nm"] == 250 and lol["max_nm"] == 250
    assert fi["min_interval_s"] == 1.0
    assert lol["min_interval_s"] == 180.0 and lol["min_interval_keyed_s"] == 90.0
    assert lol["key_env"] == "ADSBLOL_API_KEY" and lol["key_header"] == "x-api-key"
    assert fi["attribution"] == "Data: adsb.fi (https://adsb.fi)"
    assert lol["attribution"] == "Data: adsb.lol (ODbL)"


def test_unknown_provider():
    with pytest.raises(ValueError):
        ReadsbClient(provider="airplaneslive", session=FakeSession())


def test_adsbfi_url_radius_in_nm_rounded_up():
    client, session, _ = make_client("adsbfi", [FakeResponse(payload=load_payload())])
    client.fetch_area(41.0082, 28.9784, 15)  # 15 km = 8.1 NM -> 9
    assert session.gets[0]["url"] == "https://opendata.adsb.fi/api/v3/lat/41.0082/lon/28.9784/dist/9"
    assert session.gets[0]["headers"]["User-Agent"] == "Flight-Radar/2.0"
    assert session.gets[0]["timeout"] == 15
    assert "x-api-key" not in session.gets[0]["headers"]


def test_adsblol_url_and_cap():
    client, session, _ = make_client("adsblol")
    client.fetch_area(41.0082, 28.9784, 1000)  # 540 NM -> capped at 250
    assert session.gets[0]["url"] == "https://api.adsb.lol/v2/point/41.0082/28.9784/250"


def test_adsbfi_cap_and_exact_nm():
    client, session, clock = make_client("adsbfi")
    client.fetch_area(41.0, 29.0, 463.0)  # 250.0 NM exactly
    assert session.gets[0]["url"].endswith("/dist/250")
    client.fetch_area(41.0, 29.0, 500.0)
    assert session.gets[1]["url"].endswith("/dist/250")


def test_attribution_and_interval_properties(monkeypatch):
    fi, _, _ = make_client("adsbfi")
    assert fi.attribution == "Data: adsb.fi (https://adsb.fi)"
    assert fi.min_interval_s == 1.0
    lol, session, _ = make_client("adsblol")
    assert lol.min_interval_s == 180.0
    monkeypatch.setenv("ADSBLOL_API_KEY", "secret-key")
    keyed, session, _ = make_client("adsblol")
    assert keyed.min_interval_s == 90.0
    keyed.fetch_area(41.0, 29.0, 10)
    assert session.gets[0]["headers"]["x-api-key"] == "secret-key"
    assert "secret-key" not in repr(keyed)


# ---------------------------------------------------------------- results & rate


def test_fetch_result():
    client, _, clock = make_client("adsblol", [FakeResponse(payload=load_payload())])
    result = client.fetch_area(41.0, 29.0, 50)
    assert isinstance(result, FetchResult)
    assert result.source == "adsblol"
    assert result.fetched_at == clock.t
    assert len(result.aircraft) == 3
    assert all(a.source == "adsblol" for a in result.aircraft)


def test_first_call_does_not_sleep():
    client, _, clock = make_client("adsbfi")
    client.fetch_area(41.0, 29.0, 10)
    assert clock.sleeps == []


def test_min_interval_respected_adsbfi():
    client, session, clock = make_client("adsbfi")
    client.fetch_area(41.0, 29.0, 10)
    clock.t += 0.3
    client.fetch_area(41.0, 29.0, 10)
    assert clock.sleeps == [pytest.approx(0.7)]
    assert len(session.gets) == 2
    clock.t += 5.0
    client.fetch_area(41.0, 29.0, 10)
    assert len(clock.sleeps) == 1


def test_min_interval_respected_adsblol():
    client, _, clock = make_client("adsblol")
    client.fetch_area(41.0, 29.0, 10)
    clock.t += 30.0
    client.fetch_area(41.0, 29.0, 10)
    assert clock.sleeps == [pytest.approx(150.0)]


def test_failed_request_counts_for_interval():
    client, session, clock = make_client("adsbfi", [FakeResponse(500), FakeResponse()])
    with pytest.raises(SourceError):
        client.fetch_area(41.0, 29.0, 10)
    client.fetch_area(41.0, 29.0, 10)
    assert clock.sleeps == [pytest.approx(1.0)]


def test_429_raises_rate_limited_with_retry_after():
    client, _, _ = make_client("adsblol", [FakeResponse(429, headers={"Retry-After": "120"})])
    with pytest.raises(RateLimited) as info:
        client.fetch_area(41.0, 29.0, 10)
    assert info.value.retry_after_s == 120.0


def test_429_without_retry_after():
    client, _, _ = make_client("adsbfi", [FakeResponse(429)])
    with pytest.raises(RateLimited) as info:
        client.fetch_area(41.0, 29.0, 10)
    assert info.value.retry_after_s is None


@pytest.mark.parametrize("status", [400, 403, 500, 503])
def test_http_errors_raise_source_error(status):
    client, _, _ = make_client("adsbfi", [FakeResponse(status)])
    with pytest.raises(SourceError) as info:
        client.fetch_area(41.0, 29.0, 10)
    assert not isinstance(info.value, RateLimited)


def test_network_error_raises_source_error():
    clock = Clock()
    session = FakeSession(exc=requests.ConnectionError("boom"))
    client = ReadsbClient(session=session, clock=clock, sleep=clock.sleep)
    with pytest.raises(SourceError):
        client.fetch_area(41.0, 29.0, 10)


def test_bad_json_raises_source_error():
    client, _, _ = make_client("adsbfi", [FakeResponse(bad_json=True)])
    with pytest.raises(SourceError):
        client.fetch_area(41.0, 29.0, 10)


def test_bad_shape_raises_source_error():
    client, _, _ = make_client("adsbfi", [FakeResponse(payload=[1, 2])])
    with pytest.raises(SourceError):
        client.fetch_area(41.0, 29.0, 10)
