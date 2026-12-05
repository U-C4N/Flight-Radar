import json
from datetime import datetime

import pytest

from flightradar import geo
from flightradar.alerts import GeofenceTracker
from flightradar.logbook import Logbook
from flightradar.models import Aircraft, FetchResult, RateLimited, SourceError
from flightradar.service import (
    OpenSkySource,
    RadarConfig,
    RadarService,
    Snapshot,
    make_source,
    nearby,
    next_interval,
)

LAT, LON = 41.0, 29.0


def ac_at(icao, km_north, *, speed=None, track=None, alt=3000.0, on_ground=False, callsign=None):
    lat, lon = geo.destination_point(LAT, LON, 0.0, km_north) if km_north >= 0 else \
        geo.destination_point(LAT, LON, 180.0, -km_north)
    return Aircraft(icao24=icao, callsign=callsign, lat=lat, lon=lon, geo_alt_m=alt,
                    on_ground=on_ground, speed_kmh=speed, track_deg=track, source="fake")


def ac_east(icao, km_east, **kw):
    lat, lon = geo.destination_point(LAT, LON, 90.0, km_east)
    a = ac_at(icao, 0.0, **kw)
    a.lat, a.lon = lat, lon
    return a


class FakeSource:
    def __init__(self, frames=None, *, attribution="Data: fake", min_interval_s=0.0,
                 credits_remaining=None, credits_cost=0):
        self.frames = list(frames or [])
        self.calls = []
        self.attribution = attribution
        self.min_interval_s = min_interval_s
        self.credits_remaining = credits_remaining
        self.credits_cost = credits_cost

    def push(self, item):
        self.frames.append(item)

    def fetch_area(self, lat, lon, range_km):
        self.calls.append((lat, lon, range_km))
        item = self.frames.pop(0) if self.frames else []
        if isinstance(item, BaseException):
            raise item
        # fresh copies so enrichment never leaks between frames
        acs = [Aircraft(**{k: getattr(a, k) for k in a.__dataclass_fields__}) for a in item]
        return FetchResult(aircraft=acs, fetched_at=1000.0 + len(self.calls),
                           credits_remaining=self.credits_remaining,
                           credits_cost=self.credits_cost, source="fake")


class FakeNotifier:
    def __init__(self):
        self.sent = []
        self.muted = False

    def notify(self, n):
        self.sent.append(n)
        return {"fake": True}


class Clock:
    def __init__(self, t=None):
        # 12:00 local time: outside any quiet hours used below
        self.t = t if t is not None else datetime(2026, 12, 5, 12, 0, 0).timestamp()

    def __call__(self):
        return self.t


def make_service(tmp_path, frames=None, *, clock=None, **cfg):
    cfg.setdefault("radius_km", 10.0)
    config = RadarConfig(lat=LAT, lon=LON, log_path=tmp_path / "log.jsonl", **cfg)
    source = FakeSource(frames)
    notifier = FakeNotifier()
    logbook = Logbook(tmp_path / "log.jsonl")
    svc = RadarService(config, source=source, logbook=logbook, notifier=notifier,
                       clock=clock or Clock())
    return svc, source, notifier, logbook


def kinds(logbook):
    return [r["kind"] for r in logbook.records()]


# ---------------------------------------------------------------- config


def test_effective_range_default_and_explicit():
    assert RadarConfig(lat=0, lon=0, radius_km=5).effective_range_km == 30
    assert RadarConfig(lat=0, lon=0, radius_km=20).effective_range_km == 60
    assert RadarConfig(lat=0, lon=0, radius_km=200).effective_range_km == 250
    assert RadarConfig(lat=0, lon=0, radius_km=10, range_km=80).effective_range_km == 80


# ---------------------------------------------------------------- nearby


def test_nearby_enriches_filters_and_sorts():
    src = FakeSource([[ac_at("far", 80.0), ac_at("b", 20.0), ac_at("a", 5.0), ac_at("c", -12.0)]],
                     credits_remaining=77, credits_cost=1)
    res = nearby(src, LAT, LON, 50.0)
    assert src.calls == [(LAT, LON, 50.0)]
    assert [a.icao24 for a in res.aircraft] == ["a", "c", "b"]
    for a in res.aircraft:
        assert a.distance_km is not None and a.distance_km <= 50.0
        assert a.bearing_deg is not None and a.elevation_deg is not None
    assert res.aircraft[0].distance_km == pytest.approx(5.0, abs=0.01)
    assert res.credits_remaining == 77 and res.credits_cost == 1


# ---------------------------------------------------------------- poll


def test_first_poll_writes_start_record(tmp_path):
    svc, src, _, log = make_service(tmp_path, [[], []])
    snap = svc.poll()
    assert isinstance(snap, Snapshot)
    recs = list(log.records())
    assert [r["kind"] for r in recs] == ["start"]
    start = recs[0]
    assert start["lat"] == LAT and start["lon"] == LON
    assert start["radius_km"] == 10.0 and start["range_km"] == 30.0
    assert start["source"] == "adsbfi"
    assert start["ts"].endswith("Z")
    svc.poll()
    assert kinds(log) == ["start"]


def test_enter_then_exit(tmp_path):
    frames = [
        [ac_at("abc123", 25.0, callsign="THY7AB")],
        [ac_at("abc123", 4.2, callsign="THY7AB", speed=410.0)],
        [ac_at("abc123", 4.0, callsign="THY7AB")],
        [ac_at("abc123", 25.0, callsign="THY7AB")],
    ]
    svc, _, notifier, log = make_service(tmp_path, frames)
    s1 = svc.poll()
    assert s1.events == [] and notifier.sent == []

    s2 = svc.poll()
    assert [e.kind for e in s2.events] == ["enter"]
    assert s2.inside == {"abc123"}
    assert kinds(log) == ["start", "enter"]
    assert len(notifier.sent) == 1
    n = notifier.sent[0]
    assert "THY7AB" in n.title and "4.2" in n.title and "km" in n.title
    assert "410" in n.message and "N" in n.message
    assert n.priority == "high"  # 4.2 <= 10 / 2

    enter = [r for r in log.records() if r["kind"] == "enter"][0]
    assert enter["icao24"] == "abc123" and enter["label"] == "THY7AB"
    assert isinstance(enter["entered_at"], str) and enter["entered_at"].endswith("Z")

    s3 = svc.poll()
    assert s3.events == [] and len(notifier.sent) == 1

    s4 = svc.poll()
    assert [e.kind for e in s4.events] == ["exit"]
    assert kinds(log) == ["start", "enter", "exit"]
    assert len(notifier.sent) == 1
    assert s4.inside == set()


def test_enter_priority_default_when_not_close(tmp_path):
    svc, _, notifier, _ = make_service(tmp_path, [[ac_at("x1", 8.0)]])
    svc.poll()
    assert notifier.sent[0].priority == "default"


def test_turkish_notification(tmp_path):
    svc, _, notifier, _ = make_service(tmp_path, [[ac_east("x1", 3.0, callsign="PGT2NC")]], lang="tr")
    svc.poll()
    n = notifier.sent[0]
    assert "PGT2NC" in n.title and "3.0" in n.title
    assert n.message.startswith("D ")  # east in Turkish


def test_mode_alert_near_idle(tmp_path):
    frames = [
        [ac_at("a", 50.0)],            # idle: outside 2 x radius, not moving
        [ac_at("a", 15.0)],            # near: within 2 x radius
        [ac_at("a", 5.0)],             # alert
    ]
    svc, _, _, _ = make_service(tmp_path, frames, range_km=100.0)
    assert svc.poll().mode == "idle"
    assert svc.poll().mode == "near"
    assert svc.poll().mode == "alert"


def test_approaching_outside_aircraft(tmp_path):
    # 40 km north, flying south at 600 km/h: CPA 0 km in 4 minutes
    heading_in = ac_at("in1", 40.0, speed=600.0, track=180.0)
    heading_out = ac_at("out1", -40.0, speed=600.0, track=180.0)
    svc, _, _, _ = make_service(tmp_path, [[heading_in, heading_out]], range_km=100.0)
    snap = svc.poll()
    assert set(snap.approaching) == {"in1"}
    assert snap.approaching["in1"] == pytest.approx(4.0, abs=0.1)
    assert snap.mode == "near"
    assert snap.inside == set()


def test_approaching_ignores_far_future(tmp_path):
    # 200 km out at 600 km/h -> 20 minutes, beyond the 10-minute window
    svc, _, _, _ = make_service(tmp_path, [[ac_at("slow", 200.0, speed=600.0, track=180.0)]],
                                range_km=250.0)
    snap = svc.poll()
    assert snap.approaching == {}
    assert snap.mode == "idle"


def test_rate_limited_keeps_previous_aircraft(tmp_path):
    frames = [[ac_at("a", 20.0), ac_at("b", 5.0)], RateLimited("too many", retry_after_s=120.0)]
    svc, _, _, _ = make_service(tmp_path, frames)
    first = svc.poll()
    snap = svc.poll()
    assert snap.mode == "rate-limited"
    assert [a.icao24 for a in snap.aircraft] == [a.icao24 for a in first.aircraft]
    assert snap.next_poll_s == 120.0
    assert snap.error
    assert snap.inside == {"b"}


def test_rate_limited_without_retry_after(tmp_path):
    svc, _, _, _ = make_service(tmp_path, [RateLimited("no header")])
    snap = svc.poll()
    assert snap.mode == "rate-limited" and snap.next_poll_s == 600.0
    assert snap.aircraft == []


def test_source_error_keeps_previous_aircraft(tmp_path):
    frames = [[ac_at("a", 20.0)], SourceError("HTTP 502")]
    svc, _, _, _ = make_service(tmp_path, frames)
    svc.poll()
    snap = svc.poll()
    assert snap.mode == "error"
    assert "HTTP 502" in snap.error
    assert [a.icao24 for a in snap.aircraft] == ["a"]
    assert snap.next_poll_s == 60.0


def test_unexpected_exception_is_error_mode(tmp_path):
    svc, _, _, _ = make_service(tmp_path, [ConnectionError("network down")])
    snap = svc.poll()
    assert snap.mode == "error" and "network down" in snap.error


def test_quiet_hours_skip_fetch(tmp_path):
    clock = Clock(datetime(2026, 12, 5, 2, 30, 0).timestamp())  # 02:30 local
    svc, src, notifier, log = make_service(tmp_path, [[ac_at("a", 1.0)]], clock=clock,
                                           quiet_hours=(23, 7))
    snap = svc.poll()
    assert snap.mode == "quiet"
    assert src.calls == []
    assert snap.next_poll_s == 900.0
    assert notifier.sent == []
    assert kinds(log) == ["start"]

    clock.t = datetime(2026, 12, 5, 7, 0, 0).timestamp()  # end hour is exclusive
    snap = svc.poll()
    assert snap.mode == "alert"
    assert len(src.calls) == 1


def test_quiet_hours_same_day_window(tmp_path):
    clock = Clock(datetime(2026, 12, 5, 13, 0, 0).timestamp())
    svc, src, _, _ = make_service(tmp_path, [[]], clock=clock, quiet_hours=(12, 14))
    assert svc.poll().mode == "quiet"
    clock.t = datetime(2026, 12, 5, 14, 0, 0).timestamp()
    assert svc.poll().mode == "idle"


def test_set_radius_clamps_and_updates_tracker(tmp_path):
    svc, _, _, _ = make_service(tmp_path)
    svc.set_radius(0.1)
    assert svc.config.radius_km == 0.5 and svc.tracker.radius_km == 0.5
    svc.set_radius(999)
    assert svc.config.radius_km == 250.0 and svc.tracker.radius_km == 250.0
    svc.set_radius(15)
    assert svc.config.radius_km == 15.0 and svc.tracker.radius_km == 15.0


def test_set_range_clamps(tmp_path):
    svc, src, _, _ = make_service(tmp_path, [[]], radius_km=20.0)
    svc.set_range(5)
    assert svc.config.range_km == 20.0
    svc.set_range(1000)
    assert svc.config.range_km == 250.0
    svc.set_range(120)
    assert svc.config.effective_range_km == 120.0
    svc.poll()
    assert src.calls[-1][2] == 120.0


def test_close_writes_one_stop_record(tmp_path):
    svc, _, _, log = make_service(tmp_path, [[]])
    svc.poll()
    svc.close()
    svc.close()
    assert kinds(log) == ["start", "stop"]


def test_snapshot_fields(tmp_path):
    svc, _, _, _ = make_service(tmp_path, [[ac_at("a", 3.0)]])
    snap = svc.poll()
    assert snap.attribution == "Data: fake"
    assert snap.source == "adsbfi"
    assert snap.fetched_at == 1001.0
    assert snap.next_poll_s == 10.0
    assert svc.last is snap


def test_default_collaborators(tmp_path, monkeypatch):
    config = RadarConfig(lat=LAT, lon=LON, radius_km=12.0, max_alt_m=5000.0,
                         log_path=tmp_path / "x" / "a.jsonl", sound=False, ntfy_topic="t")
    svc = RadarService(config, source=FakeSource())
    assert isinstance(svc.tracker, GeofenceTracker)
    assert svc.tracker.radius_km == 12.0 and svc.tracker.max_altitude_m == 5000.0
    assert isinstance(svc.logbook, Logbook)
    assert svc.notifier.sound is False and svc.notifier.ntfy_topic == "t"
    no_log = RadarService(RadarConfig(lat=LAT, lon=LON), source=FakeSource())
    assert no_log.logbook is None
    no_log.poll()
    no_log.close()


# ---------------------------------------------------------------- next_interval


@pytest.mark.parametrize("mode,adsbfi,auth,anon", [
    ("alert", 10, 15, 30),
    ("near", 15, 30, 60),
    ("idle", 30, 60, 300),
    ("quiet", 900, 900, 900),
    ("error", 60, 60, 60),
])
def test_next_interval_base(mode, adsbfi, auth, anon):
    assert next_interval(mode=mode, source="adsbfi", authenticated=False, credits_remaining=None) == adsbfi
    assert next_interval(mode=mode, source="opensky", authenticated=True, credits_remaining=None) == auth
    assert next_interval(mode=mode, source="opensky", authenticated=False, credits_remaining=None) == anon


def test_next_interval_rate_limited():
    assert next_interval(mode="rate-limited", source="opensky", authenticated=False,
                         credits_remaining=0, retry_after_s=321.0) == 321.0
    assert next_interval(mode="rate-limited", source="adsbfi", authenticated=False,
                         credits_remaining=None) == 600.0


def test_next_interval_adsblol_min_interval():
    assert next_interval(mode="alert", source="adsblol", authenticated=False,
                         credits_remaining=None, min_interval_s=180.0) == 180.0
    assert next_interval(mode="alert", source="adsblol", authenticated=False,
                         credits_remaining=None, min_interval_s=90.0) == 90.0
    # adsblol without a known min interval is treated as keyless
    assert next_interval(mode="alert", source="adsblol", authenticated=False,
                         credits_remaining=None) == 180.0
    assert next_interval(mode="quiet", source="adsblol", authenticated=False,
                         credits_remaining=None, min_interval_s=180.0) == 900.0


def test_next_interval_min_interval_general():
    assert next_interval(mode="alert", source="adsbfi", authenticated=False,
                         credits_remaining=None, min_interval_s=45.0) == 45.0


def test_next_interval_credit_floor():
    # anonymous, 400 credits, cost 1: 86400 / 400 = 216 s
    assert next_interval(mode="idle", source="opensky", authenticated=False,
                         credits_remaining=400) == 300  # base wins
    assert next_interval(mode="idle", source="opensky", authenticated=False,
                         credits_remaining=200) == pytest.approx(432.0)
    # alert / near divide the floor by 4
    assert next_interval(mode="alert", source="opensky", authenticated=False,
                         credits_remaining=200) == pytest.approx(108.0)
    assert next_interval(mode="near", source="opensky", authenticated=True,
                         credits_remaining=200) == pytest.approx(108.0)
    # cost 2 halves the number of calls left
    assert next_interval(mode="idle", source="opensky", authenticated=True,
                         credits_remaining=400, cost=2) == pytest.approx(432.0)
    # plenty of credits: the base wins
    assert next_interval(mode="alert", source="opensky", authenticated=True,
                         credits_remaining=4000) == 15
    # no credits left: one day
    assert next_interval(mode="idle", source="opensky", authenticated=True,
                         credits_remaining=0) == pytest.approx(86400.0)
    # credits never affect readsb sources
    assert next_interval(mode="alert", source="adsbfi", authenticated=False,
                         credits_remaining=1) == 10


def test_next_interval_never_below_ten():
    assert next_interval(mode="rate-limited", source="adsbfi", authenticated=False,
                         credits_remaining=None, retry_after_s=1.0) == 10.0
    assert next_interval(mode="rate-limited", source="adsbfi", authenticated=False,
                         credits_remaining=None, retry_after_s=0.0) == 10.0


def test_service_uses_credit_floor(tmp_path):
    config = RadarConfig(lat=LAT, lon=LON, source="opensky")
    src = FakeSource([[]], credits_remaining=200, credits_cost=1)
    src.authenticated = False
    svc = RadarService(config, source=src, notifier=FakeNotifier(), clock=Clock())
    snap = svc.poll()
    assert snap.credits_remaining == 200
    assert snap.next_poll_s == pytest.approx(432.0)


# ---------------------------------------------------------------- sources


def test_make_source_unknown():
    with pytest.raises(ValueError):
        make_source("x")


def test_make_source_opensky(monkeypatch):
    monkeypatch.delenv("OPENSKY_CLIENT_ID", raising=False)
    monkeypatch.delenv("OPENSKY_CLIENT_SECRET", raising=False)
    src = make_source("opensky")
    assert isinstance(src, OpenSkySource)
    assert src.authenticated is False
    assert src.min_interval_s == 10.0
    assert src.attribution == "Data: The OpenSky Network"


class FakeClient:
    def __init__(self, authenticated):
        self.authenticated = authenticated
        self.boxes = []

    def fetch_bbox(self, lamin, lomin, lamax, lomax):
        self.boxes.append((lamin, lomin, lamax, lomax))
        return FetchResult(aircraft=[], fetched_at=1.0, credits_remaining=10, credits_cost=1)


def test_opensky_source_uses_bbox_from_radius():
    client = FakeClient(True)
    src = OpenSkySource(client)
    assert src.authenticated is True and src.min_interval_s == 5.0
    res = src.fetch_area(LAT, LON, 100.0)
    assert client.boxes == [geo.bbox_from_radius(LAT, LON, 100.0)]
    assert res.credits_remaining == 10


def test_make_source_readsb_is_imported_lazily(monkeypatch):
    import sys
    import types

    made = []

    class FakeReadsbClient:
        def __init__(self, provider="adsbfi", **kw):
            made.append(provider)
            self.provider = provider

    fake_mod = types.ModuleType("flightradar.readsb")
    fake_mod.ReadsbClient = FakeReadsbClient
    monkeypatch.setitem(sys.modules, "flightradar.readsb", fake_mod)
    assert make_source("adsbfi").provider == "adsbfi"
    assert make_source("adsblol").provider == "adsblol"
    assert made == ["adsbfi", "adsblol"]


def test_service_module_does_not_import_readsb():
    import pathlib

    text = pathlib.Path(__file__).resolve().parents[1].joinpath("flightradar", "service.py").read_text(
        encoding="utf-8")
    top_level = [line for line in text.splitlines() if line.startswith(("import ", "from "))]
    assert not any("readsb" in line for line in top_level)
