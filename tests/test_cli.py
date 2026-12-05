import argparse
import json
import subprocess
import sys
from pathlib import Path

import pytest

from flightradar import cli, config, languages, logbook, service
from flightradar.alerts import AlertEvent
from flightradar.models import Aircraft, FetchResult
from flightradar.service import Snapshot

ROOT = Path(__file__).resolve().parents[1]
HINT = "flightradar config set-home 48.86 2.35"


class FakeSource:
    provider = "adsbfi"
    attribution = "Data: fake"
    min_interval_s = 0.0

    def __init__(self, aircraft=None):
        self.aircraft = aircraft if aircraft is not None else [
            Aircraft(icao24="4ba9c1", callsign="THY7AB", lat=41.02, lon=28.99, geo_alt_m=3000.0,
                     speed_kmh=410.0, track_deg=90.0, type_code="A321", source="fake"),
        ]

    def fetch_area(self, lat, lon, range_km):
        return FetchResult(aircraft=list(self.aircraft), fetched_at=1_700_000_000.0, source="fake")


@pytest.fixture
def env(tmp_path, monkeypatch):
    cfg_path = tmp_path / "flightradar" / "config.json"
    log_path = tmp_path / "data" / "alerts.jsonl"
    monkeypatch.setattr(config, "config_path", lambda: cfg_path)
    monkeypatch.setattr(logbook, "default_log_path", lambda: log_path)
    monkeypatch.setattr(service, "make_source", lambda name: FakeSource())
    monkeypatch.setattr(cli, "_sleep", lambda s: None)
    return {"config": cfg_path, "log": log_path, "tmp": tmp_path}


# -- parser -------------------------------------------------------------------

def _subcommands(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return {}


def test_every_subcommand_exists():
    parser = cli.build_parser()
    top = _subcommands(parser)
    assert {"watch", "once", "log", "config", "lang"} <= set(top)
    assert {"show", "stats", "export"} <= set(_subcommands(top["log"]))
    assert {"show", "set-home", "set"} <= set(_subcommands(top["config"]))


def test_watch_flags_parse():
    args = cli.build_parser().parse_args([
        "watch", "--lat", "41", "--lon", "29", "--alt", "100", "--radius", "15", "--range", "60",
        "--max-alt", "5000", "--include-ground", "--source", "opensky", "--no-log", "--no-sound",
        "--no-desktop", "--ntfy", "topic", "--quiet-hours", "23-7", "--lang", "tr", "--headless",
        "--save"])
    assert args.radius == 15.0 and args.source == "opensky" and args.headless and args.save


def test_python_m_help_exits_zero():
    proc = subprocess.run([sys.executable, "-m", "flightradar", "--help"], cwd=ROOT,
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert "watch" in proc.stdout


# -- config -------------------------------------------------------------------

def test_watch_without_location_exits_2_with_hint(env, capsys):
    assert cli.main(["watch", "--headless"]) == 2
    err = capsys.readouterr().err
    assert HINT in err


def test_config_set_home_then_show(env, capsys):
    assert cli.main(["config", "set-home", "41.01", "28.98"]) == 0
    saved = json.loads(env["config"].read_text(encoding="utf-8"))
    assert saved["lat"] == 41.01 and saved["lon"] == 28.98
    capsys.readouterr()
    assert cli.main(["config", "show"]) == 0
    out = capsys.readouterr().out
    assert "41.01" in out and "28.98" in out


def test_config_set_key(env, capsys):
    assert cli.main(["config", "set", "radius_km", "12"]) == 0
    assert config.load_config()["radius_km"] == 12.0
    assert cli.main(["config", "set", "source", "nope"]) == 2
    assert cli.main(["config", "set", "bogus", "1"]) == 2


@pytest.mark.parametrize("radius", ["0", "300"])
def test_watch_radius_out_of_bounds_exits_2(env, capsys, radius):
    assert cli.main(["watch", "--lat", "41", "--lon", "29", "--radius", radius, "--headless"]) == 2
    assert capsys.readouterr().err.strip()


def test_watch_bad_quiet_hours_exits_2(env):
    assert cli.main(["watch", "--lat", "41", "--lon", "29", "--quiet-hours", "x", "--headless"]) == 2


# -- watch --------------------------------------------------------------------

def _event():
    return AlertEvent(kind="enter", icao24="4ba9c1", label="THY7AB", ts=1_700_000_000.0,
                      distance_km=4.2, min_distance_km=4.2, altitude_m=3000.0, bearing_deg=315.0,
                      elevation_deg=38.0, radius_km=10.0, entered_at=1_700_000_000.0)


class FakeService:
    instances = []

    def __init__(self, cfg, **kw):
        self.config = cfg
        self.polls = 0
        self.closed = False
        FakeService.instances.append(self)

    def poll(self):
        self.polls += 1
        if self.polls >= 2:
            raise KeyboardInterrupt
        return Snapshot(aircraft=[], inside={"4ba9c1"}, approaching={}, events=[_event()],
                        fetched_at=1_700_000_000.0, credits_remaining=None, next_poll_s=10.0,
                        mode="alert", source="adsbfi", attribution="Data: fake")

    def close(self):
        self.closed = True


def test_watch_headless_prints_event_and_closes(env, capsys, monkeypatch):
    FakeService.instances = []
    monkeypatch.setattr(service, "RadarService", FakeService)
    sleeps = []
    monkeypatch.setattr(cli, "_sleep", sleeps.append)
    rc = cli.main(["watch", "--lat", "41", "--lon", "29", "--radius", "10", "--headless", "--lang", "en"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "ENTER THY7AB" in out
    assert "alert" in out.lower()
    svc = FakeService.instances[-1]
    assert svc.closed and svc.polls == 2
    assert sleeps == [10.0]


class FakeApp:
    instances = []

    def __init__(self, service, lang="en", **kw):
        self.service = service
        self.lang = lang
        self.kw = kw
        FakeApp.instances.append(self)

    def run(self):
        return None


@pytest.fixture
def fake_app(monkeypatch):
    import flightradar.tui.app as tui_app

    FakeApp.instances = []
    monkeypatch.setattr(tui_app, "FlightRadarApp", FakeApp)
    return FakeApp


def test_watch_opens_app_with_config(env, fake_app):
    rc = cli.main(["watch", "--lat", "41", "--lon", "29", "--radius", "15", "--range", "60",
                   "--source", "adsblol", "--no-sound", "--no-desktop"])
    assert rc == 0
    app = fake_app.instances[-1]
    cfg = app.service.config
    assert cfg.radius_km == 15.0
    assert cfg.range_km == 60.0
    assert cfg.source == "adsblol"
    assert Path(cfg.log_path) == env["log"]
    assert app.lang == "en"


def test_watch_custom_log_and_no_log(env, fake_app):
    custom = env["tmp"] / "mine.jsonl"
    assert cli.main(["watch", "--lat", "41", "--lon", "29", "--log", str(custom)]) == 0
    assert Path(fake_app.instances[-1].service.config.log_path) == custom
    assert cli.main(["watch", "--lat", "41", "--lon", "29", "--no-log"]) == 0
    assert fake_app.instances[-1].service.config.log_path is None


def test_watch_uses_saved_home_and_save_flag(env, fake_app):
    assert cli.main(["config", "set-home", "41.01", "28.98", "--alt", "50"]) == 0
    assert cli.main(["watch", "--radius", "20", "--lang", "tr", "--ntfy", "t1", "--save"]) == 0
    cfg = fake_app.instances[-1].service.config
    assert (cfg.lat, cfg.lon, cfg.alt_m) == (41.01, 28.98, 50.0)
    assert cfg.ntfy_topic == "t1" and cfg.lang == "tr"
    saved = config.load_config()
    assert saved["radius_km"] == 20.0 and saved["lang"] == "tr" and saved["ntfy_topic"] == "t1"
    # saved radius is the next default
    assert cli.main(["watch"]) == 0
    assert fake_app.instances[-1].service.config.radius_km == 20.0


# -- language -----------------------------------------------------------------

def test_watch_saves_language_chosen_in_app(env, fake_app):
    config.save_config({"radius_km": 12.0, "lang": "en"})
    assert cli.main(["watch", "--lat", "41", "--lon", "29"]) == 0
    app = fake_app.instances[-1]
    on_lang_change = app.kw.get("on_lang_change")
    assert callable(on_lang_change)
    on_lang_change("de")
    saved = config.load_config()
    assert saved["lang"] == "de"
    assert saved["radius_km"] == 12.0  # the rest of the config is kept
    assert env["config"].exists()
    # the next start opens in the chosen language
    assert cli.main(["watch", "--lat", "41", "--lon", "29"]) == 0
    assert fake_app.instances[-1].lang == "de"


def test_no_system_locale_guess():
    assert not hasattr(cli, "_system_lang")
    assert cli.LANGS == languages.LANGS and len(cli.LANGS) == 20


def test_default_language_is_english(env, fake_app, monkeypatch):
    monkeypatch.setenv("LANG", "tr_TR.UTF-8")
    monkeypatch.setenv("LC_ALL", "tr_TR.UTF-8")
    assert cli.main(["watch", "--lat", "41", "--lon", "29"]) == 0
    app = fake_app.instances[-1]
    assert app.lang == "en" and app.service.config.lang == "en"


@pytest.mark.parametrize("saved,expected", [("ja", "ja"), ("xx", "en"), ("de_DE", "de")])
def test_saved_language_is_used(env, fake_app, saved, expected):
    config.save_config({"lang": saved})
    assert cli.main(["watch", "--lat", "41", "--lon", "29"]) == 0
    assert fake_app.instances[-1].lang == expected


def test_lang_flag_overrides_saved(env, fake_app):
    config.save_config({"lang": "ja"})
    assert cli.main(["watch", "--lat", "41", "--lon", "29", "--lang", "ko"]) == 0
    app = fake_app.instances[-1]
    assert app.lang == "ko" and app.service.config.lang == "ko"


@pytest.mark.parametrize("argv", [
    ["watch", "--lang", "ko"], ["once", "--lang", "ko"], ["log", "show", "--lang", "ko"],
    ["log", "stats", "--lang", "ko"], ["log", "export", "--csv", "x.csv", "--lang", "ko"],
])
def test_lang_flag_accepts_new_codes(argv):
    assert cli.build_parser().parse_args(argv).lang == "ko"


def test_lang_flag_rejects_unknown_code(env, capsys):
    assert cli.main(["watch", "--lat", "41", "--lon", "29", "--lang", "xx"]) == 2
    assert "xx" in capsys.readouterr().err


def test_config_set_lang(env):
    assert cli.main(["config", "set", "lang", "de"]) == 0
    assert config.load_config()["lang"] == "de"
    assert cli.main(["config", "set", "lang", "xx"]) == 2
    assert config.load_config()["lang"] == "de"


def test_help_uses_saved_language(env, capsys):
    from flightradar.i18n import t

    assert cli.build_parser().description == t("cli.description", "en")
    config.save_config({"lang": "tr"})
    assert cli.build_parser().description == t("cli.description", "tr")


# -- lang command -------------------------------------------------------------

def test_lang_sets_the_language_by_code(env, capsys):
    from flightradar.i18n import t

    assert cli.main(["lang", "tr"]) == 0
    assert config.load_config()["lang"] == "tr"
    # the confirmation is already in the new language
    assert t("event.lang_changed", "tr", name="Türkçe") in capsys.readouterr().out


@pytest.mark.parametrize("word,code", [
    ("deutsch", "de"), ("Japanese", "ja"), ("turkce", "tr"), ("pt-BR", "pt"), ("日本語", "ja"),
    ("KO", "ko"),
])
def test_lang_accepts_names_and_tags(env, word, code):
    assert cli.main(["lang", word]) == 0
    assert config.load_config()["lang"] == code


def test_lang_keeps_the_other_settings(env):
    config.save_config({"lat": 41.0, "lon": 29.0, "radius_km": 12.0, "lang": "en"})
    assert cli.main(["lang", "de"]) == 0
    assert config.load_config() == {"lat": 41.0, "lon": 29.0, "radius_km": 12.0, "lang": "de"}


def test_lang_unknown_exits_2_and_changes_nothing(env, capsys):
    config.save_config({"lang": "de"})
    assert cli.main(["lang", "klingon"]) == 2
    err = capsys.readouterr().err
    assert "klingon" in err and "flightradar lang" in err
    assert config.load_config()["lang"] == "de"


def test_lang_without_argument_lists_the_languages(env, capsys, monkeypatch):
    from flightradar.i18n import t

    monkeypatch.setattr(cli, "_interactive", lambda: False)
    config.save_config({"lang": "tr"})
    assert cli.main(["lang"]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    for language in languages.LANGUAGES:
        row = [line for line in lines if line.split()[:1] == [language.code]]
        assert len(row) == 1 and language.native in row[0], language.code
    current = [line for line in lines if t("lang.current", "tr") in line]
    assert len(current) == 1 and current[0].split()[0] == "tr"
    assert "flightradar lang" in out
    assert config.load_config() == {"lang": "tr"}


def test_lang_without_argument_opens_the_picker(env, capsys, monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_pick_language", lambda current: seen.append(current) or "ja")
    config.save_config({"lang": "de", "radius_km": 12.0})
    assert cli.main(["lang"]) == 0
    assert seen == ["de"]
    assert config.load_config() == {"lang": "ja", "radius_km": 12.0}
    assert "日本語" in capsys.readouterr().out


def test_lang_picker_closed_without_a_choice_changes_nothing(env, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_pick_language", lambda current: None)
    config.save_config({"lang": "de"})
    assert cli.main(["lang"]) == 0
    assert config.load_config() == {"lang": "de"}
    assert capsys.readouterr().out == ""


def test_lang_lists_the_languages_when_textual_is_missing(env, capsys, monkeypatch):
    def no_textual(current):
        raise ImportError("textual")

    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_pick_language", no_textual)
    assert cli.main(["lang"]) == 0
    out = capsys.readouterr().out
    assert "Türkçe" in out and "flightradar lang" in out
    assert config.load_config() == {}


def test_help_ends_with_the_author(env, capsys):
    assert cli.main(["--help"]) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert "U-C4N" in last and "github.com/U-C4N/Flight-Radar" in last


# -- once ---------------------------------------------------------------------

def test_once_json(env, capsys):
    assert cli.main(["once", "--lat", "41", "--lon", "29", "--range", "50", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, list) and data[0]["icao24"] == "4ba9c1"
    assert data[0]["distance_km"] is not None


def test_once_table(env, capsys):
    assert cli.main(["once", "--lat", "41", "--lon", "29", "--range", "50"]) == 0
    assert "THY7AB" in capsys.readouterr().out


# -- log ----------------------------------------------------------------------

@pytest.fixture
def small_log(tmp_path):
    path = tmp_path / "log.jsonl"
    book = logbook.Logbook(path)
    book.append({"kind": "start", "ts": "2026-12-01T10:00:00Z", "lat": 41.0, "lon": 29.0,
                 "radius_km": 10.0, "range_km": 30.0, "source": "adsbfi"})
    book.append({"kind": "enter", "ts": "2026-12-01T10:05:00Z", "icao24": "4ba9c1",
                 "label": "THY7AB", "distance_km": 9.5, "min_distance_km": 9.5, "radius_km": 10.0})
    book.append({"kind": "exit", "ts": "2026-12-01T10:09:00Z", "icao24": "4ba9c1",
                 "label": "THY7AB", "distance_km": 10.6, "min_distance_km": 3.1, "radius_km": 10.0,
                 "duration_s": 240.0})
    book.append({"kind": "enter", "ts": "2026-12-03T08:00:00Z", "icao24": "abc123",
                 "label": "PGT2NC", "distance_km": 8.0, "min_distance_km": 8.0, "radius_km": 10.0})
    return path


def test_log_show(env, capsys, small_log):
    assert cli.main(["log", "show", "--path", str(small_log)]) == 0
    out = capsys.readouterr().out
    assert "THY7AB" in out and "PGT2NC" in out
    assert cli.main(["log", "show", "--path", str(small_log), "--since", "2026-12-02"]) == 0
    out = capsys.readouterr().out
    assert "PGT2NC" in out and "THY7AB" not in out
    assert cli.main(["log", "show", "--path", str(small_log), "--kind", "exit"]) == 0
    out = capsys.readouterr().out
    assert "THY7AB" in out and "PGT2NC" not in out
    assert cli.main(["log", "show", "--path", str(small_log), "--since", "bad"]) == 2


def test_log_stats(env, capsys, small_log):
    assert cli.main(["log", "stats", "--path", str(small_log)]) == 0
    out = capsys.readouterr().out
    assert "Alerts" in out and "2" in out
    assert "THY7AB" in out  # closest pass


def test_log_export_csv(env, capsys, small_log, tmp_path):
    out_csv = tmp_path / "out.csv"
    assert cli.main(["log", "export", "--csv", str(out_csv), "--path", str(small_log)]) == 0
    lines = out_csv.read_text(encoding="utf-8").strip().splitlines()
    assert lines[0].startswith("ts,kind,icao24")
    assert len(lines) == 4  # header + 3 enter/exit rows


def test_log_missing_file(env, capsys, tmp_path):
    assert cli.main(["log", "stats", "--path", str(tmp_path / "none.jsonl")]) == 2
