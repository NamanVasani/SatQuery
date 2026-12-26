import { test } from "node:test";
import assert from "node:assert/strict";
import { periodProblem, yearsProblem } from "./period.ts";
import { apiFetch, UNREACHABLE } from "./api.ts";
import { describeArea } from "./area-description.ts";
import { reportArea } from "./module-report.ts";

test("empty or reversed dates are stopped in plain words", () => {
  assert.match(periodProblem("", ""), /choose both dates/);
  assert.match(periodProblem("", "2026-05-01"), /From date/);
  assert.match(periodProblem("2026-05-01", ""), /To date/);
  assert.match(periodProblem("2026-06-01", "2026-05-01"), /swap/);
  assert.equal(periodProblem("2026-05-01", "2026-05-01"), "");
});

test("before/after years must be different and in order", () => {
  assert.match(yearsProblem("2024", "2018"), /earlier/);
  assert.match(yearsProblem("2020", "2020"), /different/);
  assert.equal(yearsProblem("2018", "2024"), "");
});

test("a lost connection reads as plain words; a cancelled call keeps its own reason", async (t) => {
  const real = globalThis.fetch;
  t.after(() => { globalThis.fetch = real; });
  globalThis.fetch = async () => { throw new TypeError("Failed to fetch"); };
  await assert.rejects(apiFetch("/api/x"), { message: UNREACHABLE });
  globalThis.fetch = async () => { throw new DOMException("stopped", "AbortError"); };
  await assert.rejects(apiFetch("/api/x"), { name: "AbortError" });
});

test("reports never show coordinates, and a country alone becomes a place near a city", () => {
  const cities = [{ name: "Leipzig", admin1: "Saxony", country: "Germany", lat: 51.34, lon: 12.37, population: 600_000 }];
  const box = [12.9, 51.5, 13, 51.6];
  const area = describeArea(box, cities, [], "Germany");
  assert.match(area.label, /^Area \d+ km from Leipzig, Saxony, Germany$/);
  assert.match(reportArea("Germany", area.label, area.size), /^Area \d+ km from Leipzig/);
  for (const text of Object.values(describeArea(box, []))) assert.ok(!/°/.test(text), text);
});
