"""JSONL logbook of radar sessions and alerts."""
from __future__ import annotations

import csv
import json
import time
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from pathlib import Path

CSV_FIELDS = [
    "ts", "kind", "icao24", "label", "distance_km", "min_distance_km", "altitude_m",
    "bearing_deg", "elevation_deg", "radius_km", "entered_at", "exited_at", "duration_s",
]


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(ts) -> datetime | None:
    if not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def default_log_path() -> Path:
    import platformdirs

    return Path(platformdirs.user_data_path("flightradar")) / "alerts.jsonl"


class Logbook:
    def __init__(self, path):
        self.path = Path(path)

    def append(self, record: dict) -> None:
        rec = dict(record)
        rec.setdefault("v", 1)
        rec.setdefault("ts", iso(time.time()))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()

    def records(self, since: datetime | None = None,
                kinds: Iterable[str] | None = None) -> Iterator[dict]:
        if not self.path.exists():
            return
        kindset = set(kinds) if kinds is not None else None
        if since is not None and since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        with self.path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                if kindset is not None and rec.get("kind") not in kindset:
                    continue
                if since is not None:
                    dt = _parse(rec.get("ts"))
                    if dt is None or dt < since:
                        continue
                yield rec


def summarize(records) -> dict:
    alerts = passes = 0
    aircraft: set = set()
    closest = None
    by_hour = [0] * 24
    first_ts = last_ts = None
    for rec in records:
        ts = rec.get("ts")
        if isinstance(ts, str):
            first_ts = first_ts or ts
            last_ts = ts
        kind = rec.get("kind")
        if kind in ("enter", "exit") and rec.get("icao24"):
            aircraft.add(rec["icao24"])
        if kind == "enter":
            alerts += 1
            dt = _parse(ts)
            if dt is not None:
                by_hour[dt.astimezone().hour] += 1
        elif kind == "exit":
            passes += 1
            d = rec.get("min_distance_km")
            if isinstance(d, (int, float)) and (closest is None or d < closest["min_distance_km"]):
                closest = rec
    busiest = max(range(24), key=lambda h: by_hour[h]) if alerts and any(by_hour) else None
    return {"alerts": alerts, "passes": passes, "unique_aircraft": len(aircraft),
            "closest": closest, "by_hour": by_hour, "busiest_hour": busiest,
            "first_ts": first_ts, "last_ts": last_ts}


def to_csv(records, fh) -> int:
    writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    n = 0
    for rec in records:
        if rec.get("kind") in ("enter", "exit"):
            writer.writerow({k: ("" if rec.get(k) is None else rec.get(k)) for k in CSV_FIELDS})
            n += 1
    return n
