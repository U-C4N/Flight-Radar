// Page logic for Flight-Radar v2. Runs only in a browser with a document; importing the
// other modules (i18n.js, radar.js, alerts.js) never needs this file.

import { LANGUAGES, t } from "./i18n.js";
import { RadarScope, AIRCRAFT_GLYPH, altitudeColor, formatLook } from "./radar.js";
import { Geofence, closestApproach, eventsToJsonl, eventsToCsv, playBeep } from "./alerts.js";

const VERSION = "2.0.0";
const PREFS_KEY = "flightradar.prefs";
const LOCATION_KEY = "flightradar.location";
const THEME_KEY = "flightradar.theme";
const HTML2CANVAS_URL = "https://html2canvas.hertzen.com/dist/html2canvas.min.js";
const MIN_REFRESH_S = 10;
const APPROACH_WINDOW_MIN = 10;
const RANGE_MIN = 10;
const RANGE_MAX = 250;
const ALERT_MIN = 0.5;
const ALERT_MAX = 250;

const $ = (id) => document.getElementById(id);
const isNum = (v) => typeof v === "number" && Number.isFinite(v);

// ------------------------------------------------------------------ storage

function load(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function save(key, value) {
  try {
    localStorage.setItem(key, typeof value === "string" ? value : JSON.stringify(value));
  } catch { /* private mode: settings live for this visit only */ }
}

// ------------------------------------------------------------------ state

const state = {
  lang: "en",
  view: "top",
  rangeKm: 100,
  alertKm: 10,
  sound: true,
  notify: false,
  live: true,
  location: null,
  flights: [],
  data: null,
  selected: null,
  events: [],
  approaching: new Map(),
  nextAt: null,
  timer: 0,
  abort: null,
  loading: false,
  liveState: "connecting",
  freshEvents: new Set(),
};

let radar = null;
let geofence = null;
let audioCtx = null;
let fetchDebounce = 0;

// ------------------------------------------------------------------ formatting

const L = (key, vars) => t(state.lang, key, vars);

function nf(digits = 0) {
  return new Intl.NumberFormat(state.lang, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function fmtKm(km) {
  if (!isNum(km)) return "—";
  return nf(km < 100 ? 1 : 0).format(km);
}

function fmtInt(v) {
  return isNum(v) ? nf(0).format(v) : "—";
}

function fmtRadius(km) {
  return nf(km < 10 && km % 1 ? 1 : 0).format(km);
}

function fmtClock(date) {
  return date.toLocaleTimeString(state.lang, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

function fmtCoord(value, pos, neg) {
  return `${Math.abs(value).toFixed(3)}° ${value >= 0 ? pos : neg}`;
}

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k === "style") node.style.cssText = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const child of [].concat(children)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function svg(markup, cls) {
  const wrap = document.createElement("span");
  wrap.innerHTML = `<svg class="${cls}" viewBox="0 0 20 20" aria-hidden="true">${markup}</svg>`;
  return wrap.firstChild;
}

/** Aircraft silhouette turned to its track, or a dot when the track is unknown. */
function aircraftIcon(trackDeg) {
  const shape = isNum(trackDeg)
    ? `<path transform="rotate(${Math.round(trackDeg)})" d="${AIRCRAFT_GLYPH}"/>`
    : '<circle r="4"/>';
  const wrap = document.createElement("span");
  wrap.innerHTML = `<svg viewBox="-10 -10 20 20" aria-hidden="true">${shape}</svg>`;
  return wrap.firstChild;
}

function valueWithUnit(value, unitKey) {
  if (value === "—") return el("span", { class: "muted", text: "—" });
  return el("span", {}, [value, el("span", { class: "unit", text: L(unitKey) })]);
}

// ------------------------------------------------------------------ language & theme

function applyLanguage() {
  document.documentElement.lang = state.lang;
  document.title = L("pageTitle");
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    node.textContent = L(node.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-aria]").forEach((node) => {
    node.setAttribute("aria-label", L(node.dataset.i18nAria));
  });
  document.querySelectorAll("[data-i18n-title]").forEach((node) => {
    node.setAttribute("title", L(node.dataset.i18nTitle));
  });
  $("languageSelect").value = state.lang;
  $("versionText").textContent = L("version", { v: VERSION });
  radar?.setData({ lang: state.lang });
  renderAll();
}

function setTheme(theme, { persist = true } = {}) {
  document.documentElement.setAttribute("data-theme", theme);
  if (persist) save(THEME_KEY, theme);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", theme === "light" ? "#F4F6FB" : "#0B1220");
  $("themeToggle").setAttribute("aria-pressed", String(theme === "light"));
  radar?.readTheme();
}

// ------------------------------------------------------------------ preferences

function savePrefs() {
  save(PREFS_KEY, {
    lang: state.lang, view: state.view, rangeKm: state.rangeKm, alertKm: state.alertKm,
    sound: state.sound, notify: state.notify, live: state.live,
  });
}

function loadPrefs() {
  const prefs = load(PREFS_KEY, {});
  const browserLang = (navigator.language || "en").slice(0, 2).toLowerCase();
  state.lang = LANGUAGES.includes(prefs.lang) ? prefs.lang : LANGUAGES.includes(browserLang) ? browserLang : "en";
  state.view = prefs.view === "sky" ? "sky" : "top";
  if (isNum(prefs.rangeKm)) state.rangeKm = clamp(prefs.rangeKm, RANGE_MIN, RANGE_MAX);
  if (isNum(prefs.alertKm)) state.alertKm = clamp(prefs.alertKm, ALERT_MIN, ALERT_MAX);
  if (typeof prefs.sound === "boolean") state.sound = prefs.sound;
  if (typeof prefs.live === "boolean") state.live = prefs.live;
  state.notify = Boolean(prefs.notify) && "Notification" in window && Notification.permission === "granted";
  const loc = load(LOCATION_KEY, null);
  if (loc && isNum(loc.lat) && isNum(loc.lon)) state.location = { lat: loc.lat, lon: loc.lon };
}

function clamp(v, lo, hi) {
  return Math.min(hi, Math.max(lo, v));
}

// Alert radius slider: logarithmic so that small radii get most of the travel.
const SLIDER_STEPS = 1000;
function alertToSlider(km) {
  return Math.round((Math.log(km / ALERT_MIN) / Math.log(ALERT_MAX / ALERT_MIN)) * SLIDER_STEPS);
}
function sliderToAlert(pos) {
  const raw = ALERT_MIN * (ALERT_MAX / ALERT_MIN) ** (pos / SLIDER_STEPS);
  const step = raw < 10 ? 0.5 : raw < 50 ? 1 : 5;
  return clamp(Math.round(raw / step) * step, ALERT_MIN, ALERT_MAX);
}

function paintSlider(input) {
  const min = Number(input.min);
  const max = Number(input.max);
  input.style.setProperty("--fill", `${((Number(input.value) - min) / (max - min)) * 100}%`);
}

// ------------------------------------------------------------------ banner

function showError(message, tone = "error") {
  const banner = $("errorBanner");
  $("errorText").textContent = message;
  banner.dataset.tone = tone;
  banner.hidden = false;
}

function hideError() {
  $("errorBanner").hidden = true;
}

// ------------------------------------------------------------------ live pill

function setLiveState(next) {
  state.liveState = next;
  const pill = $("livePill");
  pill.dataset.state = next;
  const key = { live: "live", loading: "live", paused: "paused", error: "offline", connecting: "connecting" }[next];
  $("liveLabel").textContent = L(state.live ? key : "paused");
  if (!state.live) pill.dataset.state = "paused";
}

function renderSourcePill() {
  const data = state.data;
  const pill = $("sourcePill");
  if (!data) {
    pill.textContent = "—";
    return;
  }
  const parts = [data.source || "—"];
  if (isNum(data.credits_remaining)) parts.push(L("credits", { n: fmtInt(data.credits_remaining) }));
  pill.textContent = parts.join(" · ");
}

function renderAttribution() {
  const node = $("attribution");
  const text = state.data?.attribution;
  node.replaceChildren();
  if (!text) {
    node.textContent = "—";
    return;
  }
  const match = text.match(/https?:\/\/[^\s)]+/);
  if (!match) {
    node.textContent = text;
    return;
  }
  const [before, after] = [text.slice(0, match.index), text.slice(match.index + match[0].length)];
  node.append(before, el("a", { href: match[0], target: "_blank", rel: "noopener", text: match[0] }), after);
}

function tickCountdown() {
  const note = $("scopeNote");
  if (state.view === "sky") {
    note.textContent = L("skyHint");
    return;
  }
  if (!state.live || !state.nextAt) {
    note.textContent = "";
    return;
  }
  const s = Math.max(0, Math.round((state.nextAt - Date.now()) / 1000));
  note.textContent = L("nextRefresh", { s });
}

// ------------------------------------------------------------------ data

function scheduleNext(seconds) {
  clearTimeout(state.timer);
  state.nextAt = Date.now() + seconds * 1000;
  if (state.live) state.timer = setTimeout(fetchFlights, seconds * 1000);
  tickCountdown();
}

async function fetchFlights() {
  if (!state.location) return;
  clearTimeout(state.timer);
  state.abort?.abort();
  const controller = new AbortController();
  state.abort = controller;
  state.loading = true;
  setLiveState("loading");

  const { lat, lon } = state.location;
  const params = new URLSearchParams({ lat: lat.toFixed(5), lon: lon.toFixed(5), radius: String(state.rangeKm) });
  let response;
  let body = null;
  try {
    response = await fetch(`/api/flights?${params}`, { signal: controller.signal, headers: { Accept: "application/json" } });
    body = await response.json().catch(() => null);
  } catch (err) {
    if (err.name === "AbortError") return;
    state.loading = false;
    setLiveState("error");
    showError(L("errorNetwork"));
    scheduleNext(30);
    return;
  }
  state.loading = false;

  if (response.status === 429) {
    const wait = Math.max(MIN_REFRESH_S, Math.round(Number(body?.retry_after_s) || 60));
    setLiveState("error");
    showError(`${L("rateLimited")} ${L("retryIn", { s: wait })}`, "warn");
    scheduleNext(wait);
    return;
  }
  if (!response.ok || !body || !Array.isArray(body.flights)) {
    setLiveState("error");
    showError(L("errorServer", { msg: body?.error || `HTTP ${response.status}` }));
    scheduleNext(60);
    return;
  }

  hideError();
  ingest(body);
  setLiveState("live");
  scheduleNext(Math.max(MIN_REFRESH_S, Number(body.refresh_s) || 15));
}

function ingest(data) {
  state.data = data;
  state.flights = [...data.flights].sort((a, b) => (a.distance_km ?? Infinity) - (b.distance_km ?? Infinity));
  let fetched = data.fetched_at ? new Date(data.fetched_at) : new Date();
  if (Number.isNaN(fetched.getTime())) fetched = new Date();
  $("lastUpdate").textContent = fmtClock(fetched);
  $("lastUpdate").setAttribute("datetime", fetched.toISOString());

  const events = geofence.update(state.flights, Date.now() / 1000);
  computeApproaching();
  if (state.selected && !state.flights.some((f) => f.icao24 === state.selected)) state.selected = null;
  for (const event of events) onAlertEvent(event);
  renderAll();
}

function computeApproaching() {
  state.approaching = new Map();
  for (const f of state.flights) {
    if (geofence.inside.has(f.icao24) || f.on_ground) continue;
    const cpa = closestApproach(f);
    if (cpa && cpa.minutes > 0 && cpa.minutes <= APPROACH_WINDOW_MIN && cpa.distance_km <= state.alertKm) {
      state.approaching.set(f.icao24, cpa);
    }
  }
}

// ------------------------------------------------------------------ alerts

function ensureAudio() {
  if (audioCtx) {
    if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
    return audioCtx;
  }
  const Ctor = window.AudioContext || window.webkitAudioContext;
  if (!Ctor) return null;
  try {
    audioCtx = new Ctor();
  } catch {
    audioCtx = null;
  }
  return audioCtx;
}

function onAlertEvent(event) {
  state.events.unshift(event);
  state.freshEvents.add(event);
  if (event.kind !== "enter") return;
  radar.flash();
  const km = fmtKm(event.distance_km);
  $("announcer").textContent = L("alertToast", { label: event.label, km: fmtRadius(event.radius_km) });
  if (state.sound && audioCtx && audioCtx.state === "running") playBeep(audioCtx);
  if (state.notify && "Notification" in window && Notification.permission === "granted") {
    const flight = state.flights.find((f) => f.icao24 === event.icao24) || {};
    const bodyParts = [formatLook(event.bearing_deg, event.elevation_deg, state.lang)];
    if (isNum(event.altitude_m)) bodyParts.push(`${fmtInt(event.altitude_m)} ${L("unitM")}`);
    if (isNum(flight.speed_kmh)) bodyParts.push(`${fmtInt(flight.speed_kmh)} ${L("unitKmh")}`);
    try {
      const note = new Notification(`✈ ${L("notifyTitle", { label: event.label, km })}`, {
        body: bodyParts.join(" · "),
        tag: `flightradar-${event.icao24}`,
      });
      note.onclick = () => {
        window.focus();
        select(event.icao24);
      };
    } catch { /* some mobile browsers only allow service-worker notifications */ }
  }
}

// ------------------------------------------------------------------ rendering

function renderAll() {
  const inside = geofence ? geofence.inside : new Set();
  radar?.setData({
    flights: state.flights,
    rangeKm: state.rangeKm,
    radiusKm: state.alertKm,
    inside,
    approaching: new Set(state.approaching.keys()),
    selected: state.selected,
    view: state.view,
    live: state.live,
  });
  const n = state.flights.length;
  const count = state.data ? L("aircraftCount", { n }) : "";
  $("aircraftCount").textContent = count;
  $("flightCount").textContent = count;
  $("radarCanvas").setAttribute("aria-label", `${L("radarAria")}${count ? ` · ${count}` : ""}`);
  $("rangeValue").textContent = `${state.rangeKm} ${L("unitKm")}`;
  const insideBadge = $("insideCount");
  insideBadge.hidden = inside.size === 0;
  insideBadge.textContent = String(inside.size);
  insideBadge.title = L("insideAlert");
  insideBadge.setAttribute("aria-label", `${inside.size} · ${L("insideAlert")}`);
  renderLocation();
  renderSourcePill();
  renderAttribution();
  renderHero();
  renderEvents();
  renderTable();
  setLiveState(state.liveState);
  tickCountdown();
}

function renderLocation() {
  const loc = state.location;
  $("locationText").textContent = loc
    ? `${fmtCoord(loc.lat, "N", "S")}  ${fmtCoord(loc.lon, "E", "W")}`
    : "—";
}

function lookDial(bearing) {
  const wrap = document.createElement("span");
  const rot = isNum(bearing) ? bearing : 0;
  wrap.innerHTML = `<svg class="look-dial" viewBox="0 0 48 48" aria-hidden="true">
    <circle class="dial-ring" cx="24" cy="24" r="19"/>
    <line class="dial-tick" x1="24" y1="5" x2="24" y2="9"/><line class="dial-tick" x1="43" y1="24" x2="39" y2="24"/>
    <line class="dial-tick" x1="24" y1="43" x2="24" y2="39"/><line class="dial-tick" x1="5" y1="24" x2="9" y2="24"/>
    <text class="dial-n" x="24" y="16" text-anchor="middle">${L("dirN")}</text>
    <path class="dial-arrow" style="transform: rotate(${rot}deg)" d="M24 10 L28.5 27 L24 24.5 L19.5 27 Z"/>
  </svg>`;
  return wrap.firstChild;
}

function stat(labelKey, valueNode, cls = "stat") {
  return el("div", { class: cls }, [el("dt", { text: L(labelKey) }), el("dd", {}, valueNode)]);
}

function renderHero() {
  const card = $("heroCard");
  const selected = state.selected ? state.flights.find((f) => f.icao24 === state.selected) : null;
  const flight = selected || state.flights[0] || null;
  card.replaceChildren();

  const head = el("div", { class: "panel-head" }, [
    el("h2", { class: "panel-title", text: L(selected ? "selectedAircraft" : "closestAircraft") }),
  ]);
  card.append(head);

  if (!flight) {
    card.dataset.state = "empty";
    const title = !state.location ? L("waitingLocation")
      : !state.data ? `${L("connecting")}…`
        : L("noAircraft", { km: state.rangeKm });
    card.append(el("div", { class: "hero-empty" }, [
      el("p", { class: "hero-empty-title", text: title }),
      state.data ? el("p", { class: "hero-empty-hint", text: L("noAircraftHint") }) : null,
    ]));
    return;
  }

  const inside = geofence.inside.has(flight.icao24);
  const cpa = state.approaching.get(flight.icao24);
  card.dataset.state = inside ? "inside" : cpa ? "approaching" : selected ? "selected" : "live";

  const tools = el("div", { class: "hero-tools" }, [
    inside ? el("span", { class: "badge badge-red", text: L("insideAlert") }) : null,
    !inside && cpa ? el("span", { class: "badge badge-amber", text: L("approaching") }) : null,
  ]);
  head.append(tools);

  const sub = [flight.type_code, flight.registration, flight.origin_country].filter(Boolean).join(" · ");
  const glyphColor = inside ? "var(--red)" : altitudeColor(flight.altitude_m);
  card.append(el("div", { class: "hero-main" }, [
    el("span", { class: "hero-glyph", style: `--c:${glyphColor}` }, aircraftIcon(flight.track_deg)),
    el("div", { class: "hero-id" }, [
      el("div", { class: "hero-callsign mono", text: flight.label || flight.icao24.toUpperCase() }),
      el("div", { class: "hero-sub", text: sub || flight.icao24.toUpperCase() }),
    ]),
    el("div", { class: "hero-distance" }, [
      el("span", { class: "value mono", text: fmtKm(flight.distance_km) }),
      el("span", { class: "unit", text: L("unitKm") }),
    ]),
  ]));

  const lookBearing = isNum(flight.azimuth_deg) ? flight.azimuth_deg : flight.bearing_deg;
  card.append(el("div", { class: "look" }, [
    lookDial(lookBearing),
    el("div", {}, [
      el("div", { class: "eyebrow", text: L("whereToLook") }),
      el("div", { class: "look-text", text: formatLook(lookBearing, flight.elevation_deg, state.lang) }),
    ]),
  ]));

  const stats = el("dl", { class: "stats" }, [
    stat("altitude", valueWithUnit(isNum(flight.altitude_m) ? fmtInt(flight.altitude_m) : "—", "unitM")),
    stat("speed", valueWithUnit(isNum(flight.speed_kmh) ? fmtInt(flight.speed_kmh) : "—", "unitKmh")),
    stat("heading", isNum(flight.track_deg) ? `${Math.round(flight.track_deg)}°` : el("span", { class: "muted", text: "—" })),
  ]);
  if (cpa) {
    stats.append(stat("closestApproach", L("cpaIn", { km: fmtKm(cpa.distance_km), min: Math.max(1, Math.round(cpa.minutes)) }), "stat stat-wide stat-cpa"));
  }
  card.append(stats);
  stats.querySelectorAll("dd").forEach((dd) => dd.classList.add("mono"));

  card.append(el("div", { class: "hero-actions" }, [
    el("button", { type: "button", class: "btn btn-ghost btn-sm", text: L("details"), "data-action": "details", "data-icao": flight.icao24 }),
    selected ? el("button", { type: "button", class: "btn btn-ghost btn-sm", text: L("showClosest"), "data-action": "closest" }) : null,
  ]));
}

function renderEvents() {
  const list = $("eventList");
  list.replaceChildren();
  $("downloadJsonl").disabled = state.events.length === 0;
  $("downloadCsv").disabled = state.events.length === 0;
  if (!state.events.length) {
    list.append(el("li", { class: "event-empty", text: L("noEvents") }));
    return;
  }
  for (const e of state.events.slice(0, 200)) {
    const enter = e.kind === "enter";
    const meta = enter
      ? `${fmtKm(e.distance_km)} ${L("unitKm")} · ${formatLook(e.bearing_deg, e.elevation_deg, state.lang, { short: true })}`
      : L("closestWas", { km: fmtKm(e.min_distance_km) });
    const li = el("li", { class: `event ${enter ? "event-enter" : "event-exit"}${state.freshEvents.has(e) ? " event-new" : ""}` }, [
      el("button", { type: "button", class: "event-btn", "data-icao": e.icao24 }, [
        el("span", { class: "event-icon", "aria-hidden": "true", text: enter ? "▲" : "▼" }),
        el("span", {}, [
          el("span", { class: "event-line" }, [
            el("span", { class: "event-label mono", text: e.label }),
            el("span", { class: "event-kind", text: L(enter ? "eventEnter" : "eventExit") }),
          ]),
          el("span", { class: "event-meta mono", text: meta }),
        ]),
        el("time", { class: "event-time mono", datetime: new Date(e.ts * 1000).toISOString(), text: fmtClock(new Date(e.ts * 1000)) }),
      ]),
    ]);
    list.append(li);
  }
  state.freshEvents.clear();
}

const INFO_ICON = '<circle cx="10" cy="10" r="7.25"/><path d="M10 9v4.5M10 6.5v.25"/>';
const ARROW_PATH = "M10 17V3.5M5 8.5l5-5 5 5";

function renderTable() {
  const body = $("flightRows");
  body.replaceChildren();
  if (!state.flights.length) {
    body.append(el("tr", { class: "row-empty" }, [el("td", { colspan: "9", text: L(state.location ? "noFlights" : "waitingLocation") })]));
    return;
  }
  const inside = geofence.inside;
  for (const f of state.flights) {
    const isInside = inside.has(f.icao24);
    const isApproaching = state.approaching.has(f.icao24);
    const iconClass = isInside ? "ac ac-inside" : isApproaching ? "ac ac-approaching" : "ac";
    const lookBearing = isNum(f.azimuth_deg) ? f.azimuth_deg : f.bearing_deg;
    const heading = el("span", { class: "heading-cell" });
    if (isNum(f.track_deg)) {
      heading.append(
        svg(`<path transform="rotate(${Math.round(f.track_deg)} 10 10)" d="${ARROW_PATH}"/>`, "heading-arrow"),
        `${Math.round(f.track_deg)}°`,
      );
    } else {
      heading.append(el("span", { class: "muted", text: "—" }));
    }
    const label = f.label || f.icao24.toUpperCase();
    const row = el("tr", {
      "data-icao": f.icao24,
      tabindex: "0",
      "aria-selected": String(f.icao24 === state.selected),
      "aria-label": L("selectFlight", { label }),
    }, [
      el("td", { class: "col-callsign" }, el("span", { class: "callsign" }, [
        el("span", { class: iconClass, style: isInside || isApproaching ? "" : `--c:${altitudeColor(f.altitude_m)}` }, aircraftIcon(f.track_deg)),
        el("span", { class: "callsign-text" }, [
          el("span", { class: "callsign-id", text: label }),
          el("span", { class: "callsign-sub", text: [f.type_code, f.registration].filter(Boolean).join(" · ") || f.icao24.toUpperCase() }),
        ]),
      ])),
      el("td", { class: "num col-distance" }, valueWithUnit(fmtKm(f.distance_km), "unitKm")),
      el("td", { class: "look-cell col-look", text: formatLook(lookBearing, f.elevation_deg, state.lang, { short: true }) }),
      el("td", { class: "num col-altitude" }, valueWithUnit(isNum(f.altitude_m) ? fmtInt(f.altitude_m) : "—", "unitM")),
      el("td", { class: "num col-speed" }, valueWithUnit(isNum(f.speed_kmh) ? fmtInt(f.speed_kmh) : "—", "unitKmh")),
      el("td", { class: "num col-heading" }, heading),
      el("td", { class: "col-country", text: f.origin_country || "—" }),
      el("td", { class: f.type_code ? "mono col-type" : "muted col-type", text: f.type_code || "—" }),
      el("td", { class: "col-action" }, el("button", {
        type: "button", class: "row-btn", "data-action": "details", "data-icao": f.icao24, "aria-label": `${L("details")}: ${label}`, title: L("details"),
      }, svg(INFO_ICON, ""))),
    ]);
    body.append(row);
  }
}

function markSelectedRow() {
  document.querySelectorAll("#flightRows tr[data-icao]").forEach((row) => {
    row.setAttribute("aria-selected", String(row.dataset.icao === state.selected));
  });
}

function select(icao24) {
  state.selected = icao24 && state.flights.some((f) => f.icao24 === icao24) ? icao24 : null;
  radar.setData({ selected: state.selected });
  markSelectedRow();
  renderHero();
}

// ------------------------------------------------------------------ modal

function openModal(icao24) {
  const f = state.flights.find((x) => x.icao24 === icao24);
  if (!f) return;
  const modal = $("flightModal");
  modal.dataset.icao = icao24;
  $("modalTitle").textContent = f.label || icao24.toUpperCase();
  $("modalSub").textContent = [f.type_code, f.origin_country].filter(Boolean).join(" · ") || L("unknown");
  const unknown = L("unknown");
  const withUnit = (v, unit, digits = 0) => (isNum(v) ? `${nf(digits).format(v)} ${L(unit)}` : unknown);
  const lookBearing = isNum(f.azimuth_deg) ? f.azimuth_deg : f.bearing_deg;
  const rows = [
    ["icao24", icao24.toUpperCase()],
    ["registration", f.registration || unknown],
    ["aircraftType", f.type_code || unknown],
    ["country", f.origin_country || unknown],
    ["distance", isNum(f.distance_km) ? `${fmtKm(f.distance_km)} ${L("unitKm")}` : unknown],
    ["whereToLook", formatLook(lookBearing, f.elevation_deg, state.lang, { short: true })],
    ["altitude", withUnit(f.altitude_m, "unitM")],
    ["speed", withUnit(f.speed_kmh, "unitKmh")],
    ["baroAltitude", withUnit(f.baro_alt_m, "unitM")],
    ["geoAltitude", withUnit(f.geo_alt_m, "unitM")],
    ["verticalRate", isNum(f.vertical_rate_ms) ? `${f.vertical_rate_ms > 0 ? "+" : ""}${nf(1).format(f.vertical_rate_ms)} ${L("unitMs")}` : unknown],
    ["heading", isNum(f.track_deg) ? `${Math.round(f.track_deg)}°` : unknown],
    ["squawk", f.squawk || unknown],
    ["position", isNum(f.lat) && isNum(f.lon) ? `${f.lat.toFixed(4)}, ${f.lon.toFixed(4)}` : unknown],
    ["dataSource", f.source || state.data?.source || unknown],
    ["lastContact", isNum(f.last_contact) ? L("secondsAgo", { s: Math.max(0, Math.round(Date.now() / 1000 - f.last_contact)) }) : unknown],
  ];
  if (f.on_ground) rows.push(["onGround", "✓"]);
  $("modalBody").replaceChildren(...rows.map(([key, value]) => el("div", {}, [el("dt", { text: L(key) }), el("dd", { text: value })])));
  if (typeof modal.showModal === "function") modal.showModal();
  else modal.setAttribute("open", "");
}

function closeModal() {
  const modal = $("flightModal");
  if (typeof modal.close === "function") modal.close();
  else modal.removeAttribute("open");
}

// ------------------------------------------------------------------ location

function setLocation(lat, lon) {
  state.location = { lat, lon };
  save(LOCATION_KEY, { lat, lon, ts: Date.now() });
  geofence.reset();
  state.flights = [];
  state.approaching = new Map();
  state.selected = null;
  hideLocationForm();
  renderAll();
  fetchFlights();
}

function showLocationForm({ note = false } = {}) {
  const form = $("locationForm");
  $("locationNote").hidden = !note;
  $("locationError").hidden = true;
  $("locationCancel").hidden = !state.location;
  if (state.location) {
    $("latInput").value = state.location.lat.toFixed(4);
    $("lonInput").value = state.location.lon.toFixed(4);
  }
  form.hidden = false;
  $("locationEdit").setAttribute("aria-expanded", "true");
  $("latInput").focus({ preventScroll: true });
}

function hideLocationForm() {
  $("locationForm").hidden = true;
  $("locationEdit").setAttribute("aria-expanded", "false");
}

function locate() {
  if (!("geolocation" in navigator)) {
    showLocationForm({ note: true });
    return;
  }
  $("locationText").textContent = L("locating");
  navigator.geolocation.getCurrentPosition(
    (pos) => setLocation(pos.coords.latitude, pos.coords.longitude),
    () => {
      renderLocation();
      showLocationForm({ note: true });
    },
    { enableHighAccuracy: false, timeout: 12000, maximumAge: 300000 },
  );
}

function submitLocation(event) {
  event.preventDefault();
  const lat = Number.parseFloat($("latInput").value);
  const lon = Number.parseFloat($("lonInput").value);
  const okLat = Number.isFinite(lat) && lat >= -90 && lat <= 90;
  const okLon = Number.isFinite(lon) && lon >= -180 && lon <= 180;
  $("latInput").setAttribute("aria-invalid", String(!okLat));
  $("lonInput").setAttribute("aria-invalid", String(!okLon));
  $("locationError").hidden = okLat && okLon;
  if (okLat && okLon) setLocation(lat, lon);
}

// ------------------------------------------------------------------ controls

function setRange(km, { refetch = true } = {}) {
  state.rangeKm = clamp(Math.round(km), RANGE_MIN, RANGE_MAX);
  const slider = $("rangeSlider");
  slider.value = String(state.rangeKm);
  paintSlider(slider);
  if (state.alertKm > state.rangeKm) setAlertRadius(state.rangeKm, { syncRange: false });
  savePrefs();
  renderAll();
  if (refetch && state.location) {
    clearTimeout(fetchDebounce);
    fetchDebounce = setTimeout(fetchFlights, 400);
  }
}

function setAlertRadius(km, { syncRange = true, fromInput = false } = {}) {
  if (!isNum(km)) return;
  state.alertKm = clamp(km, ALERT_MIN, ALERT_MAX);
  geofence.setRadius(state.alertKm);
  if (!fromInput) $("alertRadius").value = String(state.alertKm);
  const slider = $("alertRadiusSlider");
  slider.value = String(alertToSlider(state.alertKm));
  slider.setAttribute("aria-valuetext", `${fmtRadius(state.alertKm)} ${L("unitKm")}`);
  paintSlider(slider);
  if (syncRange && state.alertKm > state.rangeKm) {
    setRange(Math.ceil(state.alertKm / 5) * 5);
  }
  computeApproaching();
  savePrefs();
  renderAll();
}

function setView(view) {
  state.view = view;
  $("viewTop").setAttribute("aria-pressed", String(view === "top"));
  $("viewSky").setAttribute("aria-pressed", String(view === "sky"));
  savePrefs();
  renderAll();
}

function setLive(on) {
  state.live = on;
  $("liveToggle").checked = on;
  radar.setData({ live: on });
  savePrefs();
  if (on) fetchFlights();
  else {
    clearTimeout(state.timer);
    state.nextAt = null;
  }
  setLiveState(state.liveState);
  tickCountdown();
}

async function setNotify(on) {
  const toggle = $("notifyToggle");
  if (!on) {
    state.notify = false;
    savePrefs();
    return;
  }
  if (!("Notification" in window)) {
    toggle.checked = false;
    showError(L("notificationsUnsupported"), "warn");
    return;
  }
  let permission = Notification.permission;
  if (permission === "default") {
    try {
      permission = await Notification.requestPermission();
    } catch {
      permission = "denied";
    }
  }
  state.notify = permission === "granted";
  toggle.checked = state.notify;
  if (!state.notify) showError(L("notificationsBlocked"), "warn");
  savePrefs();
}

function download(filename, text, type) {
  const blob = new Blob([text], { type });
  const url = URL.createObjectURL(blob);
  const a = el("a", { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function stamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
}

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const s = el("script", { src, async: true });
    s.onload = resolve;
    s.onerror = reject;
    document.head.append(s);
  });
}

// html2canvas photographs a copy of the page. In that copy the table shows every column in
// flat colours (.is-export). html2canvas also writes each SVG node's computed style inline,
// and an inline "transform: none" would cancel the rotation the icons carry as an attribute.
function prepareExport(doc) {
  const table = doc.getElementById("flightTable");
  table.classList.add("is-export");
  table.parentElement.scrollTop = 0;
  table.parentElement.scrollLeft = 0;
  table.querySelectorAll("svg [transform]").forEach((node) => node.style.removeProperty("transform"));
}

async function downloadJpg() {
  const button = $("downloadJpg");
  button.disabled = true;
  try {
    if (!window.html2canvas) await loadScript(HTML2CANVAS_URL);
    const bg = getComputedStyle(document.documentElement).getPropertyValue("--panel").trim() || "#111A2E";
    const canvas = await window.html2canvas($("flightTable"), {
      backgroundColor: bg,
      scale: Math.min(2, window.devicePixelRatio || 1),
      onclone: prepareExport,
    });
    const a = el("a", { href: canvas.toDataURL("image/jpeg", 0.92), download: `flightradar-flights-${stamp()}.jpg` });
    document.body.append(a);
    a.click();
    a.remove();
  } catch {
    showError(L("errorExport"));
  } finally {
    button.disabled = false;
  }
}

function bind() {
  $("languageSelect").addEventListener("change", (e) => {
    state.lang = LANGUAGES.includes(e.target.value) ? e.target.value : "en";
    savePrefs();
    applyLanguage();
  });
  $("themeToggle").addEventListener("click", () => {
    setTheme(document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light");
  });
  $("errorDismiss").addEventListener("click", hideError);

  $("viewTop").addEventListener("click", () => setView("top"));
  $("viewSky").addEventListener("click", () => setView("sky"));

  const range = $("rangeSlider");
  range.addEventListener("input", () => {
    $("rangeValue").textContent = `${range.value} ${L("unitKm")}`;
    paintSlider(range);
  });
  range.addEventListener("change", () => setRange(Number(range.value)));

  $("alertRadius").addEventListener("input", (e) => {
    const km = Number.parseFloat(e.target.value);
    if (Number.isFinite(km) && km >= ALERT_MIN && km <= ALERT_MAX) setAlertRadius(km, { fromInput: true });
  });
  $("alertRadius").addEventListener("change", (e) => {
    const km = Number.parseFloat(e.target.value);
    setAlertRadius(Number.isFinite(km) ? km : state.alertKm);
  });
  $("alertRadiusSlider").addEventListener("input", (e) => setAlertRadius(sliderToAlert(Number(e.target.value))));

  $("soundToggle").addEventListener("change", (e) => {
    state.sound = e.target.checked;
    savePrefs();
    if (state.sound) {
      const ctx = ensureAudio();
      if (ctx) playBeep(ctx);
    }
  });
  $("notifyToggle").addEventListener("change", (e) => setNotify(e.target.checked));
  $("liveToggle").addEventListener("change", (e) => setLive(e.target.checked));

  $("downloadJsonl").addEventListener("click", () => {
    download(`flightradar-alerts-${stamp()}.jsonl`, eventsToJsonl([...state.events].reverse()), "application/x-ndjson");
  });
  $("downloadCsv").addEventListener("click", () => {
    download(`flightradar-alerts-${stamp()}.csv`, eventsToCsv([...state.events].reverse()), "text/csv");
  });
  $("downloadJpg").addEventListener("click", downloadJpg);

  // table: click selects, the info button opens the details
  $("flightRows").addEventListener("click", (e) => {
    const button = e.target.closest("[data-action='details']");
    if (button) {
      openModal(button.dataset.icao);
      return;
    }
    const row = e.target.closest("tr[data-icao]");
    if (row) select(row.dataset.icao === state.selected ? null : row.dataset.icao);
  });
  $("flightRows").addEventListener("keydown", (e) => {
    const row = e.target.closest("tr[data-icao]");
    if (!row || e.target !== row) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (e.key === "Enter" && row.dataset.icao === state.selected) openModal(row.dataset.icao);
      else select(row.dataset.icao);
    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = e.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling;
      if (next?.dataset.icao) {
        next.focus();
        select(next.dataset.icao);
      }
    }
  });

  $("heroCard").addEventListener("click", (e) => {
    const action = e.target.closest("[data-action]");
    if (!action) return;
    if (action.dataset.action === "details") openModal(action.dataset.icao);
    if (action.dataset.action === "closest") select(null);
  });

  $("eventList").addEventListener("click", (e) => {
    const btn = e.target.closest(".event-btn");
    if (btn) select(btn.dataset.icao);
  });

  const modal = $("flightModal");
  $("modalClose").addEventListener("click", closeModal);
  $("modalDone").addEventListener("click", closeModal);
  $("modalShow").addEventListener("click", () => {
    const icao = modal.dataset.icao;
    closeModal();
    select(icao);
    $("radarCanvas").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
  });
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });

  $("locationEdit").addEventListener("click", () => {
    if ($("locationForm").hidden) showLocationForm();
    else hideLocationForm();
  });
  $("locationForm").addEventListener("submit", submitLocation);
  $("locationForm").addEventListener("keydown", (e) => {
    // without a location the form is the only way forward, so Escape leaves it open
    if (e.key === "Escape" && state.location) {
      hideLocationForm();
      $("locationEdit").focus();
    }
  });
  $("useGeo").addEventListener("click", locate);
  $("locationCancel").addEventListener("click", hideLocationForm);

  // the AudioContext may only start after a user gesture
  const unlock = () => {
    if (state.sound) ensureAudio();
  };
  window.addEventListener("pointerdown", unlock, { passive: true });
  window.addEventListener("keydown", unlock);

  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  motion.addEventListener?.("change", (e) => radar.setReducedMotion(e.matches));

  const scheme = matchMedia("(prefers-color-scheme: light)");
  scheme.addEventListener?.("change", (e) => {
    if (!load(THEME_KEY, null)) setTheme(e.matches ? "light" : "dark", { persist: false });
  });

  setInterval(tickCountdown, 1000);
}

// ------------------------------------------------------------------ start

function init() {
  loadPrefs();
  geofence = new Geofence({ radiusKm: state.alertKm });
  radar = new RadarScope($("radarCanvas"), {
    onSelect: (icao24) => select(icao24),
    reducedMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
  });

  $("soundToggle").checked = state.sound;
  $("notifyToggle").checked = state.notify;
  $("liveToggle").checked = state.live;
  $("themeToggle").setAttribute("aria-pressed", String(document.documentElement.getAttribute("data-theme") === "light"));
  $("viewTop").setAttribute("aria-pressed", String(state.view === "top"));
  $("viewSky").setAttribute("aria-pressed", String(state.view === "sky"));
  const range = $("rangeSlider");
  range.value = String(state.rangeKm);
  paintSlider(range);
  setAlertRadius(state.alertKm);

  bind();
  applyLanguage();
  radar.start();

  if (state.location) fetchFlights();
  else locate();
}

if (typeof document !== "undefined" && typeof window !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
}
