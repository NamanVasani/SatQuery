// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { describeArea } from "./area-description.ts";

const cities = [
  { name: "Ahmedabad", admin1: "Gujarat", country: "India", lat: 23.03, lon: 72.58, local: "અમદાવાદ", population: 5_375_000 },
  { name: "Surat", admin1: "Gujarat", country: "India", lat: 21.2, lon: 72.84, local: "સુરત", population: 3_842_000 },
  { name: "Mumbai", admin1: "Maharashtra", country: "India", lat: 19.019, lon: 72.855, local: "मुंबई", population: 18_978_000 },
  { name: "The Hague", admin1: "South Holland", country: "Netherlands", lat: 52.08, lon: 4.27, population: 1_406_000 },
];
const around = (lat, lon, d = 0.05) => [lon - d, lat - d, lon + d, lat + d];

test("map click in Ahmedabad is titled with the city and its local script", () => {
  const area = describeArea(around(23.022, 72.58), cities);
  assert.equal(area.label, "Ahmedabad (અમદાવાદ), Gujarat, India");
  assert.ok(!area.label.startsWith("Area at"));
});

test("City report / Night lights box in Surat names the city, not just coordinates", () => {
  assert.equal(describeArea(around(21.211, 72.831), cities).label, "Surat (સુરત), Gujarat, India");
});

test("19.0760, 72.8777 is inside Mumbai, not '7 km from Mumbai'", () => {
  const area = describeArea(around(19.076, 72.8777), cities);
  assert.match(area.near, /^in Mumbai \(मुंबई\)/);
});

test("a searched place far from any listed city keeps its own name (Rotterdam, not The Hague)", () => {
  const area = describeArea(around(51.92, 4.48, 0.2), cities, [], "Rotterdam, South Holland, Netherlands");
  assert.equal(area.near, "in Rotterdam, South Holland, Netherlands");
  assert.ok(!area.near.includes("Hague"));
});

test("a click far from cities says how far, with local names", () => {
  const area = describeArea(around(22.3, 72.2), cities);
  assert.match(area.label, /^Area \d+ km from Ahmedabad \(અમદાવાદ\), Gujarat, India$/);
});

test("box sizes show the real size, never 0 × 0 km", async () => {
  const { sizeText, degreeBoxSize } = await import("./area-description.ts");
  assert.equal(sizeText(0.33, 0.33), "about 330 × 330 m");
  assert.equal(sizeText(49.62, 55.31), "about 49.6 × 55.3 km");
  assert.equal(degreeBoxSize(0.5, 26.95), "about 49.6 × 55.3 km");
});
