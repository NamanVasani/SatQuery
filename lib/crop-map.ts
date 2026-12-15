// Plain-English sentences for the worldwide crop map (Farms & crops → Which crop).

export type CropShare = { class: string; label: string; short: string; share: number; colour: string };
type Probability = { label: string; probability: number };

const pct = (v: number) => `${Math.round(v * 100)}%`;

/** One honest headline: the main crop and its share, or "not sure" when no crop is clear. */
export function cropHeadline(shares: CropShare[], unsureShare: number, areaMode: boolean): string {
  const where = areaMode ? "of the farmland" : "of this box";
  if (shares.length === 0) {
    return unsureShare > 0
      ? `Not sure which crop grows here: no crop was likely enough for any part ${where}.`
      : "No crop could be mapped here: the box had too few clear months, or no farmland.";
  }
  const [first, second] = shares;
  if (first.class === "grass_fallow" && first.share >= 0.5) {
    return `Mostly no field crop: ${pct(first.share)} ${where} looks like grass, pasture or fallow land.`;
  }
  const main = `Mostly ${first.short.toLowerCase()} (${pct(first.share)} ${where})`;
  const next = second && second.share >= 0.1 ? `, then ${second.short.toLowerCase()} (${pct(second.share)})` : "";
  const unsure = unsureShare >= 0.2 ? `. Not sure for ${pct(unsureShare)}` : "";
  return `${main}${next}${unsure}.`;
}

/** The centre field's answer: one crop when sure, the best two guesses otherwise. */
export function centreText(probabilities: Probability[], sure: boolean, areaMode: boolean): string {
  const [a, b] = probabilities;
  if (!a) return "";
  const lead = areaMode ? "The field at the centre of the box: " : "This field: ";
  if (sure) return `${lead}most likely ${a.label.toLowerCase()} (${pct(a.probability)} sure).`;
  return `${lead}not sure. Best two guesses: ${a.label.toLowerCase()} (${pct(a.probability)}) or ${(b?.label ?? "").toLowerCase()} (${pct(b?.probability ?? 0)}).`;
}

export const CROP_LIMITS = [
  "A guide, not a survey: confirm on the ground before using it for payments, insurance or official records.",
  "Crops that look alike from space are grouped (wheat with barley, millet with sorghum). Vegetables, pulses, potatoes, sugar beet, sunflower and orchards are shown together as “other crop”.",
  "Two crops in one year on the same field (for example rice, then wheat) are shown as the main one.",
  "Cloudy months are filled from the months before and after; a field hidden by cloud for most of the year gets no answer.",
  "Countries without any training fields (for example in South-East Asia, China or Argentina) were not tested; treat answers there with extra care.",
];
