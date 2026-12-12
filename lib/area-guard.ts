/** Shows the top "select an area first" pop-up and scrolls to the map. */
export const AREA_PROMPT_EVENT = "satquery:need-area";

export function askForArea(message?: string) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(AREA_PROMPT_EVENT, { detail: message ?? "" }));
  const map = document.querySelector(".map-row-map, .leaflet-container");
  map?.scrollIntoView({ behavior: "smooth", block: "center" });
}
