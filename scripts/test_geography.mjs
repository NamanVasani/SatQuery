import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { geoArea, geoOrthographic, geoPath } from 'd3-geo';
import {
  geometryBBox,
  visibleBBoxes,
  wrapLongitude,
} from '../lib/geography.ts';

assert.deepEqual(
  geometryBBox([
    [
      [179, -18],
      [-179, -16],
    ],
  ]),
  [179, -18, 181, -16],
);
assert.deepEqual(
  geometryBBox([
    [
      [72, 20],
      [80, 30],
    ],
  ]),
  [72, 20, 80, 30],
);
assert.equal(geometryBBox([[], [NaN, 1]]), null);
assert.equal(wrapLongitude(181), -179);
assert.deepEqual(visibleBBoxes([179.99, -18, 180.01, -17.99]), [
  [179.99, -18, 180, -17.99],
  [-180, -18, -179.99, -17.99],
]);
assert.deepEqual(visibleBBoxes([72, 20, 73, 21]), []);
assert.equal(visibleBBoxes([72.57, 23.02, 72.61, 23.06]).length, 1, 'Exact limit tolerates binary roundoff');
assert.deepEqual(visibleBBoxes([72.57, 23.02, 72.610001, 23.06]), []);
assert.deepEqual(visibleBBoxes([72, 86, 72.01, 86.01]), []);
const countries = JSON.parse(
  readFileSync(new URL('../public/data/countries.geojson', import.meta.url)),
);
assert.equal(countries.features.length, 242);
for (const name of [
  'India',
  'Fiji',
  'Russia',
  'Monaco',
  'Vatican',
  'Singapore',
]) {
  const feature = countries.features.find(
    (feature) => feature.properties.NAME === name,
  );
  assert.ok(feature, name);
  const bbox = geometryBBox(feature.geometry.coordinates);
  assert.ok(bbox[2] - bbox[0] < 360, name);
  assert.ok(geoArea(feature) < Math.PI * 2, `${name}: correct polygon winding`);
}
const path = geoPath(geoOrthographic());
assert.equal(
  path({ type: 'Point', coordinates: [180, 0] }),
  null,
  'Back of Earth is hidden',
);
assert.ok(
  path({ type: 'Point', coordinates: [0, 0] }),
  'Front of Earth is visible',
);
console.log(
  'Geography checks passed: country coverage, spherical clipping, date line and bounded viewport requests.',
);
