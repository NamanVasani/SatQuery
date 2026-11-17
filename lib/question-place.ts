export function namedPlaces(question: string, labels: string[]): string[] {
  const text = question.normalize("NFKC").toLocaleLowerCase();
  return labels.filter(label => {
    const name = label.split(",")[0].normalize("NFKC").toLocaleLowerCase();
    const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return new RegExp(`(?:^|[^\\p{L}\\p{N}])${escaped}(?=$|[^\\p{L}\\p{N}])`, "u").test(text);
  });
}
