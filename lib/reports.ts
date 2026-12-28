// Saved analyses ("Reports"). Signed-in users keep them on the SatQuery server,
// one list per account. In demo mode they live only in this browser tab.
import { API_URL, apiError, apiFetch } from "@/lib/api";
import { pictureSource } from "@/lib/module-report";

export type ReportChart = { title: string; unit: string; bars: Array<{ label: string; value: number }> };
export type ReportInput = {
  kind: "workspace" | "simple";
  module: string;
  question: string;
  area: string;
  answer: string;
  details: string[];
  limitations: string[];
  credits: string[];
  charts: ReportChart[];
  /** Picture name -> PNG/JPEG data URL. */
  images: Record<string, string>;
  data: Record<string, unknown>;
};
export type SavedReport = ReportInput & { id: string; created_at: string };
export type ReportSummary = Pick<SavedReport, "id" | "created_at" | "module" | "question" | "area" | "answer" | "charts"> & {
  images: string[];
};

let demoMode = false;
const memory = new Map<string, SavedReport>();
export function setDemoReports(value: boolean) {
  demoMode = value;
}
export const reportsAreLocal = () => demoMode;

export function newReportId() {
  const random = Array.from(crypto.getRandomValues(new Uint8Array(6)), (b) => b.toString(16).padStart(2, "0")).join("");
  return `r-${Date.now().toString(36)}-${random}`;
}

async function ok(response: Response, fallback: string) {
  if (response.ok) return response;
  throw new Error(apiError(await response.json().catch(() => null), fallback));
}

/** Some hosts refuse a request over 4.5 MB (Vercel), so big pictures go in several requests; the server adds them up. */
const PART_SIZE = 4_000_000;
export function imageParts(images: Record<string, string>): Record<string, string>[] {
  const parts: Record<string, string>[] = [{}];
  let size = 0;
  for (const [name, url] of Object.entries(images)) {
    if (size && size + url.length > PART_SIZE) {
      parts.push({});
      size = 0;
    }
    parts[parts.length - 1][name] = url;
    size += url.length;
  }
  return parts;
}

/** One picture that is too big for such a request on its own: the same size in pixels, saved as a high-quality JPEG. */
async function fits(url: string): Promise<string> {
  if (url.length <= PART_SIZE || !url.startsWith("data:")) return url;
  const picture = await createImageBitmap(await (await fetch(url)).blob());
  const canvas = document.createElement("canvas");
  canvas.width = picture.width;
  canvas.height = picture.height;
  const draw = canvas.getContext("2d");
  if (!draw) return url;
  draw.fillStyle = "#fff"; // a JPEG has no see-through parts
  draw.fillRect(0, 0, canvas.width, canvas.height);
  draw.drawImage(picture, 0, 0);
  let smaller = url;
  for (const quality of [0.95, 0.9, 0.8]) {
    smaller = canvas.toDataURL("image/jpeg", quality);
    if (smaller.length <= PART_SIZE) break;
  }
  return smaller;
}

export async function saveReport(id: string, input: ReportInput) {
  if (demoMode) {
    memory.set(id, { ...input, id, created_at: memory.get(id)?.created_at ?? new Date().toISOString() });
    return;
  }
  const pictures: Record<string, string> = {};
  for (const [name, url] of Object.entries(input.images))
    pictures[name] = process.env.NEXT_PUBLIC_ONE_REQUEST_REPORT === "1" ? await fits(url) : url;
  for (const images of imageParts(pictures))
    await ok(
      await apiFetch(`${API_URL}/api/reports/${id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...input, images }),
      }),
      "This result could not be saved to Reports.",
    );
}

export async function listReports(): Promise<ReportSummary[]> {
  if (demoMode)
    return [...memory.values()]
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .map((report) => ({ ...report, images: Object.keys(report.images) }));
  const response = await ok(await apiFetch(`${API_URL}/api/reports`), "Your reports could not be loaded.");
  return (await response.json()) as ReportSummary[];
}

export async function getReport(id: string): Promise<SavedReport> {
  if (demoMode) {
    const report = memory.get(id);
    if (!report) throw new Error("Report not found");
    return report;
  }
  const response = await ok(await apiFetch(`${API_URL}/api/reports/${id}`), "This report could not be opened.");
  return (await response.json()) as SavedReport;
}

export async function deleteReport(id: string) {
  if (demoMode) {
    memory.delete(id);
    return;
  }
  await ok(await apiFetch(`${API_URL}/api/reports/${id}`, { method: "DELETE" }), "This report could not be deleted.");
}

/**
 * Load a saved picture for a thumbnail. Uses the same signed-in fetch as every
 * other API call (a plain <img src> to the API is a cookie-less, no-CORS request
 * that the browser refused to show). Returns a blob: or data: URL.
 */
export async function loadThumbnail(id: string, name: string): Promise<string> {
  if (demoMode) return memory.get(id)?.images[name] ?? "";
  const response = await ok(
    await apiFetch(`${API_URL}/api/reports/${id}/images/${encodeURIComponent(name)}`),
    "Picture unavailable",
  );
  return URL.createObjectURL(await response.blob());
}

function fileName(report: Pick<SavedReport, "module" | "created_at">) {
  const slug = report.module.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  return `satquery-${slug || "report"}-${report.created_at.slice(0, 10)}.pdf`;
}

export async function downloadReportPdf(id: string) {
  let response: Response;
  let name = "satquery-report.pdf";
  if (demoMode) {
    const report = memory.get(id);
    if (!report) throw new Error("Report not found");
    const { id: _id, created_at, ...body } = report;
    void _id;
    name = fileName(report);
    response = await apiFetch(`${API_URL}/api/reports/pdf`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Report-Date": created_at },
      body: JSON.stringify(body),
    });
  } else {
    response = await apiFetch(`${API_URL}/api/reports/${id}/pdf`);
    const match = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "");
    if (match) name = match[1];
  }
  await ok(response, "The PDF could not be made. Try again.");
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Turn a blob: or data: picture URL into a data URL that can be saved. */
export async function toDataUrl(source: string): Promise<string> {
  if (source.startsWith("data:image/")) return source;
  return blobToDataUrl(await (await fetch(source)).blob());
}

export function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => (typeof reader.result === "string" ? resolve(reader.result) : reject(new Error("Could not read an image")));
    reader.onerror = () => reject(new Error("Could not read an image"));
    reader.readAsDataURL(blob);
  });
}

export const NATURAL_EARTH = "Place names and borders: Natural Earth (public domain). Local-script place names: GeoNames (geonames.org), CC BY 4.0.";
export const COPERNICUS = (sensor: "Sentinel-1" | "Sentinel-2", years: string, via?: string) =>
  `Contains modified Copernicus ${sensor} data${years ? ` (${years})` : ""}, via ${via && !via.startsWith("Copernicus") ? `the backup provider ${via}` : "the Copernicus Data Space Ecosystem"}.`;
export const OSM = "Map history: © OpenStreetMap contributors (ODbL).";

/** Redraw a picture as a Full HD 1920x1920 PNG (fitted, not stretched) so every saved report picture has the same size. */
export async function fullHdPicture(source: string): Promise<string> {
  const data = await toDataUrl(pictureSource(source));
  if (typeof document === "undefined") return data;
  const image = new Image();
  image.src = data;
  await image.decode();
  if (image.naturalWidth === 1920 && image.naturalHeight === 1920) return data;
  const canvas = document.createElement("canvas");
  canvas.width = 1920;
  canvas.height = 1920;
  const context = canvas.getContext("2d");
  if (!context) return data;
  // Fit the whole picture inside the square (no stretching), on a white background.
  const scale = Math.min(1920 / image.naturalWidth, 1920 / image.naturalHeight);
  const width = Math.round(image.naturalWidth * scale);
  const height = Math.round(image.naturalHeight * scale);
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, 1920, 1920);
  context.imageSmoothingQuality = "high";
  context.drawImage(image, Math.round((1920 - width) / 2), Math.round((1920 - height) / 2), width, height);
  return canvas.toDataURL("image/png");
}
