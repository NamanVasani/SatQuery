// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { LEGACY_REDIRECTS, SECTIONS, findTab, keyTitle, legacyTarget, pageKey, tabUrl, urlForKey } from "./routes.ts";

const root = new URL("../", import.meta.url);

test("the sidebar has exactly the 5 modules, in order", () => {
  assert.deepEqual(
    SECTIONS.map((s) => s.title),
    ["Floods", "Farms & crops", "Land & change", "Night lights", "City report"],
  );
});

test("each tab has its own address and page key", () => {
  assert.deepEqual(findTab("/floods/risk")?.tab.key, "/flood-risk");
  assert.deepEqual(findTab("/floods/")?.tab.key, "/flood");
  assert.equal(findTab("/floods/nope"), null);
  assert.equal(pageKey("/land/types?x=1"), "/landcover");
  assert.equal(pageKey("/reports"), "/reports");
  assert.equal(pageKey("/"), "/");
  assert.equal(urlForKey("/crop-atlas"), "/farms/atlas");
  assert.equal(urlForKey("/night-lights"), "/night-lights");
  assert.equal(keyTitle("/flood-risk"), "Floods · Flood risk");
  assert.equal(keyTitle("/city-report"), "City report");
  const keys = SECTIONS.flatMap((s) => s.tabs.map((t) => t.key));
  assert.equal(new Set(keys).size, keys.length, "page keys are unique");
  const urls = SECTIONS.flatMap((s) => s.tabs.map((t) => tabUrl(s, t)));
  assert.equal(new Set(urls).size, urls.length, "tab addresses are unique");
});

test("every old address opens the right new tab", () => {
  const expected = {
    "/flood": "/floods",
    "/flood-risk": "/floods/risk",
    "/monsoon": "/floods/monsoon",
    "/radar": "/floods/radar",
    "/farm": "/farms",
    "/crop-type": "/farms/crop",
    "/analysis": "/land",
    "/change": "/land/change",
    "/landcover": "/land/types",
    "/query": "/",
    "/planet": "/",
    "/ask": "/",
    "/ask/places": "/",
    "/places": "/",
    "/explore": "/",
    "/uploads": "/",
  };
  for (const [old, now] of Object.entries(expected)) assert.equal(legacyTarget(old), now, old);
  assert.equal(legacyTarget("/flood-risk/", "?a=1"), "/floods/risk?a=1");
  assert.equal(legacyTarget("/uploads", "?a=1"), "/");
  assert.equal(legacyTarget("/reports"), null);
  // Every redirect lands on a real tab (or Home), and the old key opens the same tab.
  for (const [old, now] of Object.entries(LEGACY_REDIRECTS)) {
    if (now === "/") continue;
    assert.ok(findTab(now), now);
    if (findTab(now).tab.key === old) assert.equal(urlForKey(old), now);
  }
});

test("every old and new address has a page file (so a reload never 404s)", () => {
  const urls = [...Object.keys(LEGACY_REDIRECTS), ...SECTIONS.flatMap((s) => s.tabs.map((t) => tabUrl(s, t)))];
  for (const url of urls) assert.ok(existsSync(new URL(`app${url}/page.tsx`, root)), url);
  for (const old of Object.keys(LEGACY_REDIRECTS)) {
    const page = readFileSync(new URL(`app${old}/page.tsx`, root), "utf8");
    assert.match(page, new RegExp(`redirect\\("${LEGACY_REDIRECTS[old].replace(/\//g, "\\/")}"\\)`), old);
  }
});

test("GeoTIFF Uploads is gone from the app", () => {
  assert.equal(existsSync(new URL("components/upload-pair.tsx", root)), false);
  assert.equal(existsSync(new URL("components/upload-fusion.tsx", root)), false);
  const shell = readFileSync(new URL("lib/modules.ts", root), "utf8");
  assert.doesNotMatch(shell, /GeoTIFF|\/uploads/);
});
