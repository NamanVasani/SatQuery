// Run: node --experimental-strip-types --test lib/*.test.mjs
// Naman, 16 Dec: the area is always a SQUARE whose side is the chosen km, and it never leaves the
// country, state or city he chose.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fitSquare, placeName, regionFor, squareAround, squareInside, squareSidesKm } from "./square-area.ts";
import { pointInCountry, findCountry } from "./country-shape.ts";

const countries = JSON.parse(readFileSync(new URL("../public/data/countries.geojson", import.meta.url), "utf8"));
const states = JSON.parse(readFileSync(new URL("../public/data/states.geojson", import.meta.url), "utf8")).features;
const shape = (code) => countries.features.find((f) => f.properties.ADM0_A3 === code).geometry;
const shapes = Object.fromEntries(countries.features.map((f) => [f.properties.ADM0_A3, f.geometry]));
const near = (a, b, tol = 0.02) => Math.abs(a - b) <= tol;

test("the square's side is exactly the chosen km, everywhere on Earth", () => {
  for (const [lon, lat] of [[77.2, 28.6], [-58.4, -34.6], [10.7, 59.9], [36.8, -1.3], [-122.4, 37.8]]) {
    for (const km of [2, 5, 10, 20, 50]) {
      const [w, h] = squareSidesKm(squareAround(lon, lat, km * 1000));
      assert.ok(near(w, km) && near(h, km), `${km} km at ${lat}: got ${w} × ${h}`);
    }
  }
});

test("country only: a click inside gives a square inside, never a neighbour country", () => {
  const india = { name: "India", shape: shape("IND") };
  for (const [lon, lat] of [[78.5, 17.4], [75.8, 26.9], [88.4, 22.6], [77.6, 12.9]]) {
    for (const km of [10, 50]) {
      const fitted = fitSquare(lon, lat, km * 1000, india);
      assert.ok("box" in fitted, `${lat},${lon} ${km} km`);
      const [w, h] = squareSidesKm(fitted.box);
      assert.ok(near(w, km) && near(h, km));
      assert.ok(squareInside(fitted.box, india));
      const c = [(fitted.box[0] + fitted.box[2]) / 2, (fitted.box[1] + fitted.box[3]) / 2];
      assert.equal(findCountry(c[0], c[1], shapes), "IND", "the click never switches the country");
    }
  }
});

test("a square near the border slides back inside the country", () => {
  // Amritsar is about 25 km from Pakistan: a 50 km square there must not cross into Pakistan.
  const india = { name: "India", shape: shape("IND") };
  const fitted = fitSquare(74.87, 31.63, 50_000, india);
  assert.ok("box" in fitted);
  for (const [x, y] of [[fitted.box[0], fitted.box[1]], [fitted.box[0], fitted.box[3]]]) {
    assert.ok(!pointInCountry(x, y, shape("PAK")), "western corners stay out of Pakistan");
  }
});

test("a click outside the country is refused in plain words, with no coordinates", () => {
  const fitted = fitSquare(85, 10, 10_000, { name: "India", shape: shape("IND") }); // Bay of Bengal
  assert.ok("problem" in fitted);
  assert.match(fitted.problem, /outside India/);
  assert.doesNotMatch(fitted.problem, /\d+\.\d+/);
});

test("a non-India country works the same (Kenya, Brazil)", () => {
  for (const [code, lon, lat, name] of [["KEN", 36.8, -1.3, "Kenya"], ["BRA", -47.9, -15.8, "Brazil"]]) {
    const region = { name, shape: shape(code) };
    const fitted = fitSquare(lon, lat, 50_000, region);
    assert.ok("box" in fitted && squareInside(fitted.box, region), name);
  }
});

test("a chosen city keeps the square inside the city; clicks outside are refused", () => {
  const pune = { label: "Pune, India — city", kind: "city", countryName: "India", viewBounds: [73.736, 18.422, 73.976, 18.618] };
  const region = regionFor(pune, shape("IND"), "India", states);
  assert.equal(region.name, "Pune");
  const inside = fitSquare(73.97, 18.6, 10_000, region); // near the city edge: slid inside
  assert.ok("box" in inside && squareInside(inside.box, region));
  assert.ok(inside.box[2] <= 73.976 && inside.box[3] <= 18.618);
  const outside = fitSquare(74.3, 18.5, 10_000, region);
  assert.ok("problem" in outside && /outside Pune/.test(outside.problem));
  const tooBig = fitSquare(73.85, 18.52, 50_000, region);
  assert.ok("problem" in tooBig && /bigger than Pune/.test(tooBig.problem));
});

test("a chosen state keeps the square inside the state outline", () => {
  const kerala = { label: "Kerala, India — state/province", kind: "state", countryName: "India", viewBounds: [74.86, 8.18, 77.42, 12.79] };
  const region = regionFor(kerala, shape("IND"), "India", states);
  assert.equal(region.name, "Kerala");
  assert.notEqual(region.shape, shape("IND"), "uses Kerala's own outline");
  const fitted = fitSquare(76.3, 10.0, 20_000, region);
  assert.ok("box" in fitted && squareInside(fitted.box, region));
  const tamilNadu = fitSquare(78.1, 9.9, 10_000, region); // Madurai, Tamil Nadu
  assert.ok("problem" in tamilNadu && /outside Kerala/.test(tamilNadu.problem));
});

test("place names drop the kind and the country", () => {
  assert.equal(placeName({ label: "Gujarat, India — state/province", kind: "state", countryName: "India", viewBounds: [0, 0, 1, 1] }), "Gujarat");
  assert.equal(placeName({ label: "Paris, France — city", kind: "city", countryName: "France", viewBounds: [0, 0, 1, 1] }), "Paris");
});
