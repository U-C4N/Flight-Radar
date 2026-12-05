"""Tests for the "Night Scope" web page: template, DOM contract and stylesheet tokens."""

import re
from pathlib import Path

import pytest

from app import app

ROOT = Path(__file__).resolve().parent.parent

DOM_IDS = [
    "app", "topbar", "livePill", "lastUpdate", "sourcePill", "languageSelect", "themeToggle",
    "radarCanvas", "viewTop", "viewSky", "rangeSlider", "rangeValue", "heroCard", "alertRadius",
    "alertRadiusSlider", "soundToggle", "notifyToggle", "liveToggle", "eventList", "downloadJsonl",
    "downloadCsv", "flightTable", "downloadJpg", "locationForm", "latInput", "lonInput",
    "errorBanner", "flightModal", "attribution",
]

TOKENS = [
    "--bg", "--panel", "--panel-2", "--border", "--text", "--muted", "--phosphor",
    "--phosphor-dim", "--amber", "--red", "--cyan",
]

DARK = {
    "--bg": "#0B1220", "--panel": "#111A2E", "--panel-2": "#16213A", "--border": "#1E2A44",
    "--text": "#E6EDF7", "--muted": "#8A97B0", "--phosphor": "#3DDC97", "--phosphor-dim": "#1F6F52",
    "--amber": "#FFB547", "--red": "#FF5D5D", "--cyan": "#4CC9F0",
}
LIGHT = {
    "--bg": "#F4F6FB", "--panel": "#FFFFFF", "--panel-2": "#EEF2F9", "--border": "#D6DEEB",
    "--text": "#0B1220", "--muted": "#5A6780", "--phosphor": "#0E9F6E", "--phosphor-dim": "#9ADBC0",
    "--amber": "#B7791F", "--red": "#D64545", "--cyan": "#0F8FB8",
}


@pytest.fixture(scope="module")
def page() -> str:
    client = app.test_client()
    response = client.get("/")
    assert response.status_code == 200
    return response.get_data(as_text=True)


@pytest.fixture(scope="module")
def css() -> str:
    return (ROOT / "static" / "styles.css").read_text(encoding="utf-8")


def test_index_renders(page):
    assert "<html" in page
    assert "Flight-Radar" in page


@pytest.mark.parametrize("dom_id", DOM_IDS)
def test_dom_contract_id_present(page, dom_id):
    assert re.search(r'\bid="%s"' % re.escape(dom_id), page), f"missing id={dom_id}"


def test_dom_ids_are_unique(page):
    ids = re.findall(r'\bid="([^"]+)"', page)
    duplicates = {i for i in ids if ids.count(i) > 1}
    assert not duplicates


def test_no_tailwind_no_axios(page):
    assert "cdn.tailwindcss.com" not in page
    assert "axios" not in page


def test_module_script_tag(page):
    assert re.search(r'<script\s+type="module"\s+src="/static/js/app\.js"\s*>\s*</script>', page)
    assert "scripts.js" not in page


def test_language_select_has_six_languages(page):
    select = re.search(r'<select[^>]*id="languageSelect"[^>]*>(.*?)</select>', page, re.S)
    assert select
    codes = re.findall(r'<option value="([a-z]{2})"', select.group(1))
    assert sorted(codes) == sorted(["en", "tr", "de", "es", "fr", "ru"])


def test_old_script_deleted():
    assert not (ROOT / "static" / "scripts.js").exists()
    for name in ("i18n.js", "radar.js", "alerts.js", "app.js"):
        assert (ROOT / "static" / "js" / name).is_file()


def _theme_block(css: str, theme: str) -> str:
    match = re.search(r':root\[data-theme="%s"\]\s*\{([^}]*)\}' % theme, css)
    assert match, f"no :root[data-theme=\"{theme}\"] block"
    return match.group(1)


def _declarations(block: str) -> dict:
    return {
        name.strip(): value.strip()
        for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", block)
    }


@pytest.mark.parametrize("theme,expected", [("dark", DARK), ("light", LIGHT)])
def test_theme_tokens(css, theme, expected):
    declared = _declarations(_theme_block(css, theme))
    for token in TOKENS:
        assert token in declared, f"{theme} theme lacks {token}"
        assert declared[token].upper() == expected[token].upper(), f"{theme} {token}"


def test_reduced_motion_block(css):
    assert re.search(r"@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)", css)


def test_fonts(page, css):
    assert "JetBrains+Mono" in page and "Inter" in page
    assert "JetBrains Mono" in css


def test_footer_carries_the_author_signature(page):
    footer = re.search(r'<footer class="footer">(.*?)</footer>', page, re.S)
    assert footer
    assert re.search(r'<a[^>]*href="https://github\.com/U-C4N"[^>]*>\s*U-C4N\s*</a>', footer.group(1))
