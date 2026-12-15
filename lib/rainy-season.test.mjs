import assert from "node:assert/strict";
import test from "node:test";
import { lastSeasonEnd, seasonText } from "./rainy-season.ts";

test("season names wrap over New Year", () => {
  assert.equal(seasonText([7, 8, 9]), "July to September");
  assert.equal(seasonText([12, 1, 2]), "December to February");
});

test("last rainy season end date", () => {
  const dec15 = new Date(Date.UTC(2026, 11, 15));
  assert.equal(lastSeasonEnd([7, 8, 9], dec15), "2026-09-30"); // Bihar / Sindh
  assert.equal(lastSeasonEnd([12, 1, 2], dec15), "2026-12-15"); // in season now: today
  assert.equal(lastSeasonEnd([1, 2, 3], dec15), "2026-03-31"); // Bolivia
  assert.equal(lastSeasonEnd([11, 12, 1], new Date(Date.UTC(2026, 5, 1))), "2026-01-31");
  assert.equal(lastSeasonEnd([1, 2], new Date(Date.UTC(2028, 2, 10))), "2028-02-29");
});
