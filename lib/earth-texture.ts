import type { GeoProjection } from "d3-geo";

// Share the SVG projection so the imagery and clickable country boundaries stay aligned.
// `width`×`height` canvas pixels cover a `viewWidth`×`viewHeight` region of SVG user space.
export function earthTexturePixels(
  texture: ImageData,
  projection: GeoProjection,
  size: number,
  height = size,
  viewWidth = 640,
  viewHeight = 640,
) {
  const width = size;
  const pixels = new Uint8ClampedArray(width * height * 4);
  const [cx, cy] = projection.translate();
  const radius = projection.scale();
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const sx = ((x + 0.5) * viewWidth) / width,
        sy = ((y + 0.5) * viewHeight) / height;
      const nx = (sx - cx) / radius,
        ny = (sy - cy) / radius;
      const distance = nx * nx + ny * ny;
      if (distance > 1) continue;
      const location = projection.invert?.([sx, sy]);
      if (!location) continue;
      const [longitude, latitude] = location;
      const tx = Math.floor((((longitude + 540) % 360) / 360) * texture.width);
      const ty = Math.min(
        texture.height - 1,
        Math.max(0, Math.floor(((90 - latitude) / 180) * texture.height)),
      );
      const source = (ty * texture.width + tx) * 4;
      const target = (y * width + x) * 4;
      const light = Math.max(
        0,
        (-0.4 * nx - 0.6 * ny + 0.8 * Math.sqrt(1 - distance)) / Math.sqrt(1.16),
      );
      const shade = 0.4 + 0.6 * light;
      pixels[target] = texture.data[source] * shade;
      pixels[target + 1] = texture.data[source + 1] * shade;
      pixels[target + 2] = texture.data[source + 2] * shade;
      pixels[target + 3] = 255;
    }
  }
  return pixels;
}

/**
 * Fast path for spinning the globe around its axis.
 *
 * Changing only the first rotation angle (longitude) shifts every visible
 * pixel's longitude by the same amount. So the expensive inverse projection
 * is done once per tilt/zoom/size, and each animation frame is a table lookup.
 * `projection` must have rotation [0, tilt]; pass the live longitude to render().
 */
export function createTextureSampler(
  projection: GeoProjection,
  size: number,
  height = size,
  viewWidth = 640,
  viewHeight = 640,
) {
  const width = size;
  const count = width * height;
  const longitudes = new Float32Array(count);
  const rows = new Int32Array(count).fill(-1);
  const shades = new Float32Array(count);
  const latitudes = new Float32Array(count);
  const [cx, cy] = projection.translate();
  const radius = projection.scale();
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const sx = ((x + 0.5) * viewWidth) / width,
        sy = ((y + 0.5) * viewHeight) / height;
      const nx = (sx - cx) / radius,
        ny = (sy - cy) / radius;
      const distance = nx * nx + ny * ny;
      if (distance > 1) continue;
      const location = projection.invert?.([sx, sy]);
      if (!location) continue;
      const i = y * width + x;
      longitudes[i] = location[0];
      latitudes[i] = location[1];
      rows[i] = 0;
      const light = Math.max(0, (-0.4 * nx - 0.6 * ny + 0.8 * Math.sqrt(1 - distance)) / Math.sqrt(1.16));
      shades[i] = 0.4 + 0.6 * light;
    }
  }
  return function render(texture: ImageData, longitude: number) {
    const pixels = new Uint8ClampedArray(count * 4);
    for (let i = 0; i < count; i++) {
      if (rows[i] < 0) continue;
      // d3 rotate([λ, φ]) moves longitude L to L + λ, so the source is L - λ.
      const lon = longitudes[i] - longitude;
      const tx = Math.floor(((((lon + 540) % 360) + 360) % 360 / 360) * texture.width) % texture.width;
      const ty = Math.min(texture.height - 1, Math.max(0, Math.floor(((90 - latitudes[i]) / 180) * texture.height)));
      const source = (ty * texture.width + tx) * 4;
      const target = i * 4;
      const shade = shades[i];
      pixels[target] = texture.data[source] * shade;
      pixels[target + 1] = texture.data[source + 1] * shade;
      pixels[target + 2] = texture.data[source + 2] * shade;
      pixels[target + 3] = 255;
    }
    return pixels;
  };
}
