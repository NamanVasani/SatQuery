// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { LOCATION_STORAGE_PREFIX, clearSavedLocations, locationKey, readLocations, savedRegion, writeLocations } from "./module-location.ts";

function memoryStorage() {
  const map = new Map();
  return {
    get length() { return map.size; },
    key: (i) => [...map.keys()][i] ?? null,
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => void map.set(k, v),
    removeItem: (k) => void map.delete(k),
  };
}
const DEFAULT = { place: "", bbox: [0, 0, 1, 1], locationError: "" };

test("each page path is its own key", () => {
  assert.equal(locationKey("/farm"), "/farm");
  assert.equal(locationKey("/farm/"), "/farm");
  assert.equal(locationKey("/analysis?x=1"), "/analysis");
  assert.equal(locationKey(""), "/");
  assert.equal(locationKey(null), "/");
});

test("choosing Pakistan in Farm health does not change Optical Analysis", () => {
  const storage = memoryStorage();
  writeLocations(storage, {
    "/farm": { ...DEFAULT, place: "Pakistan", bbox: [66, 24, 75, 37] },
    "/analysis": { ...DEFAULT, place: "India", bbox: [68, 8, 97, 35] },
  });
  const back = readLocations(storage, DEFAULT);
  assert.equal(back["/farm"].place, "Pakistan");
  assert.equal(back["/analysis"].place, "India");
  assert.equal(back["/flood"], undefined);
});

test("broken saved entries are ignored and errors are not kept", () => {
  const storage = memoryStorage();
  storage.setItem(LOCATION_STORAGE_PREFIX + "/radar", "{not json");
  storage.setItem(LOCATION_STORAGE_PREFIX + "/night-lights", JSON.stringify({ place: "x", bbox: [1, 2] }));
  storage.setItem(LOCATION_STORAGE_PREFIX + "/flood", JSON.stringify({ place: "Sindh", bbox: [67, 24, 68, 25], locationError: "old" }));
  storage.setItem("other-app", "1");
  const back = readLocations(storage, DEFAULT);
  assert.deepEqual(Object.keys(back), ["/flood"]);
  assert.equal(back["/flood"].locationError, "");
});

test("a server state (e.g. Sindh) chosen earlier is found again after a reload", () => {
  const regions = [
    { name: "Balochistan", bbox: [60, 24, 70, 32] },
    { name: "Sindh", bbox: [66.7, 23.6, 71.2, 28.5] },
  ];
  // What the page saved in localStorage before the reload
  const storage = memoryStorage();
  writeLocations(storage, { "/farm": { place: "Sindh, Pakistan", bbox: [66, 24, 67, 25] } });
  const saved = readLocations(storage, { place: "", bbox: [0, 0, 1, 1] })["/farm"];
  assert.equal(savedRegion(regions, saved.place, "Pakistan")?.name, "Sindh");
  assert.equal(savedRegion(regions, "Pakistan", "Pakistan"), null, "whole country");
  assert.equal(savedRegion(regions, "Sindh, Pakistan", ""), null);
  assert.equal(savedRegion(regions, "sindh, pakistan", "Pakistan")?.name, "Sindh");
});

test("old saved places and boxes are cleared so pages open empty", () => {
  const storage = memoryStorage();
  writeLocations(storage, { "/farm": { ...DEFAULT, place: "India", bbox: [68, 8, 97, 35] } });
  storage.setItem("satquery.box.v1:/farm", "[1,2,3,4]");
  storage.setItem("satquery.theme", "terra");
  clearSavedLocations(storage, ["satquery.box.v1:"]);
  assert.deepEqual(readLocations(storage, DEFAULT), {});
  assert.equal(storage.getItem("satquery.box.v1:/farm"), null);
  assert.equal(storage.getItem("satquery.theme"), "terra");
});
