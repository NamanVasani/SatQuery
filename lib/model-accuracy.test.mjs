// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { MODEL_ACCURACY } from "./model-accuracy.ts";

test("every accuracy note has a plain headline, detail and verdict", () => {
  for (const notes of Object.values(MODEL_ACCURACY)) {
    for (const note of notes) {
      assert.ok(note.headline.length > 10 && note.detail.length > 40);
      assert.ok(["Good", "Okay", "Weak"].includes(note.verdict));
      assert.doesNotMatch(note.headline + note.detail, /ROC|AUC|F1|IoU|precision|recall/);
    }
  }
});
