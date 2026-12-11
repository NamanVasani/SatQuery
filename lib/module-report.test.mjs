// Run: node --experimental-strip-types --test lib/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { buildModuleReport, pictureSource } from "./module-report.ts";

test("module pictures in raw base64 become data URLs; links stay as they are", () => {
  assert.equal(pictureSource("iVBORw0K"), "data:image/png;base64,iVBORw0K");
  assert.equal(pictureSource("data:image/png;base64,AAA"), "data:image/png;base64,AAA");
  assert.equal(pictureSource("http://127.0.0.1:8004/x.png"), "http://127.0.0.1:8004/x.png");
});

test("a module result becomes a Reports entry with every picture redrawn and server limits kept", async () => {
  const seen = [];
  const report = await buildModuleReport(
    {
      module: "Farm health",
      question: "How healthy is this field?",
      area: "Ludhiana (ਲੁਧਿਆਣਾ), Punjab, India",
      answer: "Field health score 6/100.",
      details: Array.from({ length: 20 }, (_, i) => `note ${i}`),
      images: { "Field health map": "iVBORw0K", missing: null, broken: "bad" },
    },
    async (source) => {
      seen.push(source);
      if (source === "bad") throw new Error("unreadable");
      return "data:image/png;base64,FULLHD";
    },
  );
  assert.equal(report.kind, "simple");
  assert.deepEqual(report.images, { "Field health map": "data:image/png;base64,FULLHD" });
  assert.deepEqual(seen, ["iVBORw0K", "bad"]);
  assert.equal(report.details.length, 12);
  assert.deepEqual(report.charts, []);
});

