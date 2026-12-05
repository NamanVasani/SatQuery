import assert from 'node:assert/strict';
import { geoOrthographic } from 'd3-geo';
import { earthTexturePixels } from '../lib/earth-texture.ts';
const texture = {width:8,height:4,data:new Uint8ClampedArray(8*4*4)};
for(let y=0;y<4;y++)for(let x=0;x<8;x++)texture.data.set([x*32,y*64,16,255],(y*8+x)*4);
const projection=geoOrthographic().translate([320,320]).scale(280);
const size=33,center=(16*size+16)*4;
const sample=rotation=>earthTexturePixels(texture,projection.rotate(rotation),size);
const initial=sample([0,0]);
assert.equal(initial.length,size*size*4);
assert.equal(initial[3],0,'Outside the sphere must be transparent');
assert.equal(initial[center+3],255);
assert.equal(initial[center],initial[center+1],'Equator and zero longitude must sample the texture centre');
assert(sample([-90,0])[center]>initial[center],'East rotation must select eastern texture coordinates');
assert(sample([0,-45])[center+1]<initial[center+1],'Northern view must sample northern texture coordinates');
assert.deepEqual(sample([180,0]),sample([-180,0]),'Date-line rotation must wrap the texture consistently');
console.log('Earth texture: round clipping, longitude, latitude and date-line checks passed');

// The spin fast path must produce the same pixels as full reprojection.
import { createTextureSampler } from '../lib/earth-texture.ts';
const big = {width:64,height:32,data:new Uint8ClampedArray(64*32*4)};
for(let i=0;i<big.data.length;i++)big.data[i]=(i*37)%251;
for (const tilt of [0,-20,35]) {
  const render = createTextureSampler(geoOrthographic().translate([320,320]).scale(280).rotate([0,tilt]), 41);
  for (const lon of [0,-65,123.4,180,-180,725]) {
    const full = earthTexturePixels(big, geoOrthographic().translate([320,320]).scale(280).rotate([lon,tilt]), 41);
    const fast = render(big, lon);
    let diff = 0;
    for (let i=0;i<full.length;i++) if (Math.abs(full[i]-fast[i])>1) diff++;
    // Float32 caching can move a handful of pixels across a texel edge.
    assert(diff < full.length*0.01, `sampler differs at tilt ${tilt}, lon ${lon}: ${diff}`);
  }
}
console.log('Earth texture: spin fast path matches full reprojection');
