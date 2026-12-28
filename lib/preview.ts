import { API_URL, apiFetch } from "./api.ts";
import { isLightServer } from "./ready.ts";
// Quick preview pictures: a small, low-detail picture shown within seconds while the Full HD
// (1920 px) result is still being made. It is never saved to Reports and never a size choice.

export const PREVIEW_SIZE = 512;
export const PREVIEW_NOTE = "Preview – full HD picture loading…";

/** The request body for a preview: same place and dates, small size, marked as a preview. */
export function previewBody<T extends object>(body: T): T & { width: number; height: number; preview: true; native: false } {
  return { ...body, width: PREVIEW_SIZE, height: PREVIEW_SIZE, preview: true, native: false };
}

/** Fetch a preview picture; null when it fails (the full result still comes, so no error is shown). */
export async function fetchPreview(endpoint: string, body: object, signal: AbortSignal): Promise<string | null> {
  if (isLightServer()) return null; // a saved result shows at once: no quick picture is needed
  try {
    const response = await apiFetch(`${API_URL}${endpoint}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(previewBody(body)),
      signal: AbortSignal.any([signal, AbortSignal.timeout(90_000)]),
    });
    if (!response.ok || signal.aborted) return null;
    const blob = await response.blob();
    return signal.aborted ? null : URL.createObjectURL(blob);
  } catch {
    return null;
  }
}
