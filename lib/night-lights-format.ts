/** Brightest value NASA's free daily night pictures can show: anything brighter shows as this. */
export const FREE_CAP = 38.2;

/** One decimal everywhere, so 38.2 never sits next to 26.994. */
export function fmtBrightness(value: number | null | undefined): string {
  return value === null || value === undefined || !Number.isFinite(value) ? "n/a" : value.toFixed(1);
}

type Part = { name: string; mean: number; change_pct: number | null };

/** Splits the brightest/darkest parts: parts at the free-mode cap all show the same number, so they get
 * one plain line instead of identical table rows. */
export function splitCappedParts<P extends Part>(
  brightest: P[],
  darkest: P[],
  free: boolean,
): { capped: P[]; rows: Array<readonly ["Brightest" | "Darkest", P]> } {
  const atCap = (p: P) => free && p.mean >= FREE_CAP - 0.05;
  return {
    capped: brightest.filter(atCap),
    rows: [
      ...brightest.filter((p) => !atCap(p)).map((p) => ["Brightest", p] as const),
      ...darkest.filter((p) => !atCap(p)).map((p) => ["Darkest", p] as const),
    ],
  };
}
