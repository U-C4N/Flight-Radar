// Client-side geofence, closest-approach maths, event export and the alert beep.
// Pure module: nothing here touches the DOM at import time.

/** Exit hysteresis: an aircraft leaves only beyond radius + this margin. */
export function exitMarginKm(radiusKm) {
  return Math.max(0.5, 0.1 * radiusKm);
}

const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);

/**
 * Same rules as the Python GeofenceTracker (spec section 6):
 * enter at distance <= radius, exit beyond radius + margin, and an aircraft that is
 * missing (or not eligible) for more than `gracePolls` consecutive updates exits at the
 * time it was last seen. Times are Unix seconds.
 */
export class Geofence {
  constructor({
    radiusKm, exitMarginKm: margin = null, gracePolls = 2, maxAltitudeM = null, includeGround = false,
  } = {}) {
    this._fixedMargin = margin;
    this.gracePolls = gracePolls;
    this.maxAltitudeM = maxAltitudeM;
    this.includeGround = includeGround;
    this._state = new Map();
    this.setRadius(radiusKm);
  }

  setRadius(km) {
    this.radiusKm = Number(km);
  }

  get exitMarginKm() {
    return this._fixedMargin ?? exitMarginKm(this.radiusKm);
  }

  /** icao24 of every aircraft currently inside. */
  get inside() {
    return new Set(this._state.keys());
  }

  reset() {
    this._state.clear();
  }

  eligible(ac) {
    if (num(ac.distance_km) === null) return false;
    if (ac.on_ground && !this.includeGround) return false;
    const alt = num(ac.altitude_m);
    if (this.maxAltitudeM !== null && alt !== null && alt > this.maxAltitudeM) return false;
    return true;
  }

  update(aircraft, now) {
    const events = [];
    const seen = new Set();
    const exitAt = this.radiusKm + this.exitMarginKm;

    for (const ac of aircraft || []) {
      if (!ac || !ac.icao24 || !this.eligible(ac)) continue;
      const id = ac.icao24;
      const d = ac.distance_km;
      const st = this._state.get(id);
      if (!st) {
        if (d <= this.radiusKm) {
          const fresh = {
            label: ac.label || id.toUpperCase(),
            enteredAt: now,
            lastSeen: now,
            lastDistance: d,
            misses: 0,
            minDistance: d,
            altitude: num(ac.altitude_m),
            bearing: num(ac.bearing_deg),
            elevation: num(ac.elevation_deg),
          };
          this._state.set(id, fresh);
          seen.add(id);
          events.push(this._event("enter", id, fresh, now, d));
        }
        continue;
      }
      seen.add(id);
      st.misses = 0;
      st.lastSeen = now;
      st.lastDistance = d;
      if (ac.label) st.label = ac.label;
      if (d < st.minDistance) {
        st.minDistance = d;
        st.altitude = num(ac.altitude_m);
        st.bearing = num(ac.bearing_deg);
        st.elevation = num(ac.elevation_deg);
      }
      if (d > exitAt) {
        this._state.delete(id);
        events.push(this._event("exit", id, st, now, d, now));
      }
    }

    for (const [id, st] of [...this._state]) {
      if (seen.has(id)) continue;
      st.misses += 1;
      if (st.misses > this.gracePolls) {
        this._state.delete(id);
        events.push(this._event("exit", id, st, st.lastSeen, st.lastDistance, st.lastSeen));
      }
    }
    return events;
  }

  _event(kind, icao24, st, ts, distance, exitedAt = null) {
    const event = {
      kind,
      icao24,
      label: st.label,
      ts,
      distance_km: distance,
      min_distance_km: st.minDistance,
      altitude_m: st.altitude,
      bearing_deg: st.bearing,
      elevation_deg: st.elevation,
      radius_km: this.radiusKm,
      entered_at: st.enteredAt,
      exited_at: exitedAt,
    };
    if (kind === "exit") event.duration_s = Math.max(0, exitedAt - st.enteredAt);
    return event;
  }
}

/**
 * Closest point of approach on a straight track, flat-earth local frame (fine at radar ranges).
 * Returns {distance_km, minutes} or null when speed/track/position is unknown.
 * Aircraft flying away give minutes 0 and their current distance.
 */
export function closestApproach(ac) {
  const d = num(ac.distance_km);
  const b = num(ac.bearing_deg);
  const track = num(ac.track_deg);
  const speed = num(ac.speed_kmh);
  if (d === null || b === null || track === null || speed === null || speed <= 0) return null;
  const rad = Math.PI / 180;
  const px = d * Math.sin(b * rad);
  const py = d * Math.cos(b * rad);
  const vx = speed * Math.sin(track * rad);
  const vy = speed * Math.cos(track * rad);
  const tHours = -(px * vx + py * vy) / (vx * vx + vy * vy);
  if (tHours <= 0) return { distance_km: d, minutes: 0 };
  const cx = px + vx * tHours;
  const cy = py + vy * tHours;
  return { distance_km: Math.hypot(cx, cy), minutes: tHours * 60 };
}

/** ISO 8601 UTC with a Z and whole seconds, like flightradar.logbook.iso(). */
export function isoUtc(ts) {
  if (num(ts) === null) return null;
  return new Date(Math.round(ts * 1000)).toISOString().replace(/\.\d{3}Z$/, "Z");
}

/** One logbook-compatible record (spec section 7) per event. */
export function eventToRecord(event) {
  const record = {
    v: 1,
    ts: isoUtc(event.ts),
    kind: event.kind,
    icao24: event.icao24,
    label: event.label,
    distance_km: event.distance_km,
    min_distance_km: event.min_distance_km,
    altitude_m: event.altitude_m,
    bearing_deg: event.bearing_deg,
    elevation_deg: event.elevation_deg,
    radius_km: event.radius_km,
    entered_at: isoUtc(event.entered_at),
    exited_at: isoUtc(event.exited_at),
  };
  if (event.kind === "exit") record.duration_s = event.duration_s;
  return record;
}

export function eventsToJsonl(events) {
  return events.map((e) => JSON.stringify(eventToRecord(e))).join("\n") + (events.length ? "\n" : "");
}

const CSV_COLUMNS = [
  "ts", "kind", "icao24", "label", "distance_km", "min_distance_km", "altitude_m",
  "bearing_deg", "elevation_deg", "radius_km", "entered_at", "exited_at", "duration_s",
];

function csvCell(value) {
  if (value === null || value === undefined) return "";
  const text = typeof value === "number" ? String(Math.round(value * 1000) / 1000) : String(value);
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function eventsToCsv(events) {
  const rows = [CSV_COLUMNS.join(",")];
  for (const e of events) {
    const record = eventToRecord(e);
    rows.push(CSV_COLUMNS.map((c) => csvCell(record[c])).join(","));
  }
  return rows.join("\n") + "\n";
}

/** Short two-tone beep (880 Hz then 1320 Hz) on an existing AudioContext. */
export function playBeep(ctx) {
  if (!ctx) return;
  const start = ctx.currentTime + 0.01;
  [[880, 0], [1320, 0.16]].forEach(([freq, offset]) => {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0.0001, start + offset);
    gain.gain.exponentialRampToValueAtTime(0.25, start + offset + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + offset + 0.14);
    osc.connect(gain).connect(ctx.destination);
    osc.start(start + offset);
    osc.stop(start + offset + 0.16);
  });
}
