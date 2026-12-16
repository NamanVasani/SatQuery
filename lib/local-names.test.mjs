// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { englishOnly, withLocal } from "./local-names.ts";
import { matchPlaces } from "./geography.ts";
import { namedPlaces } from "./question-place.ts";

test("English first, local name in brackets only when trusted and non-Latin", () => {
  assert.equal(withLocal("Ahmedabad", "અમદાવાદ"), "Ahmedabad (અમદાવાદ)");
  assert.equal(withLocal("Karachi", "کراچی"), "Karachi (کراچی)");
  assert.equal(withLocal("Dubai", "دبي"), "Dubai (دبي)");
  assert.equal(withLocal("London", undefined), "London");
  assert.equal(withLocal("Sao Paulo", "São Paulo"), "Sao Paulo");
});

test("englishOnly strips local names but keeps Latin brackets", () => {
  assert.equal(englishOnly("Ahmedabad (અમદાવાદ), India — city"), "Ahmedabad, India — city");
  assert.equal(englishOnly("Springfield (39.8, -89.6), United States — city"), "Springfield (39.8, -89.6), United States — city");
});

test("typing the English name still finds a labelled place", () => {
  const options = [{ label: "India (भारत) — country" }, { label: "Ahmedabad (અમદાવાદ), India — city" }];
  assert.equal(matchPlaces(options, "India").length, 1);
  assert.equal(matchPlaces(options, "ahmedabad, india").length, 1);
  assert.equal(matchPlaces(options, "India (भारत)").length, 1);
});

test("questions mention a place by English or local name", () => {
  const labels = ["Ahmedabad (અમદાવાદ), India — city", "Surat (સુરત), India — city"];
  assert.deepEqual(namedPlaces("How green is Ahmedabad?", labels), [labels[0]]);
  assert.deepEqual(namedPlaces("સુરત માં હરિયાળી", labels), [labels[1]]);
});

test("everyday country names find the map's country", () => {
  const options = [
    { label: "United States of America — country" },
    { label: "United Kingdom — country" },
    { label: "United Arab Emirates — country" },
    { label: "Bangladesh (বাংলাদেশ) — country" },
    { label: "Georgia, United States of America — state/province" },
  ];
  assert.deepEqual(matchPlaces(options, "United States").map((o) => o.label), ["United States of America — country"]);
  assert.deepEqual(matchPlaces(options, "USA").map((o) => o.label), ["United States of America — country"]);
  assert.deepEqual(matchPlaces(options, "uk").map((o) => o.label), ["United Kingdom — country"]);
  assert.deepEqual(matchPlaces(options, "Bangla").map((o) => o.label), ["Bangladesh (বাংলাদেশ) — country"]);
  assert.equal(matchPlaces(options, "United").length, 0); // three countries start with it
  assert.equal(matchPlaces(options, "Uni").length, 0);
});
