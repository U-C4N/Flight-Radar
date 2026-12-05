import argparse
from pathlib import Path

from flightradar import cli

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
REQS = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()


def _subcommands(parser, prefix=()):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                yield prefix + (name,)
                yield from _subcommands(sub, prefix + (name,))


def test_readme_mentions_every_subcommand():
    paths = list(_subcommands(cli.build_parser()))
    assert paths
    for path in paths:
        assert "flightradar " + " ".join(path) in README, path


def test_readme_mentions_env_and_usage():
    for s in ("OPENSKY_CLIENT_ID", "OPENSKY_CLIENT_SECRET", "FLIGHTRADAR_SOURCE",
              "flightradar watch --radius"):
        assert s in README, s


def test_requirements():
    names = [l.split(">")[0].split("=")[0].split("<")[0].strip()
             for l in REQS.splitlines() if l.strip() and not l.startswith("#")]
    for pkg in ("flask", "requests", "textual", "desktop-notifier", "platformdirs", "pytest"):
        assert pkg in names, pkg
