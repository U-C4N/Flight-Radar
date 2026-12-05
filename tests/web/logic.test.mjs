// Pure helpers of the web page: geofence, projection, altitude colours, blip picking, look text.
import { test } from "node:test";
import assert from "node:assert/strict";

import { altitudeColor, project, nearestBlip, formatLook } from "../../static/js/radar.js";
import {
  Geofence, exitMarginKm, closestApproach, eventsToJsonl, eventsToCsv,
} from "../../static/js/alerts.js";

const plane = (icao24, distance_km, extra = {}) => ({
  icao24, label: icao24.toUpperCase(), distance_km, altitude_m: 3000,
  bearing_deg: 90, elevation_deg: 10, on_ground: false, ...extra,
});

// ---------------------------------------------------------------- geofence

test("one enter event when crossing in, none while inside", () => {
  const fence = new Geofence({ radiusKm: 10 });
  assert.deepEqual(fence.update([plane("abc", 20)], 100), []);
  const events = fence.update([plane("abc", 9)], 110);
  assert.equal(events.length, 1);
  assert.equal(events[0].kind, "enter");
  assert.equal(events[0].icao24, "abc");
  assert.equal(events[0].radius_km, 10);
  assert.equal(events[0].entered_at, 110);
  assert.ok(fence.inside.has("abc"));
  assert.deepEqual(fence.update([plane("abc", 5)], 120), []);
});

test("hysteresis: no exit between radius and radius + margin", () => {
  const fence = new Geofence({ radiusKm: 10 }); // margin 1 km
  fence.update([plane("abc", 9)], 0);
  assert.deepEqual(fence.update([plane("abc", 10.6)], 10), []);
  assert.deepEqual(fence.update([plane("abc", 9.9)], 20), []);
  assert.deepEqual(fence.update([plane("abc", 10.9)], 30), []);
  const events = fence.update([plane("abc", 11.2)], 40);
  assert.equal(events.length, 1);
  assert.equal(events[0].kind, "exit");
  assert.equal(events[0].exited_at, 40);
  assert.equal(events[0].duration_s, 40);
  assert.ok(!fence.inside.has("abc"));
});

test("default exit margin is max(0.5, 10 % of the radius)", () => {
  assert.equal(exitMarginKm(2), 0.5);
  assert.equal(exitMarginKm(5), 0.5);
  assert.equal(exitMarginKm(20), 2);
  assert.equal(new Geofence({ radiusKm: 30 }).exitMarginKm, 3);
});

test("grace: two missed refreshes tolerated, the third exits at the last seen time", () => {
  const fence = new Geofence({ radiusKm: 10 });
  fence.update([plane("abc", 4)], 100);
  fence.update([plane("abc", 3)], 115);
  assert.deepEqual(fence.update([], 130), []);
  assert.deepEqual(fence.update([], 145), []);
  const events = fence.update([], 160);
  assert.equal(events.length, 1);
  assert.equal(events[0].kind, "exit");
  assert.equal(events[0].exited_at, 115);
  assert.equal(events[0].min_distance_km, 3);
});

test("grace: reappearing in time resets the miss counter", () => {
  const fence = new Geofence({ radiusKm: 10 });
  fence.update([plane("abc", 4)], 0);
  fence.update([], 10);
  fence.update([], 20);
  assert.deepEqual(fence.update([plane("abc", 5)], 30), []);
  assert.deepEqual(fence.update([], 40), []);
  assert.deepEqual(fence.update([], 50), []);
  assert.equal(fence.update([], 60).length, 1);
});

test("ground aircraft ignored unless includeGround; altitude filter lets unknown through", () => {
  const fence = new Geofence({ radiusKm: 10 });
  assert.deepEqual(fence.update([plane("gnd", 2, { on_ground: true })], 0), []);
  const withGround = new Geofence({ radiusKm: 10, includeGround: true });
  assert.equal(withGround.update([plane("gnd", 2, { on_ground: true })], 0).length, 1);

  const capped = new Geofence({ radiusKm: 10, maxAltitudeM: 2000 });
  assert.deepEqual(capped.update([plane("high", 2, { altitude_m: 9000 })], 0), []);
  assert.equal(capped.update([plane("unk", 2, { altitude_m: null })], 0).length, 1);
});

test("shrinking the radius makes an inside aircraft exit at the next update", () => {
  const fence = new Geofence({ radiusKm: 20 });
  fence.update([plane("abc", 15)], 0);
  fence.setRadius(5);
  const events = fence.update([plane("abc", 15)], 10);
  assert.equal(events.length, 1);
  assert.equal(events[0].kind, "exit");
});

test("closest point tracks distance, altitude, bearing and elevation", () => {
  const fence = new Geofence({ radiusKm: 10 });
  fence.update([plane("abc", 8, { altitude_m: 4000, bearing_deg: 10, elevation_deg: 20 })], 0);
  fence.update([plane("abc", 2, { altitude_m: 2500, bearing_deg: 40, elevation_deg: 50 })], 10);
  fence.update([plane("abc", 6, { altitude_m: 2000, bearing_deg: 80, elevation_deg: 18 })], 20);
  const [exit] = fence.update([plane("abc", 30)], 30);
  assert.equal(exit.min_distance_km, 2);
  assert.equal(exit.altitude_m, 2500);
  assert.equal(exit.bearing_deg, 40);
  assert.equal(exit.elevation_deg, 50);
  assert.equal(exit.distance_km, 30);
});

test("events serialise to JSONL and CSV", () => {
  const fence = new Geofence({ radiusKm: 10 });
  const [enter] = fence.update([plane("abc", 4)], 1764950400);
  const jsonl = eventsToJsonl([enter]);
  const record = JSON.parse(jsonl.trim());
  assert.equal(record.kind, "enter");
  assert.equal(record.icao24, "abc");
  assert.equal(record.v, 1);
  assert.equal(record.ts, "2025-12-05T16:00:00Z");
  assert.equal(record.entered_at, "2025-12-05T16:00:00Z");
  const csv = eventsToCsv([enter]).trim().split("\n");
  assert.equal(csv.length, 2);
  assert.match(csv[0], /^ts,kind,icao24,label,distance_km/);
  assert.match(csv[1], /,enter,abc,ABC,/);
});

test("closestApproach: inbound, outbound and unknown speed", () => {
  // 20 km east of the observer flying west at 240 km/h: CPA 0 km in 5 minutes.
  const inbound = closestApproach({ distance_km: 20, bearing_deg: 90, track_deg: 270, speed_kmh: 240 });
  assert.ok(inbound.distance_km < 0.01);
  assert.ok(Math.abs(inbound.minutes - 5) < 1e-6);
  const outbound = closestApproach({ distance_km: 20, bearing_deg: 90, track_deg: 90, speed_kmh: 240 });
  assert.equal(outbound.minutes, 0);
  assert.ok(Math.abs(outbound.distance_km - 20) < 1e-9);
  assert.equal(closestApproach({ distance_km: 20, bearing_deg: 90, track_deg: 90, speed_kmh: null }), null);
});

// ---------------------------------------------------------------- projection

const near = (a, b) => Math.abs(a - b) < 1e-9;

test("project top view: distance and bearing around the observer", () => {
  const opts = { cx: 200, cy: 200, radiusPx: 100, rangeKm: 100 };
  const east = project("top", { distance_km: 50, bearing_deg: 90 }, opts);
  assert.ok(near(east.x, 250) && near(east.y, 200));
  const north = project("top", { distance_km: 50, bearing_deg: 0 }, opts);
  assert.ok(near(north.x, 200) && near(north.y, 150));
  const southWestEdge = project("top", { distance_km: 100, bearing_deg: 225 }, opts);
  assert.ok(near(southWestEdge.x, 200 - 100 * Math.SQRT1_2) && near(southWestEdge.y, 200 + 100 * Math.SQRT1_2));
  assert.equal(project("top", { distance_km: 120, bearing_deg: 0 }, opts), null);
  assert.equal(project("top", { distance_km: null, bearing_deg: 0 }, opts), null);
});

test("project sky view: zenith centre, horizon edge, r = (90 - elevation) / 90", () => {
  const opts = { cx: 100, cy: 100, radiusPx: 90, rangeKm: 50 };
  const zenith = project("sky", { azimuth_deg: 123, elevation_deg: 90 }, opts);
  assert.ok(near(zenith.x, 100) && near(zenith.y, 100));
  const southHorizon = project("sky", { azimuth_deg: 180, elevation_deg: 0 }, opts);
  assert.ok(near(southHorizon.x, 100) && near(southHorizon.y, 190));
  const west45 = project("sky", { azimuth_deg: 270, elevation_deg: 45 }, opts);
  assert.ok(near(west45.x, 55) && near(west45.y, 100));
  // azimuth falls back to bearing
  const fallback = project("sky", { bearing_deg: 90, elevation_deg: 0 }, opts);
  assert.ok(near(fallback.x, 190) && near(fallback.y, 100));
  assert.equal(project("sky", { azimuth_deg: 10, elevation_deg: null }, opts), null);
  assert.equal(project("sky", { azimuth_deg: 10, elevation_deg: -2 }, opts), null);
});

// ---------------------------------------------------------------- colours

test("altitudeColor bands", () => {
  assert.equal(altitudeColor(0), "#FF8A5B");
  assert.equal(altitudeColor(999), "#FF8A5B");
  assert.equal(altitudeColor(1000), "#FFD166");
  assert.equal(altitudeColor(2999), "#FFD166");
  assert.equal(altitudeColor(3000), "#3DDC97");
  assert.equal(altitudeColor(5999), "#3DDC97");
  assert.equal(altitudeColor(6000), "#4CC9F0");
  assert.equal(altitudeColor(8999), "#4CC9F0");
  assert.equal(altitudeColor(9000), "#A78BFA");
  assert.equal(altitudeColor(12000), "#A78BFA");
  assert.equal(altitudeColor(null), "#8A97B0");
  assert.equal(altitudeColor(undefined), "#8A97B0");
  assert.equal(altitudeColor(Number.NaN), "#8A97B0");
});

// ---------------------------------------------------------------- picking

test("nearestBlip picks the closest blip within 16 px", () => {
  const blips = [
    { icao24: "a", x: 100, y: 100 },
    { icao24: "b", x: 110, y: 100 },
    { icao24: "c", x: 300, y: 300 },
  ];
  assert.equal(nearestBlip(blips, 107, 101).icao24, "b");
  assert.equal(nearestBlip(blips, 98, 99).icao24, "a");
  assert.equal(nearestBlip(blips, 300, 315).icao24, "c");
  assert.equal(nearestBlip(blips, 300, 317), null);
  assert.equal(nearestBlip([], 0, 0), null);
  assert.equal(nearestBlip(blips, 200, 200, 200).icao24, "b");
});

// ---------------------------------------------------------------- look text

test("formatLook gives the compass word and elevation", () => {
  assert.equal(formatLook(315, 35, "en"), "North-west · 35° above the horizon");
  assert.equal(formatLook(315, 35.4, "en", { short: true }), "NW 35°↑");
  assert.equal(formatLook(315, 35, "tr", { short: true }), "KB 35°↑");
  assert.equal(formatLook(2, 10, "de", { short: true }), "N 10°↑");
  assert.equal(formatLook(90, null, "en"), "East");
  assert.equal(formatLook(null, null, "en"), "—");
});
