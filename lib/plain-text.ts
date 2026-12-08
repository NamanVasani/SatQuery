// The API explains its limits for experts (benchmarks, model names, sampling
// details). People using the app see the same limits in plain words instead.

const REWRITES: Array<[RegExp, string]> = [
  [/^RGB radiometric differences/i, "Colour differences can come from clouds, lighting, season or shadows, not only real change."],
  [/^Before\/after ordering is supplied/i, "You choose which image is “before”; the dates are not read from the pictures."],
  [/^Mask selects a broad predicted/i, "The highlight shows a broad class of land, not individual objects."],
  [/^Sensor names, dates, band identities/i, "Sensor names and dates are the ones you entered; SatQuery cannot check them."],
  [/^Radar backscatter is not a direct object label/i, "Radar brightness is not an object label: smooth roads, wet soil, slopes and radar speckle can look like water or rough ground."],
];
const JARGON =
  /\b(IoU|holdout|accuracy|benchmark|VRSBench|RSVQA|CDVQA|SECOND|Test2?|validated|trained|model|checkpoint|ONNX|U-?Net|bilinear\w*|nearest-neighbou?r|provenance|sigma0|gamma0|DN|amplitude|mosaics?|resampl\w*|deterministic|hypothes\w*|grounding|raster)\b/i;
export const GENERIC_LIMITATION = "This is an estimate from the image and can be wrong. Check important findings yourself.";

export function plainLimitations(lines: readonly string[] | undefined): string[] {
  const out: string[] = [];
  let dropped = false;
  for (const line of lines ?? []) {
    const rewrite = REWRITES.find(([pattern]) => pattern.test(line));
    const text = rewrite ? rewrite[1] : JARGON.test(line) ? null : line;
    if (text === null) dropped = true;
    else if (!out.includes(text)) out.push(text);
  }
  if (dropped && !out.includes(GENERIC_LIMITATION)) out.push(GENERIC_LIMITATION);
  return out;
}
