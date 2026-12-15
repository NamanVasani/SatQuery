import { test } from "node:test";
import assert from "node:assert/strict";
import { fmtBrightness, splitCappedParts } from "./night-lights-format.ts";

test("brightness always has one decimal (Ahmedabad: 38.2 next to 26.994)", () => {
  assert.equal(fmtBrightness(26.994), "27.0");
  assert.equal(fmtBrightness(38.2), "38.2");
  assert.equal(fmtBrightness(null), "n/a");
});

test("capped brightest parts become one line, not identical rows", () => {
  const p = (name, mean) => ({ name, mean, change_pct: 0 });
  const out = splitCappedParts([p("Centre", 38.2), p("North", 38.2), p("East", 30.1)], [p("West", 2)], true);
  assert.deepEqual(out.capped.map((x) => x.name), ["Centre", "North"]);
  assert.deepEqual(out.rows.map(([k, x]) => `${k}:${x.name}`), ["Brightest:East", "Darkest:West"]);
  assert.equal(splitCappedParts([p("Centre", 38.2)], [], false).capped.length, 0);
});

test("small brightness values keep enough digits to show a change", () => {
  assert.equal(fmtBrightness(0.044), "0.044");
  assert.equal(fmtBrightness(0.37), "0.37");
  assert.equal(fmtBrightness(11.04), "11.0");
});
