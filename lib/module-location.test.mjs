// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { LOCATION_STORAGE_PREFIX, locationKey, readLocations, writeLocations } from "./module-location.ts";

function memoryStorage() {
  const map = new Map();
  return {
    get length() { return map.size; },
    key: (i) => [...map.keys()][i] ?? null,
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => void map.set(k, v),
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
