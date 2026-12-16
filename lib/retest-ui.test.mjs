// Run: node --experimental-strip-types --test lib/*.test.mjs
// Regression checks from the final real-user retest.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { describeArea } from "./area-description.ts";

const root = new URL("../", import.meta.url);
const read = (path) => readFileSync(new URL(path, root), "utf8");
const tsxFiles = () => [
  ...readdirSync(new URL("components/", root), { recursive: true }).filter((f) => String(f).endsWith(".tsx")).map((f) => `components/${f}`),
  ...readdirSync(new URL("app/", root), { recursive: true }).filter((f) => String(f).endsWith(".tsx")).map((f) => `app/${f}`),
];

test("no ALL-CAPS labels or picture captions in the pages (RADAR IMAGE, ... HIGHLIGHT, YOUR RESULTS)", () => {
  const offenders = [];
  for (const file of tsxFiles()) {
    const source = read(file);
    for (const match of source.matchAll(/>\s*([A-Z][A-Z ·&;,.'-]{5,}[A-Z])\s*</g)) offenders.push(`${file}: ${match[1]}`);
    for (const match of source.matchAll(/\.toUpperCase\(\)\}?\s*(HIGHLIGHT|RESULT)/g)) offenders.push(`${file}: ${match[0]}`);
    for (const match of source.matchAll(/\n\s+([A-Z]{4,}) ·/g)) offenders.push(`${file}: ${match[1]}`);
    if (/RADAR IMAGE|CHANGE RESULT|>BEFORE ·|>AFTER ·|<p>ADMIN<\/p>|\n\s*FROM\n/.test(source)) offenders.push(`${file}: caps caption`);
  }
  assert.deepEqual(offenders, []);
});

test("radar result line names the picked place, not the nearest big city", () => {
  const cities = [{ name: "The Hague", admin1: "South Holland", country: "Netherlands", lat: 52.08, lon: 4.27, population: 1_406_000 }];
  const box = [4.0, 51.92, 4.1, 52.02];
  assert.match(describeArea(box, cities, [], "Maasvlakte, Rotterdam").summary, /in Maasvlakte, Rotterdam/);
  // The result line names the place the person picked (no nearest-city guess, no raw coordinates).
  assert.match(read("components/evidence-panel.tsx"), /currentBox\[index\]\) && currentPlace \? ` inside \$\{currentPlace\}`/);
});

test("built-in city list includes Rotterdam, so the port is never '19 km from The Hague'", () => {
  const cities = JSON.parse(read("public/data/cities.geojson")).features.map((f) => f.properties.name);
  assert.ok(cities.includes("Rotterdam"));
});

test("opening Flood risk starts empty: no box, no sample run, any country", () => {
  const source = read("components/flood-risk.tsx");
  assert.doesNotMatch(source, /startRegion|useEffect\(\(\) => \{\s*void run/);
  assert.match(source, /useState<FieldBox \| null>\(null\)/);
  assert.match(source, /<BoxPicker/);
  assert.doesNotMatch(source, /India sample regions|IMD, CWC/);
});

test("Floods tabs have no India-only wording or region list", () => {
  for (const file of ["components/flood-check.tsx", "components/flood-risk.tsx", "components/module-pages/monsoon.tsx", "components/flood-result.tsx"]) {
    const source = read(file);
    assert.doesNotMatch(source, /Feb–Apr in India|India sample|Indian regions|monsoon tracker/, file);
  }
});

test("radar ships chip shows the object count, not 0.0%", () => {
  assert.match(read("components/evidence-panel.tsx"), /sar\.question_id === 'ships' && typeof sar\.extra\?\.object_count === 'number'/);
});

test("Ask SatQuery takes the place from the question, and the chosen area only as a fallback", () => {
  const source = read("components/satquery-provider.tsx");
  assert.match(source, /\/api\/ask\/route/);
  assert.match(source, /area: hasSelectedLocation \? \{ bbox, label: place/);
  // The pages the router can open take the hand-off and show the "You asked" box.
  for (const file of ["components/flood-risk.tsx", "components/flood-check.tsx", "components/module-pages/monsoon.tsx", "components/farm-health.tsx", "components/crop-type.tsx", "components/crop-atlas.tsx", "components/night-lights-view.tsx", "components/city-report-view.tsx"]) {
    assert.match(read(file), /useAskHandoff\(/, file);
    assert.match(read(file), /<AskedNote asked=\{asked\} \/>/, file);
  }
});
