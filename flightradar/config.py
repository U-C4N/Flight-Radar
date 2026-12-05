"""User config file (JSON) for the Flight-Radar CLI."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def config_path() -> Path:
    """Default config file: ``<user config dir>/flightradar/config.json``."""
    import platformdirs

    return Path(platformdirs.user_config_path("flightradar")) / "config.json"


def load_config(path: str | os.PathLike | None = None) -> dict[str, Any]:
    """Saved settings; ``{}`` when the file is missing, unreadable or not a JSON object."""
    target = Path(path) if path is not None else config_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_config(data: dict[str, Any], path: str | os.PathLike | None = None) -> Path:
    """Write settings atomically (temp file + replace); return the path written."""
    target = Path(path) if path is not None else config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                   encoding="utf-8")
    os.replace(tmp, target)
    return target
