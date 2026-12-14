// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { PREVIEW_NOTE, PREVIEW_SIZE, previewBody } from "./preview.ts";

test("a preview asks for a small picture of the same place and dates, never native size", () => {
  const body = { west: 1, south: 2, east: 3, north: 4, date_from: "2026-01-01", width: 1920, height: 1920, native: true };
  const preview = previewBody(body);
  assert.equal(PREVIEW_SIZE, 512);
  assert.deepEqual([preview.width, preview.height, preview.preview, preview.native], [512, 512, true, false]);
  assert.deepEqual([preview.west, preview.north, preview.date_from], [1, 4, "2026-01-01"]);
  assert.equal(body.width, 1920, "the Full HD request body is left unchanged");
});

test("the preview note is plain words, not capitals", () => {
  assert.match(PREVIEW_NOTE, /full HD picture loading/);
  assert.notEqual(PREVIEW_NOTE, PREVIEW_NOTE.toUpperCase());
});
