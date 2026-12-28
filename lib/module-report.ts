// Pure helpers for saving single-page module results to Reports (no browser APIs).
import type { ReportInput } from "./reports.ts";

/** Turn a module picture (raw base64, data URL or link) into a data URL source. */
export function pictureSource(value: string): string {
  if (value.startsWith("/9j/")) return `data:image/jpeg;base64,${value}`; // a JPEG in base64, not a link
  if (/^(data:|https?:|blob:|\/)/.test(value)) return value;
  return `data:image/png;base64,${value}`;
}

export type ModuleReport = Pick<ReportInput, "module" | "question" | "area" | "answer"> &
  Partial<Pick<ReportInput, "details" | "limitations" | "credits" | "charts" | "data">> & {
    /** Picture name -> raw base64, data URL or link. */
    images?: Record<string, string | undefined | null>;
  };

/** Make a picture name the server accepts (ASCII letters, numbers, simple punctuation, max 60). */
export function safeImageName(name: string, index: number): string {
  const cleaned = name
    .replace(/[^A-Za-z0-9 _().,:'-]/g, " ")
    .replace(/\(\s*\)/g, " ")
    .replace(/\s+/g, " ")
    .replace(/\s+([,.:)])/g, "$1")
    .trim()
    .slice(0, 60)
    .trim();
  return cleaned || `Picture ${index + 1}`;
}

/** Build the saved-report body for one of the single-page modules (Farm health, Flood check, ...). */
export async function buildModuleReport(input: ModuleReport, picture: (source: string) => Promise<string>): Promise<ReportInput> {
  const images: Record<string, string> = {};
  let index = 0;
  for (const [name, source] of Object.entries(input.images ?? {})) {
    if (!source) continue;
    let key = safeImageName(name, index);
    while (key in images) key = `${key.slice(0, 56)} ${++index}`;
    index += 1;
    try {
      images[key] = await picture(source);
    } catch {
      // A picture that cannot be read is left out; the text is still saved.
    }
  }
  return {
    kind: "simple",
    charts: [],
    data: {},
    ...input,
    // Keep within the server's limits so a long note list never stops the save.
    module: input.module.slice(0, 80),
    question: input.question.slice(0, 500),
    area: input.area.slice(0, 300),
    answer: input.answer.slice(0, 4000),
    details: (input.details ?? []).slice(0, 12),
    limitations: (input.limitations ?? []).slice(0, 16),
    credits: (input.credits ?? []).filter(Boolean).slice(0, 8),
    images: Object.fromEntries(Object.entries(images).slice(0, 12)),
  };
}

/** Saved-report area text: the searched name is only added when the description does not already name that place. */
export function reportArea(named: string, description: string, size: string): string {
  const head = named.split(",")[0].trim();
  const repeated = !named || description.includes(named) || (head.length > 0 && description.includes(head));
  return `${repeated ? "" : `${named} — `}${description} (${size})`;
}
