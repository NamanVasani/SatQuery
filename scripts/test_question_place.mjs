import assert from 'node:assert/strict';
import { namedPlaces } from '../lib/question-place.ts';
const labels = ['Paris, France — city', 'Rome, Italy — city', 'York, UK — city'];
assert.deepEqual(namedPlaces('Measure greenery in Paris?', labels), [labels[0]]);
assert.deepEqual(namedPlaces('Show the biome in this area', labels), []);
assert.deepEqual(namedPlaces('Compare Paris and Rome', labels), labels.slice(0, 2));
assert.deepEqual(namedPlaces('Is New Yorkshire green?', labels), []);
console.log('Place boundaries and multiple-location checks passed');
