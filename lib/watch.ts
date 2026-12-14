// "Watch my places" and in-app alerts: thin client for /api/watch/*.
import { API_URL, apiError, apiFetch } from "@/lib/api";

export type WatchQuestion = { id: string; label: string; unit: string };
export type WatchedPlace = {
  id: number;
  name: string;
  bbox: [number, number, number, number];
  questions: string[];
  created_at: string;
  last_checked_at: string | null;
  last_scene_date: string | null;
  last_values: Record<string, number>;
  state: string;
  message: string;
};
export type WatchListing = {
  places: WatchedPlace[];
  max_places: number;
  max_box_degrees: number;
  questions: WatchQuestion[];
  pause: { paused: boolean; until: string | null; reason: string };
  daily_cap: number;
  spent_today: number;
  /** E-mail copies of alerts: available = the server has an e-mail account set up. */
  email: { available: boolean; on: boolean };
};
export type WatchAlert = {
  id: number;
  place_id: number;
  place_name: string;
  created_at: string;
  /** "baseline" | "rise" | "drop" */
  kind: string;
  title: string;
  message: string;
  scene_date: string;
  read: boolean;
};
export const ALERTS_CHANGED = "satquery:alerts-changed";

async function call<T>(path: string, init: RequestInit = {}, fallback = "Watched places are unavailable right now."): Promise<T> {
  const response = await apiFetch(`${API_URL}${path}`, {
    ...init,
    headers: init.body ? { "Content-Type": "application/json" } : undefined,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new Error(apiError(payload, fallback));
  return payload as T;
}

export const listPlaces = () => call<WatchListing>("/api/watch/places");
export const addPlace = (body: { name: string; bbox: number[]; questions: string[] }) =>
  call<WatchedPlace>("/api/watch/places", { method: "POST", body: JSON.stringify(body) }, "This place could not be saved.");
export const updatePlace = (id: number, body: { name?: string; questions?: string[] }) =>
  call<WatchedPlace>(`/api/watch/places/${id}`, { method: "PUT", body: JSON.stringify(body) }, "This place could not be changed.");
export const deletePlace = (id: number) =>
  call<{ deleted: number }>(`/api/watch/places/${id}`, { method: "DELETE" }, "This place could not be removed.");
export const checkNow = (id: number) =>
  call<{ state: string; message: string; processed: number; checks_left_today: number; place: WatchedPlace }>(
    `/api/watch/places/${id}/check`,
    { method: "POST" },
    "This place could not be checked.",
  );
export const setEmailAlerts = (on: boolean) =>
  call<{ available: boolean; on: boolean }>("/api/watch/email", { method: "POST", body: JSON.stringify({ on }) }, "Your e-mail choice could not be saved.");
export const listAlerts = () => call<{ unread: number; alerts: WatchAlert[] }>("/api/watch/alerts");
export const markAlertsRead = (ids?: number[]) =>
  call<{ unread: number; alerts: WatchAlert[] }>("/api/watch/alerts/read", {
    method: "POST",
    body: JSON.stringify(ids ? { ids } : {}),
  });
