// Plain-English sentences for the worldwide crop map (Farms & crops → Which crop).

export type CropShare = { class: string; label: string; short: string; share: number; colour: string };
type Probability = { label: string; short?: string; probability: number };

const pct = (v: number) => `${Math.round(v * 100)}%`;

/** One honest headline: the main crop and its share, or "not sure" when no crop is clear. */
export function cropHeadline(shares: CropShare[], unsureShare: number, areaMode: boolean): string {
  const where = areaMode ? "of the farmland" : "of this box";
  if (shares.length === 0) {
    return unsureShare > 0
      ? `Not sure which crop grows here: no crop was likely enough for any part ${where}.`
      : "No crop could be mapped here this time: no farmland, too few clear months, or the satellite service was slow. Please try again in a few minutes.";
  }
  const [first, second] = shares;
  if (first.class === "grass_fallow" && first.share >= 0.5) {
    return `Mostly no field crop: ${pct(first.share)} ${where} looks like grass, pasture or fallow land.`;
  }
  const next = second && second.share >= 0.1 ? `, then ${second.short.toLowerCase()} (${pct(second.share)})` : "";
  // "Mostly wheat (1%)" was shown when 99% was unsure (Punjab, 22 Dec): lead with the unsure part then.
  if (unsureShare > first.share) {
    return `Not sure which crop grows on ${pct(unsureShare)} ${where}. Where a crop was clear: ${first.short.toLowerCase()} (${pct(first.share)})${next}.`;
  }
  const main = `Mostly ${first.short.toLowerCase()} (${pct(first.share)} ${where})`;
  const unsure = unsureShare >= 0.2 ? `. Not sure for ${pct(unsureShare)}` : "";
  return `${main}${next}${unsure}.`;
}

/** Why the model would not name one crop, in plain words (codes come from the backend). */
export const UNSURE_REASONS: Record<string, string> = {
  low_confidence: "no single crop was likely enough",
  far_from_training: "this place is far from every surveyed field the model learnt from, so it is less reliable here",
  few_clear_months: "clouds hid this spot for many months of the year",
};

/**
 * The centre field's answer. Sure: one crop with how likely it is. Not sure: say so plainly and give the top 3
 * likely crops, so a wrong single crop is never shown as the answer.
 */
export function centreText(probabilities: Probability[], sure: boolean, areaMode: boolean, reasons: string[] = []): string {
  const [a] = probabilities;
  if (!a) return "";
  const lead = areaMode ? "The field at the centre of the box: " : "This field: ";
  const name = (p: Probability) => (p.short ?? p.label).toLowerCase();
  if (sure) return `${lead}most likely ${name(a)} (about ${pct(a.probability)} likely).`;
  const top = probabilities
    .slice(0, 3)
    .map((p) => `${name(p)} (${pct(p.probability)})`)
    .join(", ");
  const why = reasons.map((r) => UNSURE_REASONS[r]).filter(Boolean);
  const because = why.length ? ` Why: ${why.join("; ")}.` : "";
  return `${lead}not sure. Top 3 likely crops: ${top}.${because}`;
}

export type Reliability = {
  accuracy: number;
  top3_accuracy: number;
  answered_share: number;
  answered_accuracy: number | null;
  country: string | null;
};

/** How far to trust the answer here, from held-out tests that fit this place (its own country, or unseen countries). */
export function reliabilityText(r: Reliability): string {
  const country = r.country?.startsWith("United ") ? `the ${r.country}` : r.country;
  const where = country
    ? `This place is near surveyed fields in ${country} that the model learnt from. In tests on new areas of ${country}, `
    : "This place is far from every surveyed field the model learnt from. In tests on countries it had never seen, ";
  const named =
    r.answered_accuracy === null || r.answered_share < 0.01
      ? "it almost never named a single crop"
      : `it named one crop for ${pct(r.answered_share)} of fields and was right ${pct(r.answered_accuracy)} of those times`;
  return `${where}${named}; the right crop was in its top 3 for ${pct(r.top3_accuracy)} of fields.`;
}

export const CROP_LIMITS = [
  "A guide, not a survey: confirm on the ground before using it for payments, insurance or official records.",
  "Crops that look alike from space are grouped (wheat with barley, millet with sorghum). Vegetables, pulses, potatoes, sugar beet, sunflower and orchards are shown together as “other crop”.",
  "Two crops in one year on the same field (for example rice, then wheat) are shown as the main one.",
  "Cloudy months are filled from the months before and after; a field hidden by cloud for most of the year gets no answer.",
  "Countries without any training fields (for example in South-East Asia) were not tested; there the page more often says “not sure” and gives the top 3 likely crops instead of one.",
];
