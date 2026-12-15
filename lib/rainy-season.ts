// The place's own rainy season (from /api/flood-risk/season) in plain words and dates.
// No imports on purpose: the tests run this file directly with Node.

export type Season = {
  monthly_rain_mm: number[];
  wet_months: number[];
  dry_months: number[];
  annual_rain_mm: number;
  wet_share: number;
  seasonal: boolean;
  source: string;
};

const NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** "July to September" (wraps over New Year: "December to February"). */
export function seasonText(months: number[]): string {
  if (!months.length) return "";
  return months.length === 1 ? NAMES[months[0] - 1] : `${NAMES[months[0] - 1]} to ${NAMES[months[months.length - 1] - 1]}`;
}

const iso = (d: Date) => `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;

/**
 * The day to check (YYYY-MM-DD): the last day of the most recent rainy season that has already ended,
 * or today while the season is still on (then the newest radar pass is used).
 */
export function lastSeasonEnd(wetMonths: number[], today: Date): string {
  const last = wetMonths[wetMonths.length - 1];
  const todayMonth = today.getUTCMonth() + 1;
  if (wetMonths.includes(todayMonth)) return iso(today);
  let year = today.getUTCFullYear();
  if (last > todayMonth) year -= 1;
  return iso(new Date(Date.UTC(year, last, 0))); // day 0 of the next month = last day of `last`
}
