"""User-facing CLI/TUI strings for the 20 interface languages.

English (``_EN``, the source of every key) and Turkish (``_TR``) live here; the
other languages live in ``flightradar/locales/<code>.py`` and are imported on
first use. Keys are dotted (``mode.alert``, ``col.callsign``) so that a snapshot
mode maps straight to its label: ``t("mode." + snapshot.mode, lang)``. Templates
use ``str.format`` placeholders; every language uses the same placeholders.
"""

from __future__ import annotations

import importlib

from .geo import compass_point
from .languages import DEFAULT_LANG, LANGS, base_code, normalize_lang

UNKNOWN = "—"

_EN: dict[str, str] = {
    # -- app / header
    "app.title": "FLIGHT-RADAR",
    "app.tagline": "Terminal flight radar with geofence alerts",
    "header.live": "LIVE",
    "header.paused": "PAUSED",
    "header.location": "{lat} {lon}",
    "header.alert_radius": "alert {radius} km",
    "header.range": "range {range} km",
    "header.source": "{source}",
    # -- table columns
    "col.callsign": "CALLSIGN",
    "col.distance": "DIST",
    "col.look": "LOOK",
    "col.altitude": "ALT",
    "col.speed": "SPEED",
    "col.type": "TYPE",
    "col.registration": "REG",
    "col.country": "COUNTRY",
    "col.squawk": "SQUAWK",
    "col.vrate": "V/S",
    "col.track": "TRK",
    "col.eta": "ETA",
    # -- panels
    "panel.aircraft": "AIRCRAFT",
    "panel.selected": "SELECTED",
    "panel.events": "EVENTS",
    "panel.help": "HELP",
    "panel.radar": "RADAR",
    # -- modes (Snapshot.mode)
    "mode.alert": "ALERT",
    "mode.near": "NEAR",
    "mode.idle": "IDLE",
    "mode.quiet": "QUIET HOURS",
    "mode.rate-limited": "RATE LIMITED",
    "mode.error": "ERROR",
    "mode.starting": "STARTING",
    # -- views
    "view.top": "top",
    "view.sky": "sky",
    # -- key help (footer)
    "key.quit": "quit",
    "key.refresh": "refresh",
    "key.radius": "alert",
    "key.range": "range",
    "key.view": "view",
    "key.mute": "mute",
    "key.unmute": "unmute",
    "key.select": "select",
    "key.help": "help",
    "key.close": "close",
    "key.language": "language",
    # -- help overlay
    "help.title": "Keys",
    "help.quit": "q  quit and write the stop record",
    "help.refresh": "r  refresh now",
    "help.radius": "+ / -  alert radius ±1 km (±5 km above 20 km)",
    "help.range": "[ / ]  radar range ∓/± 10 km",
    "help.view": "v  switch between top view and sky view",
    "help.mute": "m  mute or unmute alerts",
    "help.select": "↑ / ↓  select an aircraft",
    "help.help": "?  show or hide this help",
    "help.language": "l  choose the interface language",
    "help.sky": "Sky view: centre = straight up, edge = horizon, north at the top.",
    # -- language picker
    "lang.title": "Language",
    "lang.hint": "arrows move · enter apply · esc close",
    "lang.current": "current",
    # -- status line
    "status.credits": "credits {credits}",
    "status.next": "next {time}",
    "status.log": "log {path}",
    "status.no_log": "log off",
    "status.muted": "MUTED",
    "status.aircraft": "{count} aircraft",
    "status.inside": "{count} inside",
    "status.approaching": "{count} approaching",
    "status.polling": "polling…",
    "status.updated": "updated {time}",
    "status.quiet_until": "quiet until {hour}:00",
    "status.retry_in": "retry in {seconds} s",
    # -- events
    "event.enter": "▲ ENTER {label} {distance} km · {compass} {elevation}°",
    "event.exit": "▼ EXIT {label} · closest {min_distance} km",
    "event.enter_short": "ENTER",
    "event.exit_short": "EXIT",
    "event.toast": "{label} is inside the {radius} km radius ({distance} km)",
    "event.none": "No alerts yet",
    "event.started": "Watching {lat}, {lon} · alert {radius} km · range {range} km · {source}",
    "event.stopped": "Stopped",
    "event.radius_changed": "Alert radius {radius} km",
    "event.range_changed": "Range {range} km",
    "event.muted": "Alerts muted",
    "event.unmuted": "Alerts on",
    "event.lang_changed": "Language set to {name}.",
    # -- notifications
    "notify.title": "✈ {label} · {distance} km",
    "notify.message": "{compass} {elevation}° · {altitude} m · {speed} km/h",
    # -- selected aircraft panel
    "sel.none": "No aircraft selected",
    "sel.distance": "distance {distance} km",
    "sel.look": "look {compass} {elevation}°",
    "sel.altitude": "altitude {altitude} m",
    "sel.speed": "speed {speed} km/h",
    "sel.track": "heading {track}°",
    "sel.vrate": "vertical {vrate} m/s",
    "sel.squawk": "squawk {squawk}",
    "sel.registration": "registration {registration}",
    "sel.type": "type {type}",
    "sel.country": "country {country}",
    "sel.on_ground": "on ground",
    "sel.climbing": "climbing",
    "sel.descending": "descending",
    "sel.level": "level",
    "sel.approaching": "closest approach in {minutes} min",
    "sel.inside": "inside the alert radius",
    # -- units
    "unit.km": "km",
    "unit.m": "m",
    "unit.kmh": "km/h",
    "unit.ms": "m/s",
    "unit.min": "min",
    "unit.s": "s",
    # -- compass (8 and 16 points; keys are the English abbreviations)
    "compass.N": "N",
    "compass.NNE": "NNE",
    "compass.NE": "NE",
    "compass.ENE": "ENE",
    "compass.E": "E",
    "compass.ESE": "ESE",
    "compass.SE": "SE",
    "compass.SSE": "SSE",
    "compass.S": "S",
    "compass.SSW": "SSW",
    "compass.SW": "SW",
    "compass.WSW": "WSW",
    "compass.W": "W",
    "compass.WNW": "WNW",
    "compass.NW": "NW",
    "compass.NNW": "NNW",
    "compass.name.N": "north",
    "compass.name.E": "east",
    "compass.name.S": "south",
    "compass.name.W": "west",
    "compass.zenith": "zenith",
    "compass.horizon": "horizon",
    # -- errors and hints
    "error.no_location": "No location set. Save your home with: flightradar config set-home 48.86 2.35 (or pass --lat and --lon).",
    "error.lat": "Latitude must be between -90 and 90.",
    "error.lon": "Longitude must be between -180 and 180.",
    "error.radius": "The alert radius must be between 0.5 and 250 km.",
    "error.range": "The range must be between the alert radius and 250 km.",
    "error.quiet_hours": "Quiet hours look like 23-7 (start and end hour, 0-23).",
    "error.source": "Unknown source {source}. Use adsbfi, adsblol or opensky.",
    "error.lang": "Unknown language {lang}. Use a code such as en, de, ja (see flightradar lang).",
    "error.config_key": "Unknown config key {key}.",
    "error.config_value": "Invalid value for {key}: {value}",
    "error.source_failed": "Data source error: {message}",
    "error.network": "Network error: {message}",
    "error.rate_limited": "Rate limit reached; next try in {seconds} s.",
    "error.opensky_credentials": "Tip: set OPENSKY_CLIENT_ID and OPENSKY_CLIENT_SECRET for 4000 OpenSky credits a day.",
    "error.adsblol_key": "Tip: set ADSBLOL_API_KEY to poll adsb.lol every 90 s instead of 180 s.",
    "error.textual_missing": "The terminal UI needs Textual: pip install \"textual>=8.2,<9\" (or use --headless).",
    "error.log_missing": "No log file at {path}.",
    "error.log_write": "Cannot write the log file {path}: {message}",
    "error.notify_failed": "Notification backend {backend} failed; alerts still go to the log.",
    "error.no_aircraft": "No aircraft within {range} km.",
    # -- CLI
    "cli.description": "Flight-Radar: watch the sky around you and get an alert when an aircraft comes close.",
    "cli.watch": "Open the radar and alert when an aircraft enters the radius.",
    "cli.once": "Print the aircraft within range once and exit.",
    "cli.log": "Show, summarise or export the alert log.",
    "cli.config": "Show or change the saved settings.",
    "cli.lang": "Choose the interface language.",
    "cli.home_saved": "Home saved: {lat}, {lon} ({alt} m).",
    "cli.config_saved": "Saved {key} = {value}.",
    "cli.config_path": "Config file: {path}",
    "cli.config_empty": "No saved settings yet.",
    "cli.settings_saved": "Settings saved to {path}.",
    "cli.headless_status": "{time} {mode} · {count} aircraft · {inside} inside · next {next} s",
    "cli.interrupted": "Stopped by the user.",
    "cli.log_path": "Alert log: {path}",
    "cli.log_empty": "The log is empty.",
    "cli.exported": "{count} rows written to {path}.",
    "cli.attribution": "{attribution}",
    # -- log statistics
    "stats.title": "Alert log summary",
    "stats.alerts": "Alerts",
    "stats.passes": "Passes",
    "stats.unique": "Unique aircraft",
    "stats.closest": "Closest pass",
    "stats.closest_value": "{label} · {distance} km · {time}",
    "stats.busiest_hour": "Busiest hour",
    "stats.first": "First record",
    "stats.last": "Last record",
    "stats.by_hour": "Alerts by hour",
    "stats.none": "none",
    "log.col.time": "TIME",
    "log.col.kind": "KIND",
    "log.col.aircraft": "AIRCRAFT",
    "log.col.distance": "DIST",
    "log.col.closest": "CLOSEST",
    "log.col.duration": "DURATION",
    "log.kind.start": "start",
    "log.kind.stop": "stop",
    "log.kind.enter": "enter",
    "log.kind.exit": "exit",
}

_TR: dict[str, str] = {
    "app.title": "FLIGHT-RADAR",
    "app.tagline": "Bölge uyarılı terminal uçuş radarı",
    "header.live": "CANLI",
    "header.paused": "DURAKLATILDI",
    "header.location": "{lat} {lon}",
    "header.alert_radius": "alarm {radius} km",
    "header.range": "menzil {range} km",
    "header.source": "{source}",
    "col.callsign": "ÇAĞRI",
    "col.distance": "MESAFE",
    "col.look": "BAK",
    "col.altitude": "İRTİFA",
    "col.speed": "HIZ",
    "col.type": "TİP",
    "col.registration": "TESCİL",
    "col.country": "ÜLKE",
    "col.squawk": "SQUAWK",
    "col.vrate": "D/H",
    "col.track": "ROTA",
    "col.eta": "VARIŞ",
    "panel.aircraft": "UÇAKLAR",
    "panel.selected": "SEÇİLİ",
    "panel.events": "OLAYLAR",
    "panel.help": "YARDIM",
    "panel.radar": "RADAR",
    "mode.alert": "ALARM",
    "mode.near": "YAKIN",
    "mode.idle": "SAKİN",
    "mode.quiet": "SESSİZ SAATLER",
    "mode.rate-limited": "KOTA DOLDU",
    "mode.error": "HATA",
    "mode.starting": "BAŞLIYOR",
    "view.top": "üstten",
    "view.sky": "gökyüzü",
    "key.quit": "çık",
    "key.refresh": "yenile",
    "key.radius": "alarm",
    "key.range": "menzil",
    "key.view": "görünüm",
    "key.mute": "sessiz",
    "key.unmute": "sesi aç",
    "key.select": "seç",
    "key.help": "yardım",
    "key.close": "kapat",
    "key.language": "dil",
    "help.title": "Tuşlar",
    "help.quit": "q  çık ve oturum sonu kaydını yaz",
    "help.refresh": "r  şimdi yenile",
    "help.radius": "+ / -  alarm yarıçapı ±1 km (20 km üstünde ±5 km)",
    "help.range": "[ / ]  radar menzili ∓/± 10 km",
    "help.view": "v  üstten görünüm ile gökyüzü görünümü arasında geç",
    "help.mute": "m  uyarıları sessize al veya aç",
    "help.select": "↑ / ↓  uçak seç",
    "help.help": "?  bu yardımı göster veya gizle",
    "help.language": "l  arayüz dilini seç",
    "help.sky": "Gökyüzü görünümü: merkez = tam tepe, kenar = ufuk, kuzey yukarıda.",
    "lang.title": "Dil",
    "lang.hint": "oklar gezinir · enter uygular · esc kapatır",
    "lang.current": "geçerli",
    "status.credits": "kredi {credits}",
    "status.next": "sonraki {time}",
    "status.log": "kayıt {path}",
    "status.no_log": "kayıt kapalı",
    "status.muted": "SESSİZ",
    "status.aircraft": "{count} uçak",
    "status.inside": "{count} içeride",
    "status.approaching": "{count} yaklaşıyor",
    "status.polling": "sorgulanıyor…",
    "status.updated": "güncellendi {time}",
    "status.quiet_until": "{hour}:00'a kadar sessiz",
    "status.retry_in": "{seconds} sn sonra yeniden denenecek",
    "event.enter": "▲ GİRİŞ {label} {distance} km · {compass} {elevation}°",
    "event.exit": "▼ ÇIKIŞ {label} · en yakın {min_distance} km",
    "event.enter_short": "GİRİŞ",
    "event.exit_short": "ÇIKIŞ",
    "event.toast": "{label} {radius} km yarıçapın içinde ({distance} km)",
    "event.none": "Henüz uyarı yok",
    "event.started": "İzleniyor {lat}, {lon} · alarm {radius} km · menzil {range} km · {source}",
    "event.stopped": "Durduruldu",
    "event.radius_changed": "Alarm yarıçapı {radius} km",
    "event.range_changed": "Menzil {range} km",
    "event.muted": "Uyarılar sessize alındı",
    "event.unmuted": "Uyarılar açık",
    "event.lang_changed": "Dil {name} olarak ayarlandı.",
    "notify.title": "✈ {label} · {distance} km",
    "notify.message": "{compass} {elevation}° · {altitude} m · {speed} km/sa",
    "sel.none": "Seçili uçak yok",
    "sel.distance": "mesafe {distance} km",
    "sel.look": "bak {compass} {elevation}°",
    "sel.altitude": "irtifa {altitude} m",
    "sel.speed": "hız {speed} km/sa",
    "sel.track": "rota {track}°",
    "sel.vrate": "dikey {vrate} m/sn",
    "sel.squawk": "squawk {squawk}",
    "sel.registration": "tescil {registration}",
    "sel.type": "tip {type}",
    "sel.country": "ülke {country}",
    "sel.on_ground": "yerde",
    "sel.climbing": "tırmanıyor",
    "sel.descending": "alçalıyor",
    "sel.level": "düz uçuş",
    "sel.approaching": "en yakın geçiş {minutes} dk sonra",
    "sel.inside": "alarm yarıçapının içinde",
    "unit.km": "km",
    "unit.m": "m",
    "unit.kmh": "km/sa",
    "unit.ms": "m/sn",
    "unit.min": "dk",
    "unit.s": "sn",
    "compass.N": "K",
    "compass.NNE": "KKD",
    "compass.NE": "KD",
    "compass.ENE": "DKD",
    "compass.E": "D",
    "compass.ESE": "DGD",
    "compass.SE": "GD",
    "compass.SSE": "GGD",
    "compass.S": "G",
    "compass.SSW": "GGB",
    "compass.SW": "GB",
    "compass.WSW": "BGB",
    "compass.W": "B",
    "compass.WNW": "BKB",
    "compass.NW": "KB",
    "compass.NNW": "KKB",
    "compass.name.N": "kuzey",
    "compass.name.E": "doğu",
    "compass.name.S": "güney",
    "compass.name.W": "batı",
    "compass.zenith": "tepe noktası",
    "compass.horizon": "ufuk",
    "error.no_location": "Konum ayarlı değil. Evinizi kaydedin: flightradar config set-home 48.86 2.35 (veya --lat ve --lon verin).",
    "error.lat": "Enlem -90 ile 90 arasında olmalı.",
    "error.lon": "Boylam -180 ile 180 arasında olmalı.",
    "error.radius": "Alarm yarıçapı 0.5 ile 250 km arasında olmalı.",
    "error.range": "Menzil, alarm yarıçapı ile 250 km arasında olmalı.",
    "error.quiet_hours": "Sessiz saatler 23-7 biçiminde olmalı (başlangıç ve bitiş saati, 0-23).",
    "error.source": "Bilinmeyen kaynak {source}. adsbfi, adsblol veya opensky kullanın.",
    "error.lang": "Bilinmeyen dil {lang}. en, de, ja gibi bir kod kullanın (bkz. flightradar lang).",
    "error.config_key": "Bilinmeyen ayar anahtarı {key}.",
    "error.config_value": "{key} için geçersiz değer: {value}",
    "error.source_failed": "Veri kaynağı hatası: {message}",
    "error.network": "Ağ hatası: {message}",
    "error.rate_limited": "Sorgu sınırına ulaşıldı; {seconds} sn sonra yeniden denenecek.",
    "error.opensky_credentials": "İpucu: günde 4000 OpenSky kredisi için OPENSKY_CLIENT_ID ve OPENSKY_CLIENT_SECRET ayarlayın.",
    "error.adsblol_key": "İpucu: adsb.lol'u 180 sn yerine 90 sn'de bir sorgulamak için ADSBLOL_API_KEY ayarlayın.",
    "error.textual_missing": "Terminal arayüzü Textual ister: pip install \"textual>=8.2,<9\" (veya --headless kullanın).",
    "error.log_missing": "{path} konumunda kayıt dosyası yok.",
    "error.log_write": "Kayıt dosyası {path} yazılamıyor: {message}",
    "error.notify_failed": "{backend} bildirimi başarısız; uyarılar yine de kayda yazılıyor.",
    "error.no_aircraft": "{range} km içinde uçak yok.",
    "cli.description": "Flight-Radar: çevrenizdeki gökyüzünü izleyin, bir uçak yaklaşınca uyarı alın.",
    "cli.watch": "Radarı açar ve bir uçak yarıçapa girince uyarır.",
    "cli.once": "Menzildeki uçakları bir kez yazdırır ve çıkar.",
    "cli.log": "Uyarı kaydını gösterir, özetler veya dışa aktarır.",
    "cli.config": "Kayıtlı ayarları gösterir veya değiştirir.",
    "cli.lang": "Arayüz dilini seçer.",
    "cli.home_saved": "Ev konumu kaydedildi: {lat}, {lon} ({alt} m).",
    "cli.config_saved": "{key} = {value} kaydedildi.",
    "cli.config_path": "Ayar dosyası: {path}",
    "cli.config_empty": "Henüz kayıtlı ayar yok.",
    "cli.settings_saved": "Ayarlar {path} dosyasına kaydedildi.",
    "cli.headless_status": "{time} {mode} · {count} uçak · {inside} içeride · sonraki {next} sn",
    "cli.interrupted": "Kullanıcı tarafından durduruldu.",
    "cli.log_path": "Uyarı kaydı: {path}",
    "cli.log_empty": "Kayıt boş.",
    "cli.exported": "{path} dosyasına {count} satır yazıldı.",
    "cli.attribution": "{attribution}",
    "stats.title": "Uyarı kaydı özeti",
    "stats.alerts": "Uyarılar",
    "stats.passes": "Geçişler",
    "stats.unique": "Farklı uçak",
    "stats.closest": "En yakın geçiş",
    "stats.closest_value": "{label} · {distance} km · {time}",
    "stats.busiest_hour": "En yoğun saat",
    "stats.first": "İlk kayıt",
    "stats.last": "Son kayıt",
    "stats.by_hour": "Saate göre uyarılar",
    "stats.none": "yok",
    "log.col.time": "ZAMAN",
    "log.col.kind": "TÜR",
    "log.col.aircraft": "UÇAK",
    "log.col.distance": "MESAFE",
    "log.col.closest": "EN YAKIN",
    "log.col.duration": "SÜRE",
    "log.kind.start": "başlangıç",
    "log.kind.stop": "bitiş",
    "log.kind.enter": "giriş",
    "log.kind.exit": "çıkış",
}

STRINGS: dict[str, dict[str, str]] = {"en": _EN, "tr": _TR}
"""Loaded tables; locale modules are added here the first time they are used."""

_FAILED: set[str] = set()  # codes whose locale module is missing or broken


def _load(code: str) -> dict[str, str] | None:
    """The table for a supported code, importing flightradar.locales.<code> once."""
    loaded = STRINGS.get(code)
    if loaded is not None:
        return loaded
    if code not in LANGS or code in _FAILED:
        return None
    try:
        module = importlib.import_module(f"flightradar.locales.{code}")
        strings = getattr(module, "STRINGS")
        if not isinstance(strings, dict):
            raise TypeError(f"flightradar.locales.{code}.STRINGS is not a dict")
    except Exception:  # missing or broken locale: fall back to English silently
        _FAILED.add(code)
        return None
    STRINGS[code] = strings
    return strings


def _lang(lang: str | None) -> str:
    """Normalise "tr_TR", "TR-tr" or None to a supported code ("en" when unknown)."""
    return normalize_lang(lang)


def table(code: str | None) -> dict[str, str]:
    """The loaded table for a language tag; ``{}`` when unsupported or its module is missing."""
    return _load(base_code(code)) or {}


def available_languages() -> tuple[str, ...]:
    """Codes of ``languages.LANGS`` whose table loads, in picker order."""
    return tuple(code for code in LANGS if _load(code))


def t(key: str, lang: str | None = DEFAULT_LANG, **kw) -> str:
    """Translated text for key: the language, then English, then the key itself."""
    template = (_load(_lang(lang)) or {}).get(key)
    if template is None:
        template = STRINGS[DEFAULT_LANG].get(key, key)
    if not kw:
        return template
    try:
        return template.format(**kw)
    except (KeyError, IndexError, ValueError):
        return template


def compass(bearing_deg: float | None, lang: str | None = DEFAULT_LANG, points: int = 8) -> str:
    """Localised compass point for a bearing (8 or 16 points); "—" when unknown."""
    if bearing_deg is None:
        return UNKNOWN
    return t("compass." + compass_point(bearing_deg, points=points), lang)
