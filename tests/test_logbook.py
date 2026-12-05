import csv
import io
import json
from datetime import datetime, timezone

from flightradar import logbook
from flightradar.logbook import Logbook, default_log_path, iso, summarize, to_csv


def test_append_creates_parents_and_adds_fields(tmp_path):
    p = tmp_path / "a" / "b" / "log.jsonl"
    lb = Logbook(str(p))
    assert lb.path == p
    lb.append({"kind": "start", "label": "İstanbul Şehir"})
    lb.append({"kind": "stop"})
    lines = p.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert "İstanbul Şehir" in lines[0]
    rec = json.loads(lines[0])
    assert rec["v"] == 1 and rec["ts"].endswith("Z")


def test_records_skips_bad_and_filters(tmp_path):
    p = tmp_path / "log.jsonl"
    p.write_text(
        '{"v":1,"ts":"2026-12-05T10:00:00Z","kind":"enter"}\n\n'
        "not json\n"
        '{"v":1,"ts":"2026-12-05T12:00:00Z","kind":"exit"}\n'
        '{"v":1,"ts":"2026-12-05T13:00:00Z","kind":"stop"}\n',
        encoding="utf-8",
    )
    lb = Logbook(p)
    assert len(list(lb.records())) == 3
    since = datetime(2026, 12, 5, 11, tzinfo=timezone.utc)
    assert [r["kind"] for r in lb.records(since=since)] == ["exit", "stop"]
    assert [r["kind"] for r in lb.records(kinds=["enter", "exit"])] == ["enter", "exit"]
    assert [r["kind"] for r in lb.records(since=since, kinds={"exit"})] == ["exit"]


def _ts(h):
    return datetime(2026, 12, 5, h, 0, 0, tzinfo=timezone.utc)


def _sample():
    def ev(kind, icao, h, mind):
        return {"v": 1, "ts": iso(_ts(h).timestamp()), "kind": kind, "icao24": icao,
                "label": icao.upper(), "distance_km": mind + 1, "min_distance_km": mind,
                "altitude_m": 1000.0, "radius_km": 10.0}
    return [
        {"v": 1, "ts": iso(_ts(8).timestamp()), "kind": "start"},
        ev("enter", "abc", 9, 5.0),
        ev("exit", "abc", 9, 3.0),
        ev("enter", "def", 9, 7.0),
        ev("exit", "def", 10, 2.0),
        ev("enter", "abc", 11, 4.0),
        {"v": 1, "ts": iso(_ts(12).timestamp()), "kind": "stop"},
    ]


def test_summarize():
    s = summarize(_sample())
    assert s["alerts"] == 3 and s["passes"] == 2 and s["unique_aircraft"] == 2
    assert s["closest"]["icao24"] == "def" and s["closest"]["min_distance_km"] == 2.0
    assert len(s["by_hour"]) == 24 and sum(s["by_hour"]) == 3
    h9 = _ts(9).astimezone().hour
    assert s["by_hour"][h9] == 2 and s["busiest_hour"] == h9
    assert s["first_ts"] == "2026-12-05T08:00:00Z"
    assert s["last_ts"] == "2026-12-05T12:00:00Z"


def test_summarize_empty():
    s = summarize([])
    assert s == {"alerts": 0, "passes": 0, "unique_aircraft": 0, "closest": None,
                 "by_hour": [0] * 24, "busiest_hour": None, "first_ts": None, "last_ts": None}


def test_to_csv():
    fh = io.StringIO()
    n = to_csv(_sample(), fh)
    assert n == 5
    rows = list(csv.reader(io.StringIO(fh.getvalue())))
    assert len(rows) == 6
    assert "icao24" in rows[0] and "kind" in rows[0]


def test_iso():
    assert iso(_ts(18).timestamp() + 42 * 60 + 10) == "2026-12-05T18:42:10Z"


def test_default_log_path():
    p = default_log_path()
    assert p.name == "alerts.jsonl"
    assert "flightradar" in p.parent.parts or p.parent.name == "flightradar"
