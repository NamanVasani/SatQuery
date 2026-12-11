/**
 * Place names shown as "English (local)", e.g. "Ahmedabad (અમદાવાદ)" or "Dubai (دبي)".
 * Local-script names come from GeoNames (CC BY 4.0), added to the built-in lists by
 * backend/scripts/build_local_names.py. English always comes first; without a trusted local
 * name only the English name is shown.
 */

export const LOCAL_NAMES_CREDIT = "Local-script place names: GeoNames (geonames.org), CC BY 4.0";

// Latin letters (with accents), digits, spaces and common punctuation.
const LATIN_ONLY = /^[\p{Script=Latin}\p{N}\p{P}\p{Zs}\p{M}\p{S}]*$/u;

export function isLatin(text: string): boolean {
  return LATIN_ONLY.test(text);
}

/** "English (local)" when local is a non-Latin name different from English; otherwise English. */
export function withLocal(english: string, local?: string | null): string {
  const name = english.trim();
  const other = (local ?? "").trim();
  if (!name) return other;
  if (!other || isLatin(other) || name.toLocaleLowerCase().includes(other.toLocaleLowerCase())) return name;
  return `${name} (${other})`;
}

/** The label with every bracketed non-Latin name removed: "Ahmedabad (અમદાવાદ), India" -> "Ahmedabad, India". */
export function englishOnly(label: string): string {
  return label.replace(/ \(([^()]*)\)/g, (whole, inner: string) => (isLatin(inner) ? whole : "")).trim();
}
