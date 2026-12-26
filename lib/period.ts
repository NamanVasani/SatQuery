// Dates and years people type, checked before anything is sent (an empty date used to reach the server).

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** What is wrong with a from/to date pair, in plain words; "" when it can be used. */
export function periodProblem(from: string, to: string): string {
  if (!DAY.test(from) && !DAY.test(to)) return "Please choose both dates: From and To.";
  if (!DAY.test(from)) return "Please choose the From date.";
  if (!DAY.test(to)) return "Please choose the To date.";
  if (from > to) return "The From date is after the To date. Please swap them.";
  return "";
}

/** The same for a before/after pair of years. */
export function yearsProblem(before: string | number, after: string | number): string {
  const [a, b] = [Number(before), Number(after)];
  if (!a || !b) return "Please choose both years.";
  if (a === b) return "Please choose two different years.";
  if (a > b) return "The before year must be earlier than the after year.";
  return "";
}
