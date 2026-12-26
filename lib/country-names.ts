// Country names as people write and type them. The map data shortens some ("W. Sahara", "Dem. Rep. Congo").
import { englishOnly } from "./local-names.ts";

/** Search key for a place name: lower case, accents removed ("Reykjavík" and "reykjavik" match). */
export function placeKey(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").replace(/ø/gi, "o").replace(/æ/gi, "ae").replace(/ð/gi, "d").replace(/ł/gi, "l").replace(/[’‘]/g, "'").trim().toLocaleLowerCase();
}

const FULL_NAMES: Record<string, string> = {
  "Marshall Is.": "Marshall Islands",
  "N. Mariana Is.": "Northern Mariana Islands",
  "U.S. Virgin Is.": "United States Virgin Islands",
  "British Virgin Is.": "British Virgin Islands",
  "S. Geo. and the Is.": "South Georgia and the South Sandwich Islands",
  "Br. Indian Ocean Ter.": "British Indian Ocean Territory",
  "Pitcairn Is.": "Pitcairn Islands",
  "Falkland Is.": "Falkland Islands",
  "Cayman Is.": "Cayman Islands",
  "Turks and Caicos Is.": "Turks and Caicos Islands",
  eSwatini: "Eswatini",
  "S. Sudan": "South Sudan",
  "Solomon Is.": "Solomon Islands",
  "São Tomé and Principe": "São Tomé and Príncipe",
  "St. Vin. and Gren.": "Saint Vincent and the Grenadines",
  "St. Kitts and Nevis": "Saint Kitts and Nevis",
  "Cook Is.": "Cook Islands",
  "W. Sahara": "Western Sahara",
  "St. Pierre and Miquelon": "Saint Pierre and Miquelon",
  "Wallis and Futuna Is.": "Wallis and Futuna",
  "St-Martin": "Saint Martin",
  "St-Barthélemy": "Saint Barthélemy",
  "Fr. Polynesia": "French Polynesia",
  "Fr. S. Antarctic Lands": "French Southern and Antarctic Lands",
  "Eq. Guinea": "Equatorial Guinea",
  "Dominican Rep.": "Dominican Republic",
  "Faeroe Is.": "Faroe Islands",
  "N. Cyprus": "Northern Cyprus",
  "Dem. Rep. Congo": "Democratic Republic of the Congo",
  Congo: "Republic of the Congo",
  "Central African Rep.": "Central African Republic",
  "Bosnia and Herz.": "Bosnia and Herzegovina",
  "Indian Ocean Ter.": "Australian Indian Ocean Territories",
  "Heard I. and McDonald Is.": "Heard Island and McDonald Islands",
  "Ashmore and Cartier Is.": "Ashmore and Cartier Islands",
  "Antigua and Barb.": "Antigua and Barbuda",
};

/** The country's full name ("W. Sahara" → "Western Sahara"). */
export const fullCountryName = (name: string): string => FULL_NAMES[name] ?? name;

/** Everyday, short and older names → the name shown in the list. Keys and values are search keys. */
const ALIASES: Record<string, string> = Object.fromEntries(
  Object.entries({
    "United States of America": ["usa", "us", "u.s.", "u.s.a.", "united states", "america", "the states"],
    "United Kingdom": ["uk", "u.k.", "britain", "great britain", "england", "scotland", "wales", "northern ireland", "gb"],
    "United Arab Emirates": ["uae", "u.a.e.", "emirates", "dubai", "abu dhabi"],
    Netherlands: ["holland", "the netherlands"],
    Myanmar: ["burma"],
    "Côte d'Ivoire": ["ivory coast"],
    "Cabo Verde": ["cape verde"],
    Czechia: ["czech republic"],
    Turkey: ["turkiye"],
    Eswatini: ["swaziland"],
    "North Macedonia": ["macedonia"],
    "Timor-Leste": ["east timor"],
    "South Korea": ["korea", "republic of korea", "rok"],
    "North Korea": ["dprk", "democratic people's republic of korea"],
    "Democratic Republic of the Congo": ["drc", "dr congo", "congo kinshasa", "zaire", "dem. rep. congo"],
    "Republic of the Congo": ["congo", "congo brazzaville"],
    Ireland: ["eire", "republic of ireland"],
    Germany: ["deutschland"],
    Spain: ["espana"],
    Switzerland: ["suisse", "schweiz"],
    India: ["bharat"],
    Iran: ["persia"],
    Thailand: ["siam"],
    "Sri Lanka": ["ceylon"],
    Cambodia: ["kampuchea"],
    China: ["prc", "people's republic of china"],
    Russia: ["russian federation"],
    Vatican: ["vatican city", "holy see"],
    Palestine: ["west bank", "gaza", "palestinian territories"],
    Macao: ["macau"],
    "New Zealand": ["nz", "aotearoa"],
    "South Africa": ["rsa"],
    "Saudi Arabia": ["ksa"],
    "Papua New Guinea": ["png"],
    "Bosnia and Herzegovina": ["bosnia"],
    "Saint Lucia": ["st lucia", "st. lucia"],
    "Saint Helena": ["st helena", "st. helena"],
    "Saint Kitts and Nevis": ["st kitts", "st. kitts and nevis"],
    "Saint Vincent and the Grenadines": ["st vincent", "st. vincent"],
    "Marshall Islands": ["marshall is."],
    "Western Sahara": ["w. sahara"],
    Micronesia: ["federated states of micronesia"],
  }).flatMap(([name, others]) => others.map((other) => [placeKey(other), placeKey(name)])),
);

/** The listed country an everyday name means, as a search key ("holland" → "netherlands"). */
export const countryAlias = (typed: string): string | undefined => ALIASES[placeKey(typed).replace(/^the /, "")] ?? ALIASES[placeKey(typed)];

const bare = (label: string) => label.replace(/ — country$/, "");

/** Countries for what was typed, best first: A–Z when empty; "uk" gives the United Kingdom before Ukraine. */
export function searchCountries(labels: readonly string[], typed: string): string[] {
  const sorted = [...new Set(labels)].sort((a, b) => a.localeCompare(b));
  const q = placeKey(typed);
  if (!q) return sorted;
  const alias = countryAlias(q);
  // Names being typed: "holl" already offers the Netherlands.
  const partial = new Set(q.length < 3 ? [] : Object.keys(ALIASES).filter((key) => key.startsWith(q)).map((key) => ALIASES[key]));
  const rank = (label: string): number => {
    const full = placeKey(bare(label));
    const english = placeKey(englishOnly(bare(label)));
    if (full === q || english === q) return 0;
    if (alias === english) return 1;
    if (full.startsWith(q)) return 2;
    if (partial.has(english)) return 3;
    if (full.split(/[\s,()'-]+/).some((word) => word.startsWith(q))) return 4;
    return q.length > 1 && full.includes(q) ? 5 : 9;
  };
  return sorted
    .map((label) => [rank(label), label] as const)
    .filter(([place]) => place < 9)
    .sort((a, b) => a[0] - b[0])
    .map(([, label]) => label);
}

/** The one country a fully typed name means, or null while it is still unclear. */
export function exactCountry(labels: readonly string[], typed: string): string | null {
  const q = placeKey(typed);
  if (!q) return null;
  const alias = countryAlias(q);
  const names = (label: string) => [placeKey(bare(label)), placeKey(englishOnly(bare(label)))];
  return labels.find((label) => names(label).includes(q)) ?? (alias ? (labels.find((label) => names(label).includes(alias)) ?? null) : null);
}
