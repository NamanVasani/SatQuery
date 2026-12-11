/** Dates of the pictures the land-cover model really used: the mosaic's source tiles (the same dates as
 * the "Satellite image taken" line), falling back to the search scene. */
export function landcoverModelDates(analysis: {
  scene?: { datetime: string } | null;
  provenance?: { sources?: Array<{ datetime: string }> } | null;
}): string {
  const dates = [...new Set((analysis.provenance?.sources ?? []).map((tile) => tile.datetime.slice(0, 10)))]
    .sort()
    .reverse();
  if (dates.length) return dates.join(", ");
  return analysis.scene?.datetime.slice(0, 10) ?? "latest date";
}
