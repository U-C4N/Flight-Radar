import json
from dataclasses import dataclass

import pytest

from flightradar.alerts import AlertEvent, GeofenceTracker


@dataclass
class Plane:
    icao24: str = "abc123"
    label: str = "THY1"
    distance_km: float | None = 10.0
    altitude_m: float | None = 1000.0
    bearing_deg: float | None = 90.0
    elevation_deg: float | None = 5.0
    on_ground: bool = False


def p(dist, **kw):
    return Plane(distance_km=dist, **kw)


def kinds(events):
    return [e.kind for e in events]


def test_enter_once_and_not_while_inside():
    t = GeofenceTracker(radius_km=10)
    assert t.update([p(15)], 0) == []
    ev = t.update([p(9)], 10)
    assert kinds(ev) == ["enter"]
    e = ev[0]
    assert isinstance(e, AlertEvent)
    assert e.icao24 == "abc123" and e.label == "THY1"
    assert e.ts == 10 and e.entered_at == 10 and e.exited_at is None
    assert e.distance_km == 9 and e.radius_km == 10
    assert t.inside == {"abc123"}
    assert t.update([p(5)], 20) == []
    assert t.update([p(8)], 30) == []


def test_exit_only_beyond_margin_no_flapping():
    t = GeofenceTracker(radius_km=10)  # margin 1.0
    assert kinds(t.update([p(9.9)], 0)) == ["enter"]
    for i, d in enumerate([10.5, 9.8, 10.9, 11.0, 10.2], start=1):
        assert t.update([p(d)], i) == []
    ev = t.update([p(11.2)], 10)
    assert kinds(ev) == ["exit"]
    assert ev[0].exited_at == 10 and ev[0].ts == 10
    assert ev[0].distance_km == 11.2
    assert t.inside == set()
    # back between radius and radius + margin: no new enter
    assert t.update([p(10.5)], 11) == []
    assert kinds(t.update([p(9.0)], 12)) == ["enter"]


def test_missed_updates_grace_then_exit_at_last_seen():
    t = GeofenceTracker(radius_km=10)
    t.update([p(5)], 100)
    t.update([p(4)], 110)
    assert t.update([], 120) == []
    assert t.update([], 130) == []
    ev = t.update([], 140)
    assert kinds(ev) == ["exit"]
    assert ev[0].exited_at == 110
    assert ev[0].distance_km == 4
    assert t.inside == set()
    assert t.update([], 150) == []


def test_reappearing_resets_miss_counter():
    t = GeofenceTracker(radius_km=10)
    t.update([p(5)], 0)
    assert t.update([], 1) == []
    assert t.update([], 2) == []
    assert t.update([p(6)], 3) == []
    assert t.update([], 4) == []
    assert t.update([], 5) == []
    ev = t.update([], 6)
    assert kinds(ev) == ["exit"] and ev[0].exited_at == 3


def test_ineligible_counts_as_miss():
    t = GeofenceTracker(radius_km=10)
    t.update([p(5)], 0)
    t.update([p(5, on_ground=True)], 1)
    t.update([p(None)], 2)
    ev = t.update([p(5, on_ground=True)], 3)
    assert kinds(ev) == ["exit"] and ev[0].exited_at == 0


def test_ground_ignored_unless_include_ground():
    t = GeofenceTracker(radius_km=10)
    assert t.update([p(2, on_ground=True)], 0) == []
    t2 = GeofenceTracker(radius_km=10, include_ground=True)
    assert kinds(t2.update([p(2, on_ground=True)], 0)) == ["enter"]


def test_max_altitude_filters_and_unknown_passes():
    t = GeofenceTracker(radius_km=10, max_altitude_m=3000)
    assert t.update([p(2, icao24="hi", altitude_m=5000)], 0) == []
    ev = t.update([p(2, icao24="unk", altitude_m=None), p(2, icao24="ok", altitude_m=3000)], 1)
    assert sorted(e.icao24 for e in ev) == ["ok", "unk"]
    assert t.inside == {"ok", "unk"}


def test_distance_none_not_eligible():
    t = GeofenceTracker(radius_km=10)
    assert t.update([p(None)], 0) == []


def test_set_radius_shrink_exits_next_update():
    t = GeofenceTracker(radius_km=20)
    t.update([p(10)], 0)
    t.set_radius(5)
    assert t.radius_km == 5
    ev = t.update([p(10)], 1)
    assert kinds(ev) == ["exit"]
    assert ev[0].radius_km == 5


def test_radius_attribute_settable():
    t = GeofenceTracker(radius_km=10)
    t.radius_km = 30
    assert kinds(t.update([p(25)], 0)) == ["enter"]


def test_closest_point_tracking():
    t = GeofenceTracker(radius_km=10)
    t.update([p(9, altitude_m=3000, bearing_deg=10, elevation_deg=8)], 0)
    t.update([p(3, altitude_m=1500, bearing_deg=45, elevation_deg=30)], 1)
    t.update([p(6, altitude_m=900, bearing_deg=200, elevation_deg=12)], 2)
    ev = t.update([p(12, altitude_m=500, bearing_deg=210, elevation_deg=2)], 3)
    e = ev[0]
    assert e.kind == "exit"
    assert e.min_distance_km == 3
    assert e.altitude_m == 1500 and e.bearing_deg == 45 and e.elevation_deg == 30
    assert e.distance_km == 12
    assert e.entered_at == 0 and e.exited_at == 3


def test_enter_event_carries_values_at_entry():
    t = GeofenceTracker(radius_km=10)
    e = t.update([p(7, altitude_m=2000, bearing_deg=33, elevation_deg=11)], 0)[0]
    assert e.min_distance_km == 7
    assert e.altitude_m == 2000 and e.bearing_deg == 33 and e.elevation_deg == 11


def test_to_dict_json_and_duration():
    t = GeofenceTracker(radius_km=10)
    enter = t.update([p(5)], 100.0)[0]
    d = enter.to_dict()
    json.dumps(d)
    assert d["kind"] == "enter" and "duration_s" not in d
    exit_ = t.update([p(50)], 160.5)[0]
    d = exit_.to_dict()
    assert json.loads(json.dumps(d))["duration_s"] == pytest.approx(60.5)
    assert d["exited_at"] == 160.5 and d["entered_at"] == 100.0


@pytest.mark.parametrize("radius,margin", [(1, 0.5), (5, 0.5), (10, 1.0), (100, 10.0)])
def test_default_exit_margin(radius, margin):
    t = GeofenceTracker(radius_km=radius)
    assert t.exit_margin_km == pytest.approx(margin)
    t.update([p(radius * 0.5)], 0)
    assert t.update([p(radius + margin - 0.01)], 1) == []
    assert kinds(t.update([p(radius + margin + 0.01)], 2)) == ["exit"]


def test_explicit_exit_margin():
    t = GeofenceTracker(radius_km=10, exit_margin_km=3)
    t.update([p(5)], 0)
    assert t.update([p(12.9)], 1) == []
    assert kinds(t.update([p(13.1)], 2)) == ["exit"]


def test_multiple_aircraft_independent():
    t = GeofenceTracker(radius_km=10)
    ev = t.update([p(5, icao24="a"), p(20, icao24="b")], 0)
    assert [e.icao24 for e in ev] == ["a"]
    ev = t.update([p(5, icao24="a"), p(8, icao24="b")], 1)
    assert [(e.kind, e.icao24) for e in ev] == [("enter", "b")]
