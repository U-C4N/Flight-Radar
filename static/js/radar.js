// Radar scope for the web page: pure helpers (exported for the Node tests) and the
// canvas renderer. Nothing touches the DOM until a RadarScope is constructed.

import { t } from "./i18n.js";

// ------------------------------------------------------------------ pure helpers

export const ALTITUDE_BANDS = [
  { max: 1000, color: "#FF8A5B", label: "< 1 km" },
  { max: 3000, color: "#FFD166", label: "1–3 km" },
  { max: 6000, color: "#3DDC97", label: "3–6 km" },
  { max: 9000, color: "#4CC9F0", label: "6–9 km" },
  { max: Infinity, color: "#A78BFA", label: "≥ 9 km" },
];
export const UNKNOWN_ALTITUDE_COLOR = "#8A97B0";

const isNum = (v) => typeof v === "number" && Number.isFinite(v);

/** Blip colour for an altitude in metres (spec section 13.1). */
export function altitudeColor(altitudeM) {
  if (!isNum(altitudeM)) return UNKNOWN_ALTITUDE_COLOR;
  for (const band of ALTITUDE_BANDS) {
    if (altitudeM < band.max) return band.color;
  }
  return UNKNOWN_ALTITUDE_COLOR;
}

/**
 * Screen position of an aircraft, or null when it cannot be placed.
 * view "top": centre = observer, radius = distance / rangeKm, angle = bearing (north up).
 * view "sky": centre = zenith, edge = horizon, r = (90 - elevation) / 90, angle = azimuth.
 */
export function project(view, ac, { cx, cy, radiusPx, rangeKm }) {
  let frac;
  let angle;
  if (view === "sky") {
    const el = ac.elevation_deg;
    angle = isNum(ac.azimuth_deg) ? ac.azimuth_deg : ac.bearing_deg;
    if (!isNum(el) || !isNum(angle) || el < 0) return null;
    frac = (90 - Math.min(el, 90)) / 90;
  } else {
    const d = ac.distance_km;
    angle = ac.bearing_deg;
    if (!isNum(d) || !isNum(angle) || !(rangeKm > 0) || d > rangeKm) return null;
    frac = d / rangeKm;
  }
  const rad = (angle * Math.PI) / 180;
  const r = frac * radiusPx;
  return { x: cx + r * Math.sin(rad), y: cy - r * Math.cos(rad) };
}

/** The blip nearest to (x, y) within maxPx, or null. Blips are {x, y, ...}. */
export function nearestBlip(blips, x, y, maxPx = 16) {
  let best = null;
  let bestD = maxPx;
  for (const blip of blips || []) {
    const d = Math.hypot(blip.x - x, blip.y - y);
    if (d <= bestD) {
      best = blip;
      bestD = d;
    }
  }
  return best;
}

export const COMPASS8 = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];

/** Eight-point compass key ("N", "NE", ...) for a bearing in degrees. */
export function compassKey(bearingDeg) {
  const b = ((bearingDeg % 360) + 360) % 360;
  return COMPASS8[Math.round(b / 45) % 8];
}

/**
 * "Where to look" text. Long: "North-west · 35° above the horizon". Short: "NW 35°↑".
 */
export function formatLook(bearingDeg, elevationDeg, lang = "en", { short = false } = {}) {
  const parts = [];
  if (isNum(bearingDeg)) {
    const key = compassKey(bearingDeg);
    parts.push(t(lang, short ? `dir${key}` : `dirLong${key}`));
  }
  if (isNum(elevationDeg)) {
    const deg = Math.round(Math.abs(elevationDeg));
    const up = elevationDeg >= 0;
    if (short) parts.push(`${deg}°${up ? "↑" : "↓"}`);
    else parts.push(t(lang, up ? "aboveHorizon" : "belowHorizon", { deg }));
  }
  if (!parts.length) return "—";
  return parts.join(short ? " " : " · ");
}

/**
 * Where an aircraft is `seconds` after its report, flying straight on its track at its
 * ground speed (flat-earth local frame, fine at radar ranges). Returns a copy with the
 * distance, bearing, azimuth and elevation moved; the same object when it cannot be moved.
 * The scope uses it to keep the blips gliding between two refreshes.
 */
export function coast(ac, seconds) {
  const d = ac.distance_km;
  const b = ac.bearing_deg;
  if (!(seconds > 0) || !isNum(d) || !isNum(b) || !isNum(ac.track_deg) || !(ac.speed_kmh > 0)) return ac;
  const rad = Math.PI / 180;
  const step = (ac.speed_kmh * seconds) / 3600;
  const x = d * Math.sin(b * rad) + step * Math.sin(ac.track_deg * rad);
  const y = d * Math.cos(b * rad) + step * Math.cos(ac.track_deg * rad);
  const distance = Math.hypot(x, y);
  const bearing = ((Math.atan2(x, y) / rad) + 360) % 360;
  const moved = { ...ac, distance_km: distance, bearing_deg: bearing };
  if (isNum(ac.azimuth_deg)) moved.azimuth_deg = (((ac.azimuth_deg + bearing - b) % 360) + 360) % 360;
  if (isNum(ac.elevation_deg) && d > 0 && distance > 0) {
    // same height above the observer, seen from the new ground distance
    moved.elevation_deg = Math.atan((Math.tan(ac.elevation_deg * rad) * d) / distance) / rad;
  }
  return moved;
}

/** Aircraft silhouette, nose up, centred on the origin, about 18 units long (SVG path data). */
export const AIRCRAFT_GLYPH = "M0,-9 C0.9,-9 1.5,-7.6 1.5,-6 L1.5,-2.2 L8.6,2.6 L8.6,4.3 L1.5,2.3 L1.2,6.1 "
  + "L3.7,8 L3.7,9.2 L0,8.3 L-3.7,9.2 L-3.7,8 L-1.2,6.1 L-1.5,2.3 L-8.6,4.3 L-8.6,2.6 L-1.5,-2.2 "
  + "L-1.5,-6 C-1.5,-7.6 -0.9,-9 0,-9 Z";

// ------------------------------------------------------------------ renderer

const TAU = Math.PI * 2;
const SWEEP_PERIOD_MS = 5000;
const TRAIL_DEG = 84;
const FLASH_MS = 3000;
const TWEEN_MS = 900;
const APPEAR_MS = 450;
const COAST_MAX_S = 30;
const PICK_PX = 18;
const MONO = '"JetBrains Mono", ui-monospace, monospace';
const TOKENS = ["bg", "panel", "panel-2", "border", "text", "muted", "phosphor", "phosphor-dim",
  "amber", "red", "cyan", "blip-stroke"];

function withAlpha(hex, alpha) {
  const h = hex.replace("#", "").trim();
  if (h.length !== 6) return hex;
  const n = parseInt(h, 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

function niceKm(km) {
  if (km >= 10) return String(Math.round(km));
  return String(Math.round(km * 10) / 10);
}

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

export class RadarScope {
  constructor(canvas, { onSelect = () => {}, reducedMotion = false } = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.onSelect = onSelect;
    this.reducedMotion = reducedMotion;
    this.flights = [];
    this.rangeKm = 100;
    this.radiusKm = 10;
    this.inside = new Set();
    this.approaching = new Set();
    this.selected = null;
    this.hover = null;
    this.view = "top";
    this.lang = "en";
    this.live = true;
    this.blips = [];
    this.flashUntil = 0;
    this.size = 0;
    this.dpr = 1;
    this.colors = {};
    this._raf = 0;
    this._running = false;
    this._t0 = performance.now();
    this._dataAt = this._t0;       // when the current flights arrived
    this._tweenAt = -Infinity;     // when the blips last had to move to new places
    this._from = new Map();        // icao24 -> {nx, ny}: where that move starts
    this._shown = new Map();       // icao24 -> {nx, ny}: where each blip was drawn last
    this._born = new Map();        // icao24 -> time it first showed up, for the fade-in
    this._glyph = typeof Path2D === "function" ? new Path2D(AIRCRAFT_GLYPH) : null;

    this.readTheme();
    this._resizeObserver = new ResizeObserver(() => this.resize());
    this._resizeObserver.observe(canvas);
    canvas.addEventListener("click", (e) => this._onClick(e));
    canvas.addEventListener("pointermove", (e) => this._onMove(e));
    canvas.addEventListener("pointerleave", () => { this.hover = null; this.canvas.style.cursor = ""; this.requestDraw(); });
    this.resize();
  }

  readTheme() {
    const style = getComputedStyle(document.documentElement);
    for (const name of TOKENS) this.colors[name] = style.getPropertyValue(`--${name}`).trim() || "#888888";
    this.requestDraw();
  }

  setData(data) {
    const now = performance.now();
    const newFlights = "flights" in data && data.flights !== this.flights;
    const moves = newFlights
      || ("view" in data && data.view !== this.view)
      || ("rangeKm" in data && data.rangeKm !== this.rangeKm);
    if (moves) {
      // glide from wherever the blips are on screen right now
      this._from = new Map(this._shown);
      this._tweenAt = now;
    }
    if (newFlights) {
      this._dataAt = now;
      const ids = new Set(data.flights.map((f) => f.icao24));
      for (const id of this._born.keys()) if (!ids.has(id)) this._born.delete(id);
    }
    Object.assign(this, data);
    this.requestDraw();
  }

  setReducedMotion(value) {
    this.reducedMotion = value;
    if (value) this.stop();
    else this.start();
    this.requestDraw();
  }

  flash() {
    this.flashUntil = performance.now() + FLASH_MS;
    if (this.reducedMotion) {
      this.requestDraw();
      setTimeout(() => this.requestDraw(), FLASH_MS + 20);
    }
  }

  start() {
    if (this.reducedMotion || this._running) return;
    this._running = true;
    const loop = (now) => {
      if (!this._running) return;
      this.draw(now);
      this._raf = requestAnimationFrame(loop);
    };
    this._raf = requestAnimationFrame(loop);
  }

  stop() {
    this._running = false;
    cancelAnimationFrame(this._raf);
  }

  requestDraw() {
    if (this._running || this._pending) return;
    this._pending = true;
    requestAnimationFrame((now) => {
      this._pending = false;
      this.draw(now);
    });
  }

  resize() {
    const size = Math.max(1, Math.round(this.canvas.clientWidth));
    const dpr = Math.min(window.devicePixelRatio || 1, 3);
    if (size === this.size && dpr === this.dpr) return;
    this.size = size;
    this.dpr = dpr;
    this.canvas.width = Math.round(size * dpr);
    this.canvas.height = Math.round(size * dpr);
    this.requestDraw();
  }

  _point(e) {
    const rect = this.canvas.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  }

  _onClick(e) {
    const { x, y } = this._point(e);
    const blip = nearestBlip(this.blips, x, y, PICK_PX);
    this.onSelect(blip ? blip.icao24 : null);
  }

  _onMove(e) {
    const { x, y } = this._point(e);
    const blip = nearestBlip(this.blips, x, y, PICK_PX);
    const id = blip ? blip.icao24 : null;
    this.canvas.style.cursor = id ? "pointer" : "";
    if (id !== this.hover) {
      this.hover = id;
      this.requestDraw();
    }
  }

  draw(now = performance.now()) {
    const { ctx, size, dpr } = this;
    if (size < 24) return; // hidden or not laid out yet: nothing worth drawing
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size, size);

    const cx = size / 2;
    const cy = size / 2;
    const R = size / 2 - 1;
    const animated = !this.reducedMotion;
    const sweep = animated ? (((now - this._t0) / SWEEP_PERIOD_MS) * 360) % 360 : null;
    const small = size < 420;
    this._reserved = [];

    this._drawFace(cx, cy, R, small);
    if (sweep !== null) this._drawSweep(cx, cy, R, sweep);
    if (this.view === "top") this._drawAlertRing(cx, cy, R, now, small);
    this._drawObserver(cx, cy, now, animated);
    this._drawBlips(cx, cy, R, now, sweep, small);
  }

  _drawFace(cx, cy, R, small) {
    const { ctx, colors: c } = this;

    // disc: a lit centre falling off to the page colour at the rim
    const face = ctx.createRadialGradient(cx, cy, 0, cx, cy, R);
    face.addColorStop(0, c["panel-2"]);
    face.addColorStop(0.62, c.panel);
    face.addColorStop(1, c.bg);
    ctx.fillStyle = face;
    ctx.beginPath();
    ctx.arc(cx, cy, R, 0, TAU);
    ctx.fill();
    const core = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 0.8);
    core.addColorStop(0, withAlpha(c.phosphor, 0.11));
    core.addColorStop(1, withAlpha(c.phosphor, 0));
    ctx.fillStyle = core;
    ctx.fill();

    // spokes
    ctx.lineWidth = 1;
    for (let deg = 0; deg < 180; deg += 30) {
      const rad = (deg * Math.PI) / 180;
      ctx.strokeStyle = withAlpha(c["phosphor-dim"], deg % 90 === 0 ? 0.5 : 0.2);
      ctx.beginPath();
      ctx.moveTo(cx - R * Math.sin(rad), cy + R * Math.cos(rad));
      ctx.lineTo(cx + R * Math.sin(rad), cy - R * Math.cos(rad));
      ctx.stroke();
    }

    // rings and labels
    const rings = this.view === "sky" ? [1 / 3, 2 / 3, 1] : [0.25, 0.5, 0.75, 1];
    ctx.font = `500 ${small ? 9.5 : 10.5}px ${MONO}`;
    ctx.textBaseline = "top";
    ctx.textAlign = "left";
    for (const frac of rings) {
      ctx.strokeStyle = frac === 1 ? withAlpha(c.phosphor, 0.5) : withAlpha(c["phosphor-dim"], 0.55);
      ctx.lineWidth = frac === 1 ? 1.5 : 1;
      ctx.beginPath();
      ctx.arc(cx, cy, R * frac - (frac === 1 ? 0.75 : 0), 0, TAU);
      ctx.stroke();
      if (frac === 1) continue;
      const label = this.view === "sky"
        ? `${Math.round(90 - frac * 90)}°`
        : `${niceKm(this.rangeKm * frac)} ${t(this.lang, "unitKm")}`;
      const a = (24 * Math.PI) / 180;
      const lx = cx + R * frac * Math.sin(a) + 3;
      const ly = cy - R * frac * Math.cos(a) + 1;
      ctx.fillStyle = withAlpha(c.muted, 0.85);
      ctx.fillText(label, lx, ly);
      this._reserved.push({ x: lx - 2, y: ly - 2, w: ctx.measureText(label).width + 4, h: 15 });
    }

    // bearing ticks
    for (let deg = 0; deg < 360; deg += 5) {
      const rad = (deg * Math.PI) / 180;
      const major = deg % 30 === 0;
      const len = major ? 8 : deg % 10 === 0 ? 5 : 3;
      ctx.strokeStyle = withAlpha(major ? c.phosphor : c["phosphor-dim"], major ? 0.7 : 0.6);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(cx + (R - len - 1) * Math.sin(rad), cy - (R - len - 1) * Math.cos(rad));
      ctx.lineTo(cx + (R - 1) * Math.sin(rad), cy - (R - 1) * Math.cos(rad));
      ctx.stroke();
    }

    // compass rose: letters on the cardinals, degrees in between on roomy scopes
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const inset = small ? 19 : 23;
    const cardinals = { 0: "N", 90: "E", 180: "S", 270: "W" };
    for (let deg = 0; deg < 360; deg += 30) {
      const key = cardinals[deg];
      if (!key && this.size < 520) continue;
      const rad = (deg * Math.PI) / 180;
      const x = cx + (R - inset) * Math.sin(rad);
      const y = cy - (R - inset) * Math.cos(rad);
      if (key) {
        ctx.font = `700 ${small ? 11 : 12.5}px ${MONO}`;
        ctx.fillStyle = key === "N" ? c.phosphor : c.muted;
        ctx.fillText(t(this.lang, `dir${key}`), x, y);
      } else {
        ctx.font = `500 9.5px ${MONO}`;
        ctx.fillStyle = withAlpha(c.muted, 0.6);
        ctx.fillText(String(deg).padStart(3, "0"), x, y);
      }
    }
  }

  _drawAlertRing(cx, cy, R, now, small) {
    const { ctx, colors: c } = this;
    if (!(this.radiusKm > 0) || !(this.rangeKm > 0)) return;
    const r = Math.min(1, this.radiusKm / this.rangeKm) * R;
    const flashing = now < this.flashUntil;
    let color = c.amber;
    let width = 1.5;
    let alpha = 1;
    if (flashing) {
      color = c.red;
      width = 2.5;
      if (!this.reducedMotion) alpha = 0.55 + 0.45 * Math.abs(Math.sin(((this.flashUntil - now) / 250) * Math.PI));
    }
    const fill = ctx.createRadialGradient(cx, cy, r * 0.35, cx, cy, r);
    fill.addColorStop(0, withAlpha(color, 0));
    fill.addColorStop(1, withAlpha(color, flashing ? 0.2 * alpha : 0.1));
    ctx.fillStyle = fill;
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, TAU);
    ctx.fill();

    ctx.save();
    ctx.setLineDash([6, 5]);
    if (!this.reducedMotion) ctx.lineDashOffset = -((now / 110) % 11);
    ctx.strokeStyle = withAlpha(color, alpha);
    ctx.lineWidth = width;
    ctx.shadowColor = color;
    ctx.shadowBlur = flashing ? 14 * alpha : 6;
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, TAU);
    ctx.stroke();
    ctx.restore();

    const a = (135 * Math.PI) / 180;
    ctx.font = `600 ${small ? 9.5 : 10.5}px ${MONO}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillStyle = color;
    const text = `${niceKm(this.radiusKm)} ${t(this.lang, "unitKm")}`;
    const tx = cx + r * Math.sin(a) + 4;
    const ty = cy - r * Math.cos(a) + 2;
    ctx.fillText(text, tx, ty);
    this._reserved.push({ x: tx - 2, y: ty - 2, w: ctx.measureText(text).width + 4, h: 15 });
  }

  _drawSweep(cx, cy, R, sweep) {
    const { ctx, colors: c } = this;
    const lead = ((sweep - 90) * Math.PI) / 180;
    const tail = lead - (TRAIL_DEG * Math.PI) / 180;
    ctx.save();
    if (typeof ctx.createConicGradient === "function") {
      const g = ctx.createConicGradient(tail, cx, cy);
      g.addColorStop(0, withAlpha(c.phosphor, 0));
      g.addColorStop((TRAIL_DEG / 360) * 0.6, withAlpha(c.phosphor, 0.06));
      g.addColorStop(TRAIL_DEG / 360, withAlpha(c.phosphor, 0.24));
      g.addColorStop(Math.min(1, TRAIL_DEG / 360 + 0.0001), withAlpha(c.phosphor, 0));
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.arc(cx, cy, R, tail, lead);
      ctx.closePath();
      ctx.fill();
    } else {
      const steps = 14;
      for (let i = 0; i < steps; i++) {
        const a0 = tail + ((lead - tail) * i) / steps;
        const a1 = tail + ((lead - tail) * (i + 1)) / steps;
        ctx.fillStyle = withAlpha(c.phosphor, (0.24 * (i + 1)) / steps);
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.arc(cx, cy, R, a0, a1);
        ctx.closePath();
        ctx.fill();
      }
    }
    const ex = cx + R * Math.cos(lead);
    const ey = cy + R * Math.sin(lead);
    const beam = ctx.createLinearGradient(cx, cy, ex, ey);
    beam.addColorStop(0, withAlpha(c.phosphor, 0.15));
    beam.addColorStop(1, withAlpha(c.phosphor, 0.95));
    ctx.strokeStyle = beam;
    ctx.lineWidth = 1.5;
    ctx.shadowColor = c.phosphor;
    ctx.shadowBlur = 8;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(ex, ey);
    ctx.stroke();
    ctx.restore();
  }

  _drawObserver(cx, cy, now, animated) {
    const { ctx, colors: c } = this;
    if (animated) {
      const k = (now % 2600) / 2600;
      ctx.strokeStyle = withAlpha(c.phosphor, 0.5 * (1 - k));
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      ctx.arc(cx, cy, 4 + 16 * k, 0, TAU);
      ctx.stroke();
    } else {
      ctx.strokeStyle = withAlpha(c.phosphor, 0.45);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(cx, cy, 7, 0, TAU);
      ctx.stroke();
    }
    ctx.save();
    ctx.shadowColor = c.phosphor;
    ctx.shadowBlur = 10;
    ctx.fillStyle = c.phosphor;
    ctx.beginPath();
    ctx.arc(cx, cy, 3, 0, TAU);
    ctx.fill();
    ctx.restore();
  }

  /** Direction a blip moves on screen, radians clockwise from up, or null when unknown. */
  _screenTrack(ac, opts, p) {
    if (!isNum(ac.track_deg)) return null;
    if (this.view !== "sky") return (ac.track_deg * Math.PI) / 180;
    const ahead = coast(ac, 20);
    const q = ahead === ac ? null : project("sky", ahead, opts);
    if (!q) return null;
    const dx = q.x - p.x;
    const dy = q.y - p.y;
    return Math.hypot(dx, dy) < 0.01 ? null : Math.atan2(dx, -dy);
  }

  _drawBlips(cx, cy, R, now, sweep, small) {
    const { ctx, colors: c } = this;
    const opts = { cx, cy, radiusPx: R, rangeKm: this.rangeKm };
    const animated = sweep !== null;
    const coastS = animated && this.live !== false ? Math.min((now - this._dataAt) / 1000, COAST_MAX_S) : 0;
    const k = animated ? Math.min(1, (now - this._tweenAt) / TWEEN_MS) : 1;
    const ease = 1 - (1 - k) ** 3;

    const shown = new Map();
    const blips = [];
    for (const ac of this.flights) {
      const at = coastS > 0 ? coast(ac, coastS) : ac;
      const p = project(this.view, at, opts);
      if (!p) continue;
      let { x, y } = p;
      const from = k < 1 ? this._from.get(ac.icao24) : null;
      if (from) {
        x = cx + (from.nx + ((x - cx) / R - from.nx) * ease) * R;
        y = cy + (from.ny + ((y - cy) / R - from.ny) * ease) * R;
      }
      shown.set(ac.icao24, { nx: (x - cx) / R, ny: (y - cy) / R });
      if (!this._born.has(ac.icao24)) this._born.set(ac.icao24, now);
      blips.push({ icao24: ac.icao24, x, y, ac, angle: this._screenTrack(at, opts, p) });
    }
    this._shown = shown;
    this.blips = blips;

    const rank = (b) => (b.icao24 === this.selected ? 3 : b.icao24 === this.hover ? 2 : this.inside.has(b.icao24) ? 1 : 0);
    const ordered = [...blips].sort((a, b) => rank(a) - rank(b));
    const pulse = ((now % 1600) / 1600);
    const base = small ? 0.62 : this.size > 760 ? 0.86 : 0.76;

    for (const b of ordered) {
      const { ac, x, y, angle } = b;
      const inside = this.inside.has(ac.icao24);
      const selected = ac.icao24 === this.selected;
      const color = inside ? c.red : altitudeColor(ac.altitude_m);
      let glow = 0;
      if (animated) {
        const ang = (Math.atan2(x - cx, cy - y) * 180) / Math.PI;
        const delta = (((sweep - ang) % 360) + 360) % 360;
        glow = Math.exp(-delta / 100);
      }
      const appear = animated ? clamp((now - this._born.get(ac.icao24)) / APPEAR_MS, 0, 1) : 1;
      const alpha = (animated ? 0.74 + 0.26 * glow : 1) * appear;

      if (glow > 0.05) {
        ctx.fillStyle = withAlpha(color, 0.2 * glow * appear);
        ctx.beginPath();
        ctx.arc(x, y, 6 + 8 * glow, 0, TAU);
        ctx.fill();
      }

      // wake behind the aircraft, longer when it is faster
      if (angle !== null) {
        const len = clamp((ac.speed_kmh || 0) / 34, 7, 26) * (small ? 0.75 : 1);
        const tx = x - Math.sin(angle) * len;
        const ty = y + Math.cos(angle) * len;
        const wake = ctx.createLinearGradient(x, y, tx, ty);
        wake.addColorStop(0, withAlpha(color, 0.6 * alpha));
        wake.addColorStop(1, withAlpha(color, 0));
        ctx.strokeStyle = wake;
        ctx.lineWidth = 2;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(tx, ty);
        ctx.stroke();
        ctx.lineCap = "butt";
      }

      if (inside) {
        const pr = this.reducedMotion ? 11 : 7 + 12 * pulse;
        const pa = this.reducedMotion ? 0.5 : 0.7 * (1 - pulse);
        ctx.strokeStyle = withAlpha(c.red, pa);
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(x, y, pr, 0, TAU);
        ctx.stroke();
      } else if (this.approaching.has(ac.icao24)) {
        ctx.strokeStyle = withAlpha(c.amber, 0.9);
        ctx.lineWidth = 1.25;
        ctx.setLineDash([2.5, 2.5]);
        ctx.beginPath();
        ctx.arc(x, y, 11, 0, TAU);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      ctx.save();
      ctx.globalAlpha = alpha;
      ctx.fillStyle = color;
      ctx.strokeStyle = c["blip-stroke"];
      if (glow > 0.3 || selected) {
        ctx.shadowColor = color;
        ctx.shadowBlur = selected ? 12 : 12 * glow;
      }
      if (angle !== null && this._glyph) {
        const s = base * (selected ? 1.3 : b.icao24 === this.hover ? 1.15 : 1);
        ctx.translate(x, y);
        ctx.rotate(angle);
        ctx.scale(s, s);
        ctx.fill(this._glyph);
        ctx.shadowBlur = 0;
        ctx.lineWidth = 0.9 / s;
        ctx.stroke(this._glyph);
      } else {
        ctx.beginPath();
        ctx.arc(x, y, selected ? 4.5 : 3.5, 0, TAU);
        ctx.fill();
        ctx.shadowBlur = 0;
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      ctx.restore();

      if (selected) {
        // a ring with four ticks that turn slowly: the lock-on
        const spin = animated ? (now / 4200) % TAU : 0;
        ctx.strokeStyle = c.cyan;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(x, y, 14, 0, TAU);
        ctx.stroke();
        for (let i = 0; i < 4; i++) {
          const a = spin + (i * Math.PI) / 2;
          ctx.beginPath();
          ctx.moveTo(x + 16 * Math.cos(a), y + 16 * Math.sin(a));
          ctx.lineTo(x + 21 * Math.cos(a), y + 21 * Math.sin(a));
          ctx.stroke();
        }
      }
    }

    // labels last, highest priority first, skipping overlaps
    ctx.font = `500 ${small ? 9.5 : 10.5}px ${MONO}`;
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    ctx.lineJoin = "round";
    const placed = [];
    const reserved = this._reserved || [];
    const byPriority = [...ordered].reverse();
    const limit = small ? 10 : 26;
    const gap = small ? 9 : 12;
    let count = 0;
    for (const b of byPriority) {
      const r = rank(b);
      if (count >= limit && r === 0) break;
      const text = b.ac.label || b.icao24.toUpperCase();
      const w = ctx.measureText(text).width + 10;
      const h = 16;
      const overlap = (q, p) => q.x < p.x + p.w && q.x + q.w > p.x && q.y < p.y + p.h && q.y + q.h > p.y;
      const hits = (q) => placed.some((p) => overlap(q, p)) || reserved.some((p) => overlap(q, p));
      const hitsLabels = (q) => placed.some((p) => overlap(q, p));
      const candidates = [[gap, -gap], [-gap - w, -gap], [gap, gap], [-gap - w, gap]]
        .map(([dx, dy]) => ({ x: b.x + dx, y: b.y + dy - h / 2, w, h }))
        .filter((q) => q.x >= 2 && q.x + q.w <= this.size - 2 && q.y >= 2 && q.y + q.h <= this.size - 2);
      // prefer a free spot, then one that only covers a ring label, never another callsign
      let rect = candidates.find((q) => !hits(q)) || candidates.find((q) => !hitsLabels(q));
      if (!rect) {
        if (r === 0 || !candidates.length) continue;
        rect = candidates[0];
      }
      const ly = rect.y + h / 2 + 0.5;
      placed.push(rect);
      count += 1;
      const appear = animated ? clamp((now - this._born.get(b.icao24)) / APPEAR_MS, 0, 1) : 1;
      ctx.save();
      ctx.globalAlpha = appear;
      if (r > 0) {
        // the ones that matter get a plate
        const edge = r === 3 ? c.cyan : r === 1 ? c.red : c.muted;
        ctx.fillStyle = withAlpha(c.panel, 0.92);
        roundRect(ctx, rect.x, rect.y, rect.w, rect.h, 5);
        ctx.fill();
        ctx.strokeStyle = withAlpha(edge, 0.75);
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.fillStyle = c.text;
      } else {
        // the rest are plain text with a halo, so the scope stays calm
        ctx.strokeStyle = withAlpha(c.panel, 0.85);
        ctx.lineWidth = 3;
        ctx.strokeText(text, rect.x + 5, ly);
        ctx.fillStyle = c.muted;
      }
      ctx.fillText(text, rect.x + 5, ly);
      ctx.restore();
    }
  }
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}
