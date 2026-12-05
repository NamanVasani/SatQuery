import { chromium } from 'playwright';
// Usage: node scripts/record_demo.mjs DEMO_DATA_DIR OUTPUT_DIR (needs: npm i -D playwright)
// Records the README demo against the running app (API :8004, web :3000).
const DD = (process.argv[2] || 'demo-data').replace(/\/?$/, '/');
const OUT = process.argv[3] || 'demo-video';
const W = 1280, H = 800;
const b = await chromium.launch();
const ctx = await b.newContext({ viewport: { width: W, height: H }, recordVideo: { dir: OUT, size: { width: W, height: H } } });
const p = await ctx.newPage();
p.on('dialog', d => d.accept());
p.on('pageerror', e => console.log('PAGEERROR', e.message));
const t0 = Date.now(); const mark = m => console.log(((Date.now() - t0) / 1000).toFixed(1), m);
const pause = ms => p.waitForTimeout(ms);
await p.goto('http://127.0.0.1:3000/', { waitUntil: 'networkidle' });
mark('home'); await pause(5000);
// Drag the globe a little.
const g = await p.locator('.earth-sphere').boundingBox();
await p.mouse.move(g.x + g.width / 2, g.y + g.height / 2); await p.mouse.down();
await p.mouse.move(g.x + g.width / 2 - 160, g.y + g.height / 2 + 30, { steps: 25 }); await p.mouse.up();
await p.mouse.move(10, 10); await pause(1500);
// Find a place.
await p.getByLabel('Search worldwide locations').click();
await p.getByLabel('Search worldwide locations').pressSequentially('Kochi, India — city', { delay: 40 });
await p.getByLabel('Search worldwide locations').press('Enter');
mark('place'); await pause(5000);
// Upload a real Sentinel-2 chip for local land-cover segmentation.
await p.getByRole('link', { name: 'GeoTIFF Uploads' }).click(); await pause(1200);
await p.setInputFiles('#geotiff-file', DD + '1f179d5197dd.tif');
await p.waitForFunction(() => /analyzed locally|Rejected/.test(document.body.innerText), null, { timeout: 60000 });
mark('landcover'); await pause(3500);
await p.getByRole('button', { name: 'Graphs', exact: true }).first().click(); await pause(2500);
await p.getByRole('button', { name: 'Images', exact: true }).first().click(); await pause(800);
// Ask the scene questions (caption + VQA).
const ask = p.getByRole('button', { name: 'Answer scene question' });
await ask.scrollIntoViewIfNeeded(); await p.mouse.wheel(0, 250); await pause(1000);
await p.locator('text=Scene GeoTIFF or RGB TIFF').locator('input[type=file]').setInputFiles(DD + 'e67fd4e8e16e.tif');
await pause(600);
for (const q of ['Describe this scene', 'Is there water in the image?']) {
  const box = p.getByLabel('Scene question');
  await box.fill(''); await box.pressSequentially(q, { delay: 45 }); await pause(400);
  await ask.click();
  await p.waitForFunction(() => !document.body.innerText.includes('Analyzing scene'), null, { timeout: 60000 });
  await p.mouse.wheel(0, 300); mark(q); await pause(4500);
}
// Saved, reproducible reports.
await p.getByRole('link', { name: 'Reports & Evidence' }).click(); mark('reports'); await pause(4500);
await ctx.close(); await b.close(); mark('end');
