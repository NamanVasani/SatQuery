/** Brightest value NASA's free daily night pictures can show: anything brighter shows as this. */
export const FREE_CAP = 38.2;

/** Enough digits to see a change: 3 for very dark areas (0.053), 2 below 1 (0.21), else 1 (38.2). */
export function fmtBrightness(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "n/a";
  return value.toFixed(value < 0.1 ? 3 : value < 1 ? 2 : 1);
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
