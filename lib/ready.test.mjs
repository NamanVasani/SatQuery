import assert from "node:assert/strict";
import test from "node:test";
import { answersLive, aroundBox, isCalmRefusal, isLightServer, liveTimeout, readyFor, readyNote, readyPlaces, runsLive, savedLine, setLightServer } from "./ready.ts";
import { fetchPreview } from "./preview.ts";
import { pictureSource } from "./module-report.ts";

const place = (more) => ({ id: "a", page: "/flood", name: "Dhaka", country: "Bangladesh", iso3: "BGD", about: "", recorded_on: "27 December 2026", box: [90.3, 23.6, 90.5, 23.8], ...more });
const plan = (more) => ({ page: "/flood", place: { name: "Dhaka", country: "BGD", center: [23.7, 90.4] }, index: null, before_year: null, after_year: null, crop: null, ...more });

test("the full version never asks for ready places", async () => {
  assert.equal(isLightServer(), false);
  assert.deepEqual(await readyPlaces(), []);
});

test("a question from Home opens the ready place that answers it", () => {
  const places = [place()];
  assert.equal(readyFor(plan(), places)?.id, "a");
  assert.equal(readyFor(plan({ page: "/flood-risk" }), places), null);
  assert.equal(readyFor(plan({ place: null }), places), null);
  assert.equal(readyFor(plan({ place: { name: "Paris", country: "FRA", center: [48.8, 2.3] } }), places), null);
});

test("other years or another signal are another question", () => {
  const places = [place({ page: "/change", index: "ndwi", before_year: 2018, after_year: 2024 })];
  const ask = (more) => readyFor(plan({ page: "/change", ...more }), places);
  assert.ok(ask({ index: "ndwi", before_year: 2018, after_year: 2024 }));
  assert.ok(ask({}));
  assert.equal(ask({ index: "ndvi" }), null);
  assert.equal(ask({ before_year: 2020 }), null);
  assert.equal(ask({ after_year: 2025 }), null);
});

test("a crop needs the same crop and country; a whole country needs its own name", () => {
  const coffee = [place({ page: "/crop-atlas", crop: "coffee", iso3: "ETH", box: undefined })];
  const ethiopia = { name: "Ethiopia", country: "ETH", center: [9, 40] };
  assert.ok(readyFor(plan({ page: "/crop-atlas", crop: "coffee", place: ethiopia }), coffee));
  assert.equal(readyFor(plan({ page: "/crop-atlas", crop: "wheat", place: ethiopia }), coffee), null);
  const korea = [place({ page: "/night-lights", name: "South Korea", country: "South Korea", iso3: "KOR", box: undefined })];
  assert.ok(readyFor(plan({ page: "/night-lights", place: { name: "South Korea", country: "KOR", center: [36, 128] } }), korea));
  assert.equal(readyFor(plan({ page: "/night-lights", place: { name: "Seoul", country: "KOR", center: [37.5, 127] } }), korea), null);
});

test("saved results always say so", () => {
  assert.equal(readyNote("27 December 2026"), "Saved real result from 27 December 2026. Checking your own place needs the full version of SatQuery.");
  assert.equal(readyNote("27 December 2026", true), "Saved real result from 27 December 2026. You can also check your own place live, below.");
  assert.match(savedLine(place()), /^Saved real result from 27 December 2026/);
});

test("the map view has room around the square", () => {
  assert.deepEqual(aroundBox([1, 2, 3, 5]), [-1, -1, 5, 8]);
});

test("the light server asks for no quick previews", async () => {
  const real = globalThis.fetch;
  globalThis.fetch = () => assert.fail("asked for a preview");
  setLightServer(true);
  try {
    assert.equal(await fetchPreview("/api/satellite/image", {}, new AbortController().signal), null);
  } finally {
    setLightServer(false);
    globalThis.fetch = real;
  }
});

test("a JPEG in base64 is a picture, not a link", () => {
  assert.equal(pictureSource("/9j/4AAQ"), "data:image/jpeg;base64,/9j/4AAQ");
  assert.equal(pictureSource("/pictures/a.png"), "/pictures/a.png");
});

test("the light server runs only its live pages, and no whole countries", () => {
  assert.ok(runsLive("/flood") && answersLive(plan()));
  assert.equal(isCalmRefusal("This check needs the full version of SatQuery."), false);
  assert.equal(liveTimeout(180_000), 180_000);
  setLightServer(true, ["/flood-risk", "/night-lights"]);
  try {
    assert.equal(runsLive("/flood"), false);
    assert.equal(answersLive(plan()), false);
    assert.ok(answersLive(plan({ page: "/flood-risk" })));
    const kenya = { name: "Kenya", country: "KEN", center: [0, 38], kind: "country" };
    assert.equal(answersLive(plan({ page: "/night-lights", place: kenya })), false);
    assert.ok(answersLive(plan({ page: "/night-lights", place: { ...kenya, name: "Nairobi", kind: "city" } })));
    assert.ok(isCalmRefusal("This check needs the full version of SatQuery. On this free version, pick one of the ready places to see its saved real result."));
    assert.ok(isCalmRefusal("SatQuery is busy with other people's satellite checks right now, and yours waited too long for its turn."));
    assert.equal(isCalmRefusal("The free elevation and land maps could not be read just now."), false);
    assert.equal(liveTimeout(180_000), 300_000);
  } finally {
    setLightServer(false);
  }
});
