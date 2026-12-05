<div align="center">

# ✈ Flight-Radar

**The aircraft around you, live, in your browser or in your terminal.**<br>
Set a radius in km and get an alert the moment something flies into it.

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3DDC97?logo=python&logoColor=white)](https://www.python.org/)
[![Version 2.0.0](https://img.shields.io/badge/version-2.0.0-4CC9F0)](#changelog)
[![20 languages](https://img.shields.io/badge/languages-20-FFB547)](#languages)
[![License: MIT](https://img.shields.io/badge/license-MIT-8A97B0)](LICENSE)

<img src="docs/screenshots/web-radar.png" width="100%"
     alt="Flight-Radar web app: a radar scope with live aircraft around Paris, the closest aircraft, alert events and the flight table">

</div>

Flight-Radar is one Python core (`flightradar/`) with two front ends:

- **Web app**: a radar scope in the browser with a top-down view and a sky view, the closest
  aircraft and where to look for it, a flight table and alerts.
- **Terminal radar**: the same radar drawn with braille dots. When an aircraft enters your
  radius you get a desktop notification, a sound and, if you want, a push on your phone
  (ntfy). Every alert is written to a log file.

No account and no API key are needed. The default data source is the open
[adsb.fi](https://adsb.fi) network.

## Contents

- [Screenshots](#screenshots)
- [Quick start](#quick-start)
- [Web app](#web-app)
- [Terminal radar](#terminal-radar)
- [Languages](#languages)
- [Alerts](#alerts)
- [Alert log](#alert-log)
- [Data sources and limits](#data-sources-and-limits)
- [Development](#development)
- [Changelog](#changelog)

## Screenshots

### Web

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/web-sky-light.png" alt="Sky view in the light theme, with the page in Turkish"></td>
    <td width="50%"><img src="docs/screenshots/web-details.png" alt="Flight details dialog of one aircraft"></td>
  </tr>
  <tr>
    <td align="center"><sub>Sky view, light theme, Turkish</sub></td>
    <td align="center"><sub>Details of one aircraft</sub></td>
  </tr>
</table>

### Terminal

<img src="docs/screenshots/terminal-radar.png" width="100%"
     alt="Terminal radar: braille radar scope, aircraft table, selected aircraft and alert events">

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/terminal-sky.png" alt="Terminal radar in sky view, in Turkish"></td>
    <td width="50%"><img src="docs/screenshots/terminal-languages.png" alt="Language picker with pixel-art flags, opened over the radar"></td>
  </tr>
  <tr>
    <td align="center"><sub>Sky view, in Turkish</sub></td>
    <td align="center"><sub>Language picker (press <code>l</code>)</sub></td>
  </tr>
</table>

All screenshots show live adsb.fi data around Paris.

## Quick start

Flight-Radar needs Python 3.11 or newer.

```bash
git clone https://github.com/U-C4N/Flight-Radar.git
cd Flight-Radar
pip install -r requirements.txt   # runtime dependencies + pytest
pip install -e .                  # installs the `flightradar` command
```

**In the browser**

```bash
python app.py
# then open http://127.0.0.1:5000
```

**In the terminal**

```bash
flightradar config set-home 48.86 2.35    # your location, saved once
flightradar watch --radius 15             # alert when an aircraft comes within 15 km
```

Without installing the command, `python -m flightradar watch --radius 15` does the same.

## Web app

- **Radar scope** with two views: top-down (a map around you) and sky (the centre is straight
  up, the edge is the horizon). Aircraft are coloured by altitude.
- **Closest aircraft** card that tells you where to look: the compass direction and the angle
  above the horizon.
- **Alert radius** slider. An aircraft that comes inside it turns red, is added to the event
  list and can play a sound or send a browser notification. Events download as JSONL or CSV.
- **Flight table** with distance, look angle, altitude, speed, heading, country and type. One
  click opens the full details of an aircraft; the table downloads as a JPG.
- Dark and light theme, 6 languages, and a layout that also works on a phone.

The page asks the browser for your location. If you say no, you type the coordinates yourself.
The app itself never looks your position up from your IP address.

The data source is chosen with the `FLIGHTRADAR_SOURCE` environment variable: `adsbfi`
(default), `adsblol` or `opensky`.

```bash
FLIGHTRADAR_SOURCE=opensky python app.py              # macOS, Linux
$env:FLIGHTRADAR_SOURCE = "opensky"; python app.py    # Windows PowerShell
```

## Terminal radar

### Commands

| Command | What it does |
|---|---|
| `flightradar watch` | Live radar with alerts (`--headless` prints text lines, for servers) |
| `flightradar once` | Print the aircraft in range once and exit (`--json` for JSON) |
| `flightradar lang` | Choose the interface language with a flag picker |
| `flightradar lang CODE` | Set the language directly, by code or by name |
| `flightradar log show` | Show logged events (`--since YYYY-MM-DD`, `--kind enter\|exit`, `--limit N`, `--path PATH`) |
| `flightradar log stats` | Summary: alerts, passes, unique aircraft, closest pass, busiest hour |
| `flightradar log export --csv OUT` | Export enter and exit events to CSV |
| `flightradar config show` | Print the saved settings |
| `flightradar config set-home LAT LON [--alt M]` | Save your home location |
| `flightradar config set KEY VALUE` | Save one setting |

`flightradar config set` knows these keys: `lat`, `lon`, `alt_m`, `radius_km`, `range_km`,
`max_alt_m`, `include_ground`, `source`, `log_path`, `sound`, `desktop`, `ntfy_topic`, `lang`,
`quiet_hours`.

### Keys in the radar

| Key | Action |
|---|---|
| `q` | Quit |
| `r` | Refresh now |
| `+` / `-` | Alert radius ±1 km (±5 km above 20 km) |
| `[` / `]` | Range −/+ 10 km |
| `v` | Switch between top view and sky view |
| `m` | Mute or unmute alerts |
| `↑` / `↓` | Select an aircraft |
| `l` | Choose the interface language |
| `?` | Help |

### Options of `watch`

| Option | Meaning |
|---|---|
| `--lat LAT --lon LON` | Observer position (otherwise the saved home) |
| `--alt M` | Observer altitude in metres |
| `--radius KM` | Alert radius in km, 0.5 to 250 (default 10) |
| `--range KM` | Radar range in km (default 3 × radius, at least 30) |
| `--max-alt M` | Ignore aircraft above this altitude |
| `--include-ground` | Also alert for aircraft on the ground |
| `--source adsbfi\|adsblol\|opensky` | Data source (default `adsbfi`) |
| `--log PATH` / `--no-log` | Change the log file / do not write a log |
| `--no-sound`, `--no-desktop` | No alert sound / no desktop notification |
| `--ntfy TOPIC` | Also push alerts to an ntfy topic |
| `--quiet-hours 23-7` | No polling between these local hours |
| `--lang CODE` | Language for this run only |
| `--headless` | No full-screen radar: one text line per event and per poll |
| `--save` | Save home, radius, range, source, language and ntfy topic as defaults |

`once` takes `--lat --lon --range --source --json --lang`.

## Languages

The terminal radar and every `flightradar` command speak 20 languages. English is the default.
Changing it takes one command, and you never have to open a settings file:

```bash
flightradar lang            # opens the flag picker: arrow keys, then Enter
flightradar lang tr         # or name it directly, by code ...
flightradar lang türkçe     # ... or by name: turkish, turkce, deutsch, japanese, 日本語
```

<p align="center">
  <img src="docs/screenshots/lang-picker.png" width="72%"
       alt="The flag picker that flightradar lang opens: 20 languages with pixel-art flags">
</p>

The choice is saved and used by every command from then on. Inside the radar, `l` opens the
same picker without leaving it. `--lang CODE` changes the language for one run only. Where
there is no terminal to draw in (a pipe, a script), `flightradar lang` prints the list of
languages instead. The program does not guess a language from your system settings.

<table>
  <tr><td><code>en</code> English</td><td><code>tr</code> Türkçe</td><td><code>de</code> Deutsch</td><td><code>fr</code> Français</td><td><code>es</code> Español</td></tr>
  <tr><td><code>it</code> Italiano</td><td><code>pt</code> Português</td><td><code>nl</code> Nederlands</td><td><code>pl</code> Polski</td><td><code>sv</code> Svenska</td></tr>
  <tr><td><code>fi</code> Suomi</td><td><code>el</code> Ελληνικά</td><td><code>cs</code> Čeština</td><td><code>ro</code> Română</td><td><code>hu</code> Magyar</td></tr>
  <tr><td><code>uk</code> Українська</td><td><code>ru</code> Русский</td><td><code>zh</code> 简体中文</td><td><code>ja</code> 日本語</td><td><code>ko</code> 한국어</td></tr>
</table>

The web app has its own language menu with 6 of them (English, Türkçe, Deutsch, Español,
Français, Русский) and remembers your choice in the browser.

## Alerts

- **Radius in km**: an aircraft triggers one `enter` alert when it comes within the radius.
- **No flapping**: it only counts as gone (`exit`) once it is farther than the radius plus a
  margin (`max(0.5 km, 10 % of the radius)`) or has been missing for a few polls. An aircraft
  that circles on the edge alerts once, not ten times.
- **Quiet hours**: `--quiet-hours 23-7` pauses polling, and so alerts, during those local hours.
- **Desktop notification** on Windows, macOS and Linux, with a sound. `m` mutes in the radar;
  `--no-sound` and `--no-desktop` turn them off.
- **Phone push**: `--ntfy my-topic` sends each alert to `https://ntfy.sh/my-topic`.

## Alert log

Every event is appended as one JSON object per line to `alerts.jsonl` in the user data folder
(`%LOCALAPPDATA%\flightradar\flightradar\alerts.jsonl` on Windows,
`~/.local/share/flightradar/alerts.jsonl` on Linux). `--log PATH` changes the file, `--no-log`
turns the log off, and `flightradar log stats` ends with the path it read.

```json
{"kind": "enter", "icao24": "49328b", "label": "NJE4ZN", "ts": "2026-12-05T17:14:27Z", "distance_km": 5.952258893083675, "min_distance_km": 5.952258893083675, "altitude_m": 1524.0, "bearing_deg": 190.7237901549879, "elevation_deg": 14.330120012444397, "radius_km": 20.0, "entered_at": "2026-12-05T17:14:27Z", "exited_at": null, "v": 1}
```

An `exit` record has the same fields with `exited_at` filled in and a `duration_s`; its
`min_distance_km` is the closest point of the pass. `start` and `stop` records mark each
session.

<p align="center">
  <img src="docs/screenshots/cli.png" width="78%"
       alt="A terminal session: flightradar once, flightradar lang türkçe, then flightradar log stats answering in Turkish">
</p>

```bash
flightradar log show --since 2026-12-01 --kind enter
flightradar log stats
flightradar log export --csv alerts.csv
```

## Data sources and limits

| Source | Notes |
|---|---|
| `adsbfi` (default) | adsb.fi open data, no key, 1 request per second per IP. Credit: "Data: adsb.fi (https://adsb.fi)". |
| `adsblol` | adsb.lol, data under ODbL. One call every 180 s without a key, every 90 s with `ADSBLOL_API_KEY`. |
| `opensky` | The OpenSky Network, for research and non-commercial use only. |

OpenSky works with OAuth2 client credentials only (username and password stopped working on
2026-03-18). Set `OPENSKY_CLIENT_ID` and `OPENSKY_CLIENT_SECRET` to get 4000 credits a day
instead of the anonymous 400 (active feeders get 8000). Anonymous data has a 10 s resolution,
authenticated data 5 s. airplanes.live now needs a paid key and is not supported.

Respect the terms of each community network and keep its credit visible. The radar footer and
the web page show it for you.

## Development

```bash
python -m pytest          # Python tests
node --test tests/web/    # tests of the web page logic
```

```text
flightradar/        the core: geometry, data sources, alerts, log, notifications
  cli.py            the flightradar command
  tui/              terminal radar and language picker (Textual)
  locales/          interface strings, one file per language
app.py              the Flask web app
templates/ static/  the web page, its styles and scripts
tests/              pytest and node tests
```

## Changelog

### 2.0

- One shared `flightradar` core for geometry, data sources, alerts, the log and notifications.
- New terminal radar, `flightradar watch`, with km-radius alerts, desktop, sound and ntfy
  notifications and a JSONL alert log (`log show`, `log stats`, `log export --csv`).
- Redesigned web app on the same core. adsb.fi is the default source; OpenSky uses OAuth2.
- 20 interface languages with a flag picker, and `flightradar lang` to switch in one command.

## License

MIT. See [LICENSE](LICENSE).

## Author

<p align="left">
<b>Umutcan Edizaslan</b>
<a href="https://github.com/U-C4N" target="blank"><img align="center" src="https://raw.githubusercontent.com/tandpfun/skill-icons/main/icons/Github-Dark.svg" alt="GitHub" height="30" width="40" /></a>
<a href="https://x.com/UEdizaslan" target="blank"><img align="center" src="https://raw.githubusercontent.com/tandpfun/skill-icons/main/icons/Twitter.svg" alt="X" height="30" width="40" /></a>
<a href="https://discord.gg/2Tutcj6u" target="blank"><img align="center" src="https://raw.githubusercontent.com/tandpfun/skill-icons/main/icons/Discord.svg" alt="Discord" height="30" width="40" /></a>
</p>

<p align="center"><sub>Made by <a href="https://github.com/U-C4N"><b>U-C4N</b></a></sub></p>
