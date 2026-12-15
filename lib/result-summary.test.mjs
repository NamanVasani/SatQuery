// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { boxAreaKm2, changeGlance, cityChangeTone, farmTrend, formatKm2, meaningFor, opticalGlance, phenologyText, sceneSearchError } from "./result-summary.ts";

test("box area at the equator is about 111 x 111 km per degree", () => {
  const km2 = boxAreaKm2([0, -0.5, 1, 0.5]);
  assert.ok(Math.abs(km2 - 111.32 * 110.57) < 20, String(km2));
});

test("box area shrinks with latitude", () => {
  assert.ok(boxAreaKm2([0, 59.5, 1, 60.5]) < boxAreaKm2([0, -0.5, 1, 0.5]) * 0.55);
});

test("optical glance uses clear pixels and the measured share", () => {
  const g = opticalGlance({ index: "ndvi", target_fraction: 0.25, valid_fraction: 0.8 }, [0, 0, 0.1, 0.1]);
  assert.equal(g.percent, 25);
  const box = boxAreaKm2([0, 0, 0.1, 0.1]);
  assert.ok(Math.abs(g.km2 - box * 0.8 * 0.25) < 1e-9);
  assert.match(g.meaning, /Some greenery/);
});

test("optical glance multiplies by the region share (dry share is of vegetation only)", () => {
  const g = opticalGlance({ index: "ndmi", target_fraction: 0.5, valid_fraction: 1, region_fraction: 0.4 }, [0, 0, 0.1, 0.1]);
  assert.ok(Math.abs(g.km2 - boxAreaKm2([0, 0, 0.1, 0.1]) * 0.2) < 1e-9);
});

test("optical glance has no km2 for uploads without a box", () => {
  assert.equal(opticalGlance({ index: "ndvi", target_fraction: 0.5, valid_fraction: 1 }, null).km2, null);
});

test("meaning covers edges and unknown indices", () => {
  assert.match(meaningFor("ndvi", 1), /Mostly green/);
  assert.match(meaningFor("ndwi", 0), /Almost no/);
  assert.equal(meaningFor("xyz", 0.5), "");
});

test("formatKm2 picks readable units", () => {
  assert.equal(formatKm2(1234.4), "1,234 km²");
  assert.equal(formatKm2(12.34), "12.3 km²");
  assert.equal(formatKm2(0.25), "0.25 km² (25 ha)");
  assert.equal(formatKm2(0.004), "0.4 ha");
});

test("change glance verdict follows the net change", () => {
  assert.match(changeGlance({ index: "ndvi", estimated_gain_km2: 1, estimated_loss_km2: 4, stable_fraction: 0.9 }).verdict, /decreased by about 3\.0 km²/);
  assert.match(changeGlance({ index: "ndbi", estimated_gain_km2: 5, estimated_loss_km2: 1, stable_fraction: 0.9 }).verdict, /built-up land increased/);
  assert.match(changeGlance({ index: "ndvi", estimated_gain_km2: 2, estimated_loss_km2: 2.05, stable_fraction: 0.9 }).verdict, /Little overall change/);
  assert.match(changeGlance({ index: "ndvi", estimated_gain_km2: 0, estimated_loss_km2: 0, stable_fraction: 1 }).verdict, /Little overall change/);
});

test("farm trend needs two clear months and ignores cloudy ones", () => {
  assert.equal(farmTrend([{ status: "ok", score: 50, month: "2026-01" }, { status: "too_cloudy", month: "2026-02" }]), null);
  const t = farmTrend([
    { status: "ok", score: 40, month: "2026-01" },
    { status: "too_cloudy", month: "2026-02" },
    { status: "ok", score: 70, month: "2026-03" },
  ]);
  assert.deepEqual(t, { delta: 30, direction: "improving", fromMonth: "2026-01", toMonth: "2026-03" });
  assert.equal(farmTrend([{ status: "ok", score: 60, month: "a" }, { status: "ok", score: 58, month: "b" }]).direction, "steady");
  assert.equal(farmTrend([{ status: "ok", score: 80, month: "a" }, { status: "ok", score: 50, month: "b" }]).direction, "declining");
});

test("farm trend follows the latest step, like the notes (regression: 'Declining' next to 'crop is growing')", () => {
  const t = farmTrend([
    { status: "ok", score: 80, month: "2026-06" },
    { status: "ok", score: 30, month: "2026-08" },
    { status: "ok", score: 55, month: "2026-10" },
  ]);
  assert.equal(t.direction, "improving");
  assert.equal(t.fromMonth, "2026-08");
});

test("city change tone", () => {
  assert.equal(cityChangeTone("greenery_pp", -3), "bad");
  assert.equal(cityChangeTone("heat_c", 1.2), "bad");
  assert.equal(cityChangeTone("heat_c", -1), "good");
  assert.equal(cityChangeTone("built_pp", 5), "neutral");
  assert.equal(cityChangeTone("water_pp", null), "neutral");
  assert.equal(cityChangeTone("water_pp", -0.4), "neutral"); // map noise gets no colour (Dubai)
  assert.equal(cityChangeTone("trees_pp", -2), "bad");
});

test("future-date search error is plain, without 'Scene search failed (422):'", () => {
  const text = sceneSearchError(422, "Value error, The end date is in the future");
  assert.equal(text, "The end date is in the future.");
  assert.ok(!sceneSearchError(422, "").includes("422"));
});

test("crop calendar never says green-up and peak on the same day", () => {
  assert.equal(phenologyText("19 Feb", "19 Feb", "20 Mar", 50, 50), "The crop was already green at the first clear date; greenest around 19 Feb, harvest / dry-down 20 Mar.");
  assert.equal(phenologyText("1 Jan", "19 Feb", "20 Mar", 1, 50), "Green-up 1 Jan, peak 19 Feb, harvest / dry-down 20 Mar.");
});

test("built-up meaning: 61% is not called a dense city core (Karachi 20 km)", async () => {
  const { meaningFor } = await import("./result-summary.ts");
  assert.doesNotMatch(meaningFor("ndbi", 0.61), /dense city core/);
  assert.match(meaningFor("ndbi", 0.61), /Mostly built-up/);
  assert.match(meaningFor("ndbi", 0.95), /dense city core/);
  assert.notEqual(meaningFor("ndbi", 0.61), meaningFor("ndbi", 0.75));
});
