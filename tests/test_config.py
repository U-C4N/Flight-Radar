from pathlib import Path

from flightradar import config


def test_load_missing_file_returns_empty_dict(tmp_path):
    assert config.load_config(tmp_path / "nope" / "config.json") == {}


def test_save_then_load_round_trip(tmp_path):
    path = tmp_path / "sub" / "config.json"
    data = {"lat": 41.01, "lon": 28.98, "radius_km": 15.0, "source": "adsbfi", "lang": "tr",
            "ntfy_topic": "my-topic"}
    config.save_config(data, path)
    assert path.exists()
    assert config.load_config(path) == data


def test_load_invalid_json_returns_empty_dict(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    assert config.load_config(path) == {}


def test_default_path_used_when_none(tmp_path, monkeypatch):
    target = tmp_path / "flightradar" / "config.json"
    monkeypatch.setattr(config, "config_path", lambda: target)
    config.save_config({"lat": 1.0}, None)
    assert config.load_config() == {"lat": 1.0}


def test_config_path_location():
    path = config.config_path()
    assert isinstance(path, Path)
    assert path.name == "config.json"
    assert path.parent.name.lower() == "flightradar" or "flightradar" in [p.lower() for p in path.parts]
