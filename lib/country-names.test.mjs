// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { exactCountry, fullCountryName, searchCountries } from "./country-names.ts";
import { matchPlaces } from "./geography.ts";

const data = JSON.parse(readFileSync(new URL("../public/data/countries.geojson", import.meta.url), "utf8"));
const names = data.features.map((f) => fullCountryName(f.properties.NAME));

test("everyday names, accents and older names find the country first", () => {
  for (const [typed, name] of [
    ["uk", "United Kingdom"], ["usa", "United States of America"], ["us", "United States of America"], ["england", "United Kingdom"],
    ["holland", "Netherlands"], ["burma", "Myanmar"], ["ivory", "Côte d'Ivoire"], ["ivory coast", "Côte d'Ivoire"], ["cape verde", "Cabo Verde"],
    ["cote", "Côte d'Ivoire"], ["sao", "São Tomé and Príncipe"], ["curacao", "Curaçao"], ["congo", "Republic of the Congo"], ["w. sahara", "Western Sahara"],
  ]) assert.equal(searchCountries(names, typed)[0], name, typed);
  assert.ok(searchCountries(names, "uk").includes("Ukraine"), "Ukraine stays in the list, second");
  assert.ok(searchCountries(names, "cape").includes("Cabo Verde"));
});

test("an empty box lists every country A to Z", () => {
  assert.deepEqual(searchCountries(names, "").slice(0, 3), ["Afghanistan", "Åland", "Albania"]);
  assert.equal(searchCountries(names, "").length, names.length);
});

test("no shortened names are shown and every alias points at a listed country", () => {
  for (const name of names) assert.doesNotMatch(name, /\b(Is|Rep|Ter|Fr|St|Eq|N|S|W|Br|Barb|Herz|Gren)\./, name);
  for (const typed of ["uae", "turkiye", "drc", "macau", "vatican city", "korea", "swaziland", "st lucia", "gaza"]) assert.ok(exactCountry(names, typed), typed);
});

test("a full name typed before the list arrived is recognised; a half name is not", () => {
  assert.equal(exactCountry(names, "kenya"), "Kenya");
  assert.equal(exactCountry(names, "ken"), null);
  assert.equal(matchPlaces(names.map((n) => ({ label: `${n} — country` })), "Holland")[0].label, "Netherlands — country");
});
