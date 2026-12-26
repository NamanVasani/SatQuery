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
  /\b(IoU|holdout|accuracy|benchmark|VRSBench|RSVQA|CDVQA|SECOND|Test2?|validated|trained|VQA|model|checkpoint|ONNX|U-?Net|bilinear\w*|nearest-neighbou?r|provenance|sigma0|gamma0|DN|amplitude|mosaics?|resampl\w*|deterministic|hypothes\w*|grounding|raster)\b/i;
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

// Result sentences from the API carry formula details (index names, thresholds,
// "valid pixels"). People see the same result in plain words.
const ANSWER_REWRITES: Array<[RegExp, string]> = [
  [/\s*\([^()]*\b(?:NDVI|NDBI|NDWI|MNDWI|BSI|NDMI|EVI2?|VV|VH|dB|SHAP|grid)\b[^()]*\)/gi, ""],
  [/\s*The (?:[A-Z0-9]+ )?mean(?: over [a-z ]+)? is -?[\d.]+\./g, ""],
  [/mean [A-Z0-9]+ changed from -?[\d.]+ to -?[\d.]+\.\s*/g, ""],
  [/ beyond the [\d.]+ threshold/g, ""],
  [/exceed the RGB difference threshold/g, "changed colour clearly"],
  [/\bof (?:common |jointly )?valid (?:sampled )?pixels\b/g, "of the area"],
  [/of the area in the selected area/g, "of the selected area"],
  [/\bof clear pixels\b/g, "of the clear area"],
  [/\bclear pixels\b/g, "clear area"],
  [/\bClear pixels\b/g, "Clear area"],
  [/\bvalid pixels\b/g, "the area"],
  [/Model-(?:estimated|predicted) land cover(?: among the area)?/g, "Estimated land cover"],
  [/\bModel-(?:estimated|predicted)\b/g, "Estimated"],
  [/\bOur model\b/g, "SatQuery's estimate"],
  [/\bour model\b/g, "SatQuery's estimate"],
  [/\b[A-Z]{3,5} alone\b/g, "the colour test alone"],
  [/\b(?:NDVI|NDBI|NDWI|MNDWI|BSI|NDMI) /g, ""],
  [/ +([.,;:])/g, "$1"],
];

export function plainAnswer(text: string): string;
export function plainAnswer(text: string | null | undefined): string | null | undefined;
export function plainAnswer(text: string | null | undefined) {
  if (!text) return text;
  return ANSWER_REWRITES.reduce((out, [pattern, replacement]) => out.replace(pattern, replacement), text).trim();
}

// Error messages from the API sometimes name internals (catalogue, raster, model
// files). Show a plain message instead; normal messages pass through unchanged.
const ERROR_REWRITES: Array<[RegExp, string]> = [
  [/\b(CRS|georeferenc\w*)\b/i, "This file has no map position. Use a GeoTIFF saved with its map location."],
  [/\b(catalogue|catalog|STAC)\b/i, "The satellite picture search failed. Please try again in a minute."],
  [/\b(valid|usable|jointly valid)( Sentinel-1| optical and SAR)? pixels\b/i, "There was no clear satellite data for this area and these dates. Try another area or dates."],
  [/\b(raster|corrupt)\b/i, "This image could not be read. Try another file."],
  [/\b(CDSE|Sentinel Hub|checkpoint|ONNX|GGUF|VQA|hash check|integrity check|runtime|predictions|model output|spectral index|analysis grid|Traceback|[A-Z][a-z]+Error)\b/, "This step could not finish right now. Please try again."],
];

export function plainError(message: string): string {
  const hit = ERROR_REWRITES.find(([pattern]) => pattern.test(message));
  return hit ? hit[1] : message;
}
