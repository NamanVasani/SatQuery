import { test } from "node:test";
import assert from "node:assert/strict";
import { centreText, cropHeadline, CROP_LIMITS } from "./crop-map.ts";

const share = (cls, short, s) => ({ class: cls, label: short, short, share: s, colour: "#000" });

test("headline names the main crop and the runner-up with shares", () => {
  const text = cropHeadline([share("maize", "Maize", 0.55), share("soybean", "Soybean", 0.3)], 0.05, true);
  assert.equal(text, "Mostly maize (55% of the farmland), then soybean (30%).");
});

test("headline is honest when nothing is sure or nothing is farmland", () => {
  assert.match(cropHeadline([], 0.8, true), /^Not sure which crop/);
  assert.match(cropHeadline([], 0, true), /too few clear months, or no farmland/);
  assert.match(cropHeadline([share("grass_fallow", "Grass / fallow", 0.7)], 0, true), /no field crop/);
  assert.match(cropHeadline([share("rice", "Rice", 0.4)], 0.35, true), /Not sure for 35%/);
});

test("centre field gives two guesses when unsure", () => {
  const probs = [{ label: "Wheat", probability: 0.41 }, { label: "Rapeseed", probability: 0.3 }];
  assert.equal(centreText(probs, false, false), "This field: not sure. Best two guesses: wheat (41%) or rapeseed (30%).");
  assert.equal(centreText(probs, true, true), "The field at the centre of the box: most likely wheat (41% sure).");
});

test("no India-only wording in the crop limits", () => {
  const text = CROP_LIMITS.join(" ").toLowerCase();
  for (const word of ["rabi", "kharif", "india", "monsoon"]) assert.ok(!text.includes(word), word);
});
