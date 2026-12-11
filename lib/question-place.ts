import { englishOnly, isLatin } from "./local-names.ts";

export function namedPlaces(question: string, labels: string[]): string[] {
  const text = question.normalize("NFKC").toLocaleLowerCase();
  return labels.filter(label => {
    // "Ahmedabad (અમદાવાદ), India": both the English and the local name count as a mention.
    const first = label.split(",")[0];
    const local = /\(([^()]*)\)\s*$/.exec(first)?.[1] ?? "";
    const localName = local && !isLatin(local) ? local : "";
    return [englishOnly(first), localName].filter(Boolean).some(part => {
      const name = part.normalize("NFKC").toLocaleLowerCase();
      const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      return new RegExp(`(?:^|[^\\p{L}\\p{N}\\p{M}])${escaped}(?=$|[^\\p{L}\\p{N}\\p{M}])`, "u").test(text);
    });
  });
}
