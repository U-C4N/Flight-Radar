"""Command line interface: ``flightradar watch | once | log | config | lang``."""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from . import __author__, __url__
from . import config as _config
from . import languages as _languages
from . import logbook as _logbook
from . import service as _service
from .i18n import UNKNOWN, compass, t
from .readsb import PROVIDERS

SOURCES = (*PROVIDERS.keys(), "opensky")
LANGS = _languages.LANGS
DEFAULT_SOURCE = "adsbfi"
DEFAULT_RADIUS_KM = 10.0

_sleep: Callable[[float], Any] = time.sleep


class UsageError(Exception):
    """Invalid input: the message goes to stderr and the command exits 2."""


# -- helpers --------------------------------------------------------------------

def _resolve_lang(arg: str | None, cfg: dict) -> str:
    """``--lang``, else the saved ``lang`` (normalised; unsupported -> English), else ``en``."""
    if arg:
        return _languages.normalize_lang(arg)
    return _languages.normalize_lang(cfg.get("lang"))


def _fmt(value: float | None, spec: str = ".0f") -> str:
    return UNKNOWN if value is None else format(value, spec)


def _float(value: Any, error_key: str, lang: str, **kw) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        raise UsageError(t(error_key, lang, **kw)) from None


def _parse_quiet_hours(text: str | None, lang: str) -> tuple[int, int] | None:
    if text is None or text == "":
        return None
    try:
        start_s, end_s = str(text).split("-", 1)
        start, end = int(start_s), int(end_s)
    except ValueError:
        raise UsageError(t("error.quiet_hours", lang)) from None
    if not (0 <= start <= 23 and 0 <= end <= 23):
        raise UsageError(t("error.quiet_hours", lang))
    return start, end


def _check_location(lat: float, lon: float, lang: str) -> None:
    if not -90.0 <= lat <= 90.0:
        raise UsageError(t("error.lat", lang))
    if not -180.0 <= lon <= 180.0:
        raise UsageError(t("error.lon", lang))


def _location(args: argparse.Namespace, cfg: dict, lang: str) -> tuple[float, float, float]:
    lat = args.lat if args.lat is not None else cfg.get("lat")
    lon = args.lon if args.lon is not None else cfg.get("lon")
    if lat is None or lon is None:
        raise UsageError(t("error.no_location", lang))
    lat = _float(lat, "error.lat", lang)
    lon = _float(lon, "error.lon", lang)
    _check_location(lat, lon, lang)
    alt = getattr(args, "alt", None)
    if alt is None:
        alt = cfg.get("alt_m", 0.0) if args.lat is None and args.lon is None else 0.0
    return lat, lon, float(alt or 0.0)


def _source(arg: str | None, cfg: dict, lang: str) -> str:
    src = arg or cfg.get("source") or DEFAULT_SOURCE
    if src not in SOURCES:
        raise UsageError(t("error.source", lang, source=src))
    return src


def _console():
    from rich.console import Console

    return Console(highlight=False, soft_wrap=False)


def _log_path_for_reading(args: argparse.Namespace, cfg: dict) -> Path:
    if getattr(args, "path", None):
        return Path(args.path)
    if cfg.get("log_path"):
        return Path(cfg["log_path"])
    return Path(_logbook.default_log_path())


# -- config key schema ----------------------------------------------------------

def _to_bool(value: str) -> bool:
    low = str(value).strip().lower()
    if low in ("1", "true", "yes", "on", "evet"):
        return True
    if low in ("0", "false", "no", "off", "hayir", "hayır"):
        return False
    raise ValueError(value)


def _to_choice(choices: Sequence[str]) -> Callable[[str], str]:
    def convert(value: str) -> str:
        if value not in choices:
            raise ValueError(value)
        return value
    return convert


def _to_lat(value: str) -> float:
    v = float(value)
    if not -90.0 <= v <= 90.0:
        raise ValueError(value)
    return v


def _to_lon(value: str) -> float:
    v = float(value)
    if not -180.0 <= v <= 180.0:
        raise ValueError(value)
    return v


def _to_radius(value: str) -> float:
    v = float(value)
    if not _service.RADIUS_MIN_KM <= v <= _service.RADIUS_MAX_KM:
        raise ValueError(value)
    return v


def _to_range(value: str) -> float:
    v = float(value)
    if not 0.0 < v <= _service.RANGE_MAX_KM:
        raise ValueError(value)
    return v


def _to_quiet(value: str) -> str:
    _parse_quiet_hours(value, "en")  # raises UsageError on bad input
    return value


def _to_str(value: str) -> str:
    return str(value)


CONFIG_KEYS: dict[str, Callable[[str], Any]] = {
    "lat": _to_lat,
    "lon": _to_lon,
    "alt_m": float,
    "radius_km": _to_radius,
    "range_km": _to_range,
    "max_alt_m": float,
    "include_ground": _to_bool,
    "source": _to_choice(SOURCES),
    "log_path": _to_str,
    "sound": _to_bool,
    "desktop": _to_bool,
    "ntfy_topic": _to_str,
    "lang": _to_choice(LANGS),
    "quiet_hours": _to_quiet,
}


# -- parser ---------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    lang = _resolve_lang(None, _config.load_config())
    parser = argparse.ArgumentParser(prog="flightradar", description=t("cli.description", lang),
                                     epilog=f"{__author__} · {__url__}")
    try:
        from . import __version__
    except ImportError:  # pragma: no cover
        __version__ = "2.0.0"
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="{watch,once,log,config,lang}")

    # watch
    w = sub.add_parser("watch", help=t("cli.watch", lang), description=t("cli.watch", lang))
    w.add_argument("--lat", type=float, help="latitude (default: saved home)")
    w.add_argument("--lon", type=float, help="longitude (default: saved home)")
    w.add_argument("--alt", type=float, metavar="M", help="observer altitude in metres")
    w.add_argument("--radius", type=float, metavar="KM", help="alert radius in km (0.5-250, default 10)")
    w.add_argument("--range", type=float, metavar="KM",
                   help="radar range in km (radius-250, default 3 x radius, at least 30)")
    w.add_argument("--max-alt", type=float, metavar="M", dest="max_alt",
                   help="ignore aircraft above this altitude (m)")
    w.add_argument("--include-ground", action="store_true", default=None,
                   help="also alert for aircraft on the ground")
    w.add_argument("--source", choices=SOURCES, help="data source (default adsbfi)")
    logs = w.add_mutually_exclusive_group()
    logs.add_argument("--log", metavar="PATH", help="alert log file (JSONL)")
    logs.add_argument("--no-log", action="store_true", help="do not write the alert log")
    w.add_argument("--no-sound", action="store_true", help="no alert sound")
    w.add_argument("--no-desktop", action="store_true", help="no desktop notification")
    w.add_argument("--ntfy", metavar="TOPIC", help="also push alerts to this ntfy.sh topic")
    w.add_argument("--quiet-hours", metavar="START-END", dest="quiet_hours",
                   help="no polling between these local hours, e.g. 23-7")
    w.add_argument("--lang", choices=LANGS, metavar="CODE",
                   help="interface language: " + ", ".join(LANGS) + " (default: saved, else en)")
    w.add_argument("--headless", action="store_true",
                   help="no TUI: print events and one status line per poll")
    w.add_argument("--save", action="store_true",
                   help="save home, radius, range, source, lang and ntfy as defaults")
    w.set_defaults(func=cmd_watch)

    # once
    o = sub.add_parser("once", help=t("cli.once", lang), description=t("cli.once", lang))
    o.add_argument("--lat", type=float)
    o.add_argument("--lon", type=float)
    o.add_argument("--range", type=float, metavar="KM")
    o.add_argument("--source", choices=SOURCES)
    o.add_argument("--json", action="store_true", help="print JSON instead of a table")
    o.add_argument("--lang", choices=LANGS, metavar="CODE")
    o.set_defaults(func=cmd_once)

    # log
    lg = sub.add_parser("log", help=t("cli.log", lang), description=t("cli.log", lang))
    lsub = lg.add_subparsers(dest="log_command", metavar="{show,stats,export}")
    ls = lsub.add_parser("show", help="show the latest log records")
    ls.add_argument("--since", metavar="YYYY-MM-DD")
    ls.add_argument("--kind", choices=("enter", "exit"))
    ls.add_argument("--limit", type=int, default=50, metavar="N")
    ls.add_argument("--path", metavar="PATH")
    ls.add_argument("--lang", choices=LANGS, metavar="CODE")
    ls.set_defaults(func=cmd_log_show)
    lst = lsub.add_parser("stats", help="summarise the log")
    lst.add_argument("--path", metavar="PATH")
    lst.add_argument("--lang", choices=LANGS, metavar="CODE")
    lst.set_defaults(func=cmd_log_stats)
    le = lsub.add_parser("export", help="export enter/exit records")
    le.add_argument("--csv", required=True, metavar="OUT")
    le.add_argument("--path", metavar="PATH")
    le.add_argument("--lang", choices=LANGS, metavar="CODE")
    le.set_defaults(func=cmd_log_export)
    lg.set_defaults(func=lambda args: _help(lg))

    # config
    c = sub.add_parser("config", help=t("cli.config", lang), description=t("cli.config", lang))
    csub = c.add_subparsers(dest="config_command", metavar="{show,set-home,set}")
    cs = csub.add_parser("show", help="print the saved settings")
    cs.set_defaults(func=cmd_config_show)
    ch = csub.add_parser("set-home", help="save the home location")
    ch.add_argument("lat", type=float)
    ch.add_argument("lon", type=float)
    ch.add_argument("--alt", type=float, metavar="M")
    ch.set_defaults(func=cmd_config_set_home)
    cset = csub.add_parser("set", help="save one setting: " + ", ".join(CONFIG_KEYS))
    cset.add_argument("key")
    cset.add_argument("value")
    cset.set_defaults(func=cmd_config_set)
    c.set_defaults(func=lambda args: _help(c))

    # lang
    lp = sub.add_parser("lang", help=t("cli.lang", lang), description=t("cli.lang", lang))
    lp.add_argument("language", nargs="?", metavar="LANGUAGE",
                    help="a code or a name: " + ", ".join(LANGS)
                         + " (deutsch, japanese, turkce ... work too); without it a flag picker opens")
    lp.set_defaults(func=cmd_lang)

    parser.set_defaults(func=lambda args: _help(parser))
    return parser


def _help(parser: argparse.ArgumentParser) -> int:
    parser.print_help()
    return 0


# -- watch ----------------------------------------------------------------------

def build_radar_config(args: argparse.Namespace, cfg: dict) -> tuple[_service.RadarConfig, str]:
    lang = _resolve_lang(args.lang, cfg)
    lat, lon, alt = _location(args, cfg, lang)

    radius = args.radius if args.radius is not None else cfg.get("radius_km", DEFAULT_RADIUS_KM)
    radius = _float(radius, "error.radius", lang)
    if not _service.RADIUS_MIN_KM <= radius <= _service.RADIUS_MAX_KM:
        raise UsageError(t("error.radius", lang))

    range_km = args.range if args.range is not None else cfg.get("range_km")
    if range_km is not None:
        range_km = _float(range_km, "error.range", lang)
        if args.range is not None and not radius <= range_km <= _service.RANGE_MAX_KM:
            raise UsageError(t("error.range", lang))
        # a saved range smaller than a new radius just grows with it
        range_km = min(_service.RANGE_MAX_KM, max(range_km, radius))

    max_alt = args.max_alt if args.max_alt is not None else cfg.get("max_alt_m")
    include_ground = args.include_ground if args.include_ground is not None else bool(
        cfg.get("include_ground", False))
    source = _source(args.source, cfg, lang)

    if args.no_log:
        log_path = None
    elif args.log:
        log_path = Path(args.log)
    elif cfg.get("log_path"):
        log_path = Path(cfg["log_path"])
    else:
        log_path = Path(_logbook.default_log_path())

    quiet = _parse_quiet_hours(args.quiet_hours if args.quiet_hours is not None
                               else cfg.get("quiet_hours"), lang)

    radar = _service.RadarConfig(
        lat=lat, lon=lon, alt_m=alt, radius_km=radius, range_km=range_km,
        max_alt_m=float(max_alt) if max_alt is not None else None,
        include_ground=include_ground, source=source, log_path=log_path,
        sound=not args.no_sound and bool(cfg.get("sound", True)),
        desktop=not args.no_desktop and bool(cfg.get("desktop", True)),
        ntfy_topic=args.ntfy or cfg.get("ntfy_topic") or None,
        lang=lang, quiet_hours=quiet,
    )
    return radar, lang


def _save_watch_settings(radar: _service.RadarConfig, args: argparse.Namespace, cfg: dict) -> Path:
    data = dict(cfg)
    data.update({"lat": radar.lat, "lon": radar.lon, "alt_m": radar.alt_m,
                 "radius_km": radar.radius_km, "source": radar.source, "lang": radar.lang})
    if radar.range_km is not None:
        data["range_km"] = radar.range_km
    if radar.ntfy_topic:
        data["ntfy_topic"] = radar.ntfy_topic
    return _config.save_config(data)


def _save_lang(code: str) -> None:
    """Merge the chosen language (TUI picker or ``flightradar lang``) into the saved config."""
    data = _config.load_config()
    data["lang"] = code
    _config.save_config(data)


def cmd_watch(args: argparse.Namespace) -> int:
    cfg = _config.load_config()
    radar, lang = build_radar_config(args, cfg)
    if args.save:
        path = _save_watch_settings(radar, args, cfg)
        print(t("cli.settings_saved", lang, path=path))

    if args.headless:
        return _run_headless(radar, lang)

    try:
        from .tui import app as tui_app
    except ImportError:
        raise UsageError(t("error.textual_missing", lang)) from None
    svc = _service.RadarService(radar)
    try:
        tui_app.FlightRadarApp(svc, lang=lang, on_lang_change=_save_lang).run()
    except KeyboardInterrupt:
        pass
    finally:
        svc.close()
    return 0


def _clock(ts: float | None = None) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts if ts is not None else time.time()))


def _event_line(event: Any, lang: str) -> str:
    if event.kind == "enter":
        text = t("event.enter", lang, label=event.label, distance=f"{event.distance_km:.1f}",
                 compass=compass(event.bearing_deg, lang), elevation=_fmt(event.elevation_deg))
    else:
        text = t("event.exit", lang, label=event.label, min_distance=f"{event.min_distance_km:.1f}")
    return f"{_clock(event.ts)} {text}"


def _status_line(snap: Any, lang: str) -> str:
    line = t("cli.headless_status", lang, time=_clock(), mode=t("mode." + snap.mode, lang),
             count=len(snap.aircraft), inside=len(snap.inside), next=f"{snap.next_poll_s:.0f}")
    if snap.credits_remaining is not None:
        line += " · " + t("status.credits", lang, credits=snap.credits_remaining)
    if snap.error:
        line += " · " + snap.error
    return line


def _run_headless(radar: _service.RadarConfig, lang: str) -> int:
    svc = _service.RadarService(radar)
    print(t("event.started", lang, lat=f"{radar.lat:.4f}", lon=f"{radar.lon:.4f}",
            radius=f"{radar.radius_km:g}", range=f"{radar.effective_range_km:g}",
            source=radar.source), flush=True)
    if radar.log_path is not None:
        print(t("cli.log_path", lang, path=radar.log_path), flush=True)
    attribution_shown = False
    try:
        while True:
            snap = svc.poll()
            if snap.attribution and not attribution_shown:
                print(t("cli.attribution", lang, attribution=snap.attribution), flush=True)
                attribution_shown = True
            for event in snap.events:
                print(_event_line(event, lang), flush=True)
            print(_status_line(snap, lang), flush=True)
            _sleep(snap.next_poll_s)
    except KeyboardInterrupt:
        print(t("cli.interrupted", lang), flush=True)
    finally:
        svc.close()
    return 0


# -- once -----------------------------------------------------------------------

def cmd_once(args: argparse.Namespace) -> int:
    cfg = _config.load_config()
    lang = _resolve_lang(args.lang, cfg)
    args.alt = None
    lat, lon, alt = _location(args, cfg, lang)
    source_name = _source(args.source, cfg, lang)
    if args.range is not None:
        range_km = args.range
        if not 0.0 < range_km <= _service.RANGE_MAX_KM:
            raise UsageError(t("error.range", lang))
    else:
        range_km = _service.RadarConfig(
            lat=lat, lon=lon, radius_km=float(cfg.get("radius_km", DEFAULT_RADIUS_KM)),
            range_km=cfg.get("range_km")).effective_range_km

    source = _service.make_source(source_name)
    try:
        result = _service.nearby(source, lat, lon, range_km, alt)
    except Exception as exc:
        print(t("error.source_failed", lang, message=str(exc) or type(exc).__name__), file=sys.stderr)
        return 1
    finally:
        closer = getattr(source, "close", None)
        if callable(closer):
            try:
                closer()
            except Exception:
                pass

    if args.json:
        print(json.dumps([a.to_dict() for a in result.aircraft], ensure_ascii=False, indent=2))
        return 0

    if not result.aircraft:
        print(t("error.no_aircraft", lang, range=f"{range_km:g}"))
    else:
        from rich.table import Table

        table = Table(box=None, header_style="bold")
        for key in ("col.callsign", "col.distance", "col.look", "col.altitude", "col.speed", "col.type"):
            table.add_column(t(key, lang), no_wrap=True,
                             justify="right" if key in ("col.distance", "col.altitude", "col.speed") else "left")
        for a in result.aircraft:
            look = f"{compass(a.bearing_deg, lang)} {_fmt(a.elevation_deg)}°"
            table.add_row(a.label, f"{a.distance_km:.1f} km", look,
                          f"{_fmt(a.altitude_m)} m", f"{_fmt(a.speed_kmh)} km/h", a.type_code or UNKNOWN)
        _console().print(table)
    attribution = getattr(source, "attribution", "")
    if attribution:
        print(t("cli.attribution", lang, attribution=attribution))
    return 0


# -- log ------------------------------------------------------------------------

def _open_log(args: argparse.Namespace, cfg: dict, lang: str) -> _logbook.Logbook:
    path = _log_path_for_reading(args, cfg)
    if not path.exists():
        raise UsageError(t("error.log_missing", lang, path=path))
    return _logbook.Logbook(path)


def _parse_since(text: str | None, lang: str) -> datetime | None:
    if not text:
        return None
    try:
        day = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise UsageError(f"--since: YYYY-MM-DD ({text})") from None
    return day.replace(tzinfo=timezone.utc)


def _num(value: Any, spec: str = ".1f") -> str:
    return format(value, spec) if isinstance(value, (int, float)) else ""


def cmd_log_show(args: argparse.Namespace) -> int:
    cfg = _config.load_config()
    lang = _resolve_lang(args.lang, cfg)
    since = _parse_since(args.since, lang)
    book = _open_log(args, cfg, lang)
    kinds = [args.kind] if args.kind else None
    records = list(book.records(since=since, kinds=kinds))
    if args.limit is not None and args.limit > 0:
        records = records[-args.limit:]
    if not records:
        print(t("cli.log_empty", lang))
        return 0

    from rich.table import Table

    table = Table(box=None, header_style="bold")
    for key in ("log.col.time", "log.col.kind", "log.col.aircraft", "log.col.distance",
                "log.col.closest", "log.col.duration"):
        table.add_column(t(key, lang), no_wrap=True)
    for rec in records:
        kind = str(rec.get("kind", ""))
        aircraft = rec.get("label") or rec.get("icao24") or ""
        if kind == "start":
            aircraft = f"{rec.get('lat', '')}, {rec.get('lon', '')} · {rec.get('source', '')}"
        duration = rec.get("duration_s")
        table.add_row(str(rec.get("ts", "")), t("log.kind." + kind, lang) if kind else "", str(aircraft),
                      _num(rec.get("distance_km")), _num(rec.get("min_distance_km")),
                      f"{duration:.0f} s" if isinstance(duration, (int, float)) else "")
    _console().print(table)
    return 0


def cmd_log_stats(args: argparse.Namespace) -> int:
    cfg = _config.load_config()
    lang = _resolve_lang(args.lang, cfg)
    book = _open_log(args, cfg, lang)
    s = _logbook.summarize(book.records())
    none = t("stats.none", lang)
    closest = s.get("closest")
    if closest:
        closest_text = t("stats.closest_value", lang, label=closest.get("label") or closest.get("icao24"),
                         distance=_num(closest.get("min_distance_km")), time=closest.get("ts", ""))
    else:
        closest_text = none
    busiest = s.get("busiest_hour")
    rows = [
        (t("stats.alerts", lang), str(s["alerts"])),
        (t("stats.passes", lang), str(s["passes"])),
        (t("stats.unique", lang), str(s["unique_aircraft"])),
        (t("stats.closest", lang), closest_text),
        (t("stats.busiest_hour", lang), f"{busiest:02d}:00" if busiest is not None else none),
        (t("stats.first", lang), s.get("first_ts") or none),
        (t("stats.last", lang), s.get("last_ts") or none),
    ]
    print(t("stats.title", lang))
    width = max(len(k) for k, _ in rows)
    for key, value in rows:
        print(f"  {key:<{width}}  {value}")
    by_hour = s.get("by_hour") or []
    if any(by_hour):
        print(t("stats.by_hour", lang))
        peak = max(by_hour)
        for hour, count in enumerate(by_hour):
            if count:
                bar = "#" * max(1, round(20 * count / peak))
                print(f"  {hour:02d}  {bar} {count}")
    print(t("cli.log_path", lang, path=book.path))
    return 0


def cmd_log_export(args: argparse.Namespace) -> int:
    cfg = _config.load_config()
    lang = _resolve_lang(args.lang, cfg)
    book = _open_log(args, cfg, lang)
    out = Path(args.csv)
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        count = _logbook.to_csv(book.records(), fh)
    print(t("cli.exported", lang, count=count, path=out))
    return 0


# -- config ---------------------------------------------------------------------
# (templates with a {key} field are formatted here: t()'s first parameter is named key)

def cmd_config_show(args: argparse.Namespace) -> int:
    cfg = _config.load_config()
    lang = _resolve_lang(None, cfg)
    print(t("cli.config_path", lang, path=_config.config_path()))
    if not cfg:
        print(t("cli.config_empty", lang))
    else:
        print(json.dumps(cfg, indent=2, ensure_ascii=False, sort_keys=True))
    return 0


def cmd_config_set_home(args: argparse.Namespace) -> int:
    cfg = _config.load_config()
    lang = _resolve_lang(None, cfg)
    _check_location(args.lat, args.lon, lang)
    cfg["lat"] = args.lat
    cfg["lon"] = args.lon
    cfg["alt_m"] = float(args.alt) if args.alt is not None else float(cfg.get("alt_m", 0.0) or 0.0)
    _config.save_config(cfg)
    print(t("cli.home_saved", lang, lat=args.lat, lon=args.lon, alt=f"{cfg['alt_m']:g}"))
    return 0


def cmd_config_set(args: argparse.Namespace) -> int:
    cfg = _config.load_config()
    lang = _resolve_lang(None, cfg)
    key = args.key.replace("-", "_")
    convert = CONFIG_KEYS.get(key)
    if convert is None:
        raise UsageError(t("error.config_key", lang).format(key=args.key) + " (" + ", ".join(CONFIG_KEYS) + ")")
    try:
        value = convert(args.value)
    except (ValueError, UsageError):
        raise UsageError(t("error.config_value", lang).format(key=key, value=args.value)) from None
    cfg[key] = value
    _config.save_config(cfg)
    print(t("cli.config_saved", lang).format(key=key, value=value))
    return 0


# -- lang -----------------------------------------------------------------------

def _interactive() -> bool:
    """True when both ends are a terminal, so the full-screen picker can open."""
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except (AttributeError, ValueError):
        return False


def _pick_language(current: str) -> str | None:
    """Open the flag picker; the chosen code, or None when it was closed without a choice."""
    from .tui.language import pick_language

    return pick_language(current)


def _print_languages(current: str) -> None:
    print(t("lang.title", current))
    for language in _languages.LANGUAGES:
        line = f"  {language.code}  {language.native}"
        if language.english != language.native:
            line += f" ({language.english})"
        if language.code == current:
            line += f"  * {t('lang.current', current)}"
        print(line)
    print()
    print("flightradar lang CODE")


def cmd_lang(args: argparse.Namespace) -> int:
    cfg = _config.load_config()
    current = _resolve_lang(None, cfg)
    if args.language:
        found = _languages.find_language(args.language)
        if found is None:
            # formatted here: the template's {lang} field clashes with t()'s lang parameter
            raise UsageError(t("error.lang", current).format(lang=args.language))
        code: str | None = found.code
    elif not _interactive():  # piped or scripted: nothing to pick with
        _print_languages(current)
        return 0
    else:
        try:
            code = _pick_language(current)
        except ImportError:  # no Textual installed: the plain list still helps
            _print_languages(current)
            return 0
    if code is None:
        return 0
    _save_lang(code)
    print(t("event.lang_changed", code, name=_languages.get_language(code).native))
    return 0


# -- entry point ----------------------------------------------------------------

def _tolerant_streams() -> None:
    """Never crash on a console that cannot encode ✈ ▲ · and friends."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(errors="replace")
            except Exception:
                pass


def main(argv: Sequence[str] | None = None) -> int:
    _tolerant_streams()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # --help, --version, argparse usage errors (2)
        code = exc.code
        return code if isinstance(code, int) else (0 if code is None else 2)
    try:
        return int(args.func(args) or 0)
    except UsageError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 0
