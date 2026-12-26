import { test } from "node:test";
import assert from "node:assert/strict";
import { centreText, cropHeadline, reliabilityText, CROP_LIMITS } from "./crop-map.ts";

const share = (cls, short, s) => ({ class: cls, label: short, short, share: s, colour: "#000" });

test("headline names the main crop and the runner-up with shares", () => {
  const text = cropHeadline([share("maize", "Maize", 0.55), share("soybean", "Soybean", 0.3)], 0.05, true);
  assert.equal(text, "Mostly maize (55% of the farmland), then soybean (30%).");
});

test("headline is honest when nothing is sure or nothing is farmland", () => {
  assert.match(cropHeadline([], 0.8, true), /^Not sure which crop/);
  assert.match(cropHeadline([], 0, true), /no farmland, too few clear months, or the satellite service was slow.*try again/);
  assert.match(cropHeadline([share("grass_fallow", "Grass / fallow", 0.7)], 0, true), /no field crop/);
  assert.match(cropHeadline([share("rice", "Rice", 0.4)], 0.35, true), /Not sure for 35%/);
});

test("centre field gives the top 3 crops and the reason when unsure", () => {
  const probs = [
    { label: "Wheat", probability: 0.41 },
    { label: "Rapeseed", probability: 0.3 },
    { label: "Grass", probability: 0.12 },
    { label: "Rice", probability: 0.05 },
  ];
  assert.equal(
    centreText(probs, false, false, ["low_confidence", "far_from_training"]),
    "This field: not sure. Top 3 likely crops: wheat (41%), rapeseed (30%), grass (12%). Why: no single crop was likely enough; this place is far from every surveyed field the model learnt from, so it is less reliable here.",
  );
  assert.equal(centreText(probs, true, true), "The field at the centre of the box: most likely wheat (about 41% likely).");
  assert.equal(centreText([], true, true), "");
  const named = [{ label: "Maize (corn)", short: "Maize", probability: 0.7 }];
  assert.equal(centreText(named, true, false), "This field: most likely maize (about 70% likely).");
});

test("no India-only wording in the crop limits", () => {
  const text = CROP_LIMITS.join(" ").toLowerCase();
  for (const word of ["rabi", "kharif", "india", "monsoon"]) assert.ok(!text.includes(word), word);
});

test("reliability uses the right held-out test for the place", () => {
  const india = { accuracy: 0.06, top3_accuracy: 0.22, answered_share: 0, answered_accuracy: null, country: "India" };
  assert.match(reliabilityText(india), /new areas of India, it almost never named a single crop; .* top 3 for 22%/);
  const far = { accuracy: 0.35, top3_accuracy: 0.66, answered_share: 0.02, answered_accuracy: 0.6, country: null };
  assert.match(reliabilityText(far), /never seen, it named one crop for 2% of fields and was right 60%/);
});

test("a tiny crop share is never called 'mostly' when most of the farmland is unsure", () => {
  const text = cropHeadline([share("wheat_barley", "Wheat / barley", 0.01)], 0.99, true);
  assert.doesNotMatch(text, /Mostly/);
  assert.match(text, /^Not sure which crop grows on 99% of the farmland\. Where a crop was clear: wheat \/ barley \(1%\)\.$/);
});
