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
