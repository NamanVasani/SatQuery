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


test("picture names with local script or symbols are cleaned so the server accepts the save", async () => {
  const report = await buildModuleReport(
    {
      module: "City report",
      question: "q",
      area: "Surat",
      answer: "a",
      images: { "Surat (સુરત), Katargam Taluka 2016": "AAA", "Night lights 2016 → 2024 / growth": "BBB", "નકશો": "CCC" },
    },
    async () => "data:image/png;base64,X",
  );
  const names = Object.keys(report.images);
  assert.deepEqual(names.slice(0, 2), ["Surat, Katargam Taluka 2016", "Night lights 2016 2024 growth"]);
  for (const name of names) assert.match(name, /^[A-Za-z0-9 _().,:'-]{1,60}$/);
  assert.equal(new Set(names).size, 3);
});

test("report area does not repeat the place when the description already names it", async () => {
  const { reportArea } = await import("./module-report.ts");
  assert.equal(
    reportArea("Surat (સુરત), Katargam Taluka", "Surat (સુરત), Gujarat, India", "about 33 × 36 km"),
    "Surat (સુરત), Gujarat, India (about 33 × 36 km)",
  );
  assert.equal(reportArea("51.9700, 4.0500", "19 km from The Hague", "about 7 × 11 km"), "51.9700, 4.0500 — 19 km from The Hague (about 7 × 11 km)");
  assert.equal(reportArea("", "centred at 1, 2", "2 km"), "centred at 1, 2 (2 km)");
});
