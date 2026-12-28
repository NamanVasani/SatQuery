"use client";
import { useEffect, useMemo } from "react";
import { CircleMarker, GeoJSON, MapContainer, TileLayer, Tooltip, useMap } from "react-leaflet";
import MapSettle from "@/components/map-settle";
import type { Feature, FeatureCollection, Geometry } from "geojson";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

export type AtlasRegion = {
  id: number;
  name: string;
  state?: string;
  lat: number;
  lon: number;
  area_ha: number;
  status: "grown" | "suitable" | "little";
  suitable_share: number | null;
};

export const ATLAS_COLORS = { grown: "#1b7a34", suitable: "#f08c00", little: "#ffffff" } as const;

function FitBounds({ data }: { data: FeatureCollection | null }) {
  const map = useMap();
  useEffect(() => {
    if (!data || data.features.length === 0) return;
    const bounds = L.geoJSON(data).getBounds();
    if (!bounds.isValid()) return;
    // The map can mount before its box has its final size (then Leaflet fits to a 0-pixel box and shows
    // the whole world): measure again and fit once the box is laid out, and again if it is resized.
    const fit = () => {
      map.invalidateSize();
      if (map.getSize().x > 0) {
        map.fitBounds(bounds, { padding: [10, 10], animate: false });
        // Show the map only once it is fitted to the country (no world view flash first).
        map.getContainer().classList.add("atlas-fitted");
      }
    };
    fit();
    const timer = window.setTimeout(fit, 250);
    const box = map.getContainer();
    let lastWidth = box.clientWidth;
    const watch = new ResizeObserver(() => {
      if (box.clientWidth === lastWidth) return;
      lastWidth = box.clientWidth;
      fit();
    });
    watch.observe(box);
    return () => {
      window.clearTimeout(timer);
      watch.disconnect();
    };
  }, [data, map]);
  return null;
}

export default function CropAtlasMap({
  shapes,
  regions,
  outline,
  cropLabel,
  numberLocale = "en-IN",
}: {
  shapes: { id: number; g: Geometry }[] | null;
  regions: AtlasRegion[];
  outline: { id: number; g: Geometry }[] | null;
  cropLabel: string;
  numberLocale?: string;
}) {
  const byId = useMemo(() => new Map(regions.map((r) => [r.id, r])), [regions]);
  const data = useMemo<FeatureCollection | null>(
    () =>
      shapes
        ? {
            type: "FeatureCollection",
            features: shapes.map((s) => ({ type: "Feature", id: s.id, properties: { id: s.id }, geometry: s.g })),
          }
        : null,
    [shapes],
  );
  const outlineData = useMemo<FeatureCollection | null>(
    () =>
      outline
        ? {
            type: "FeatureCollection",
            features: outline.map((s) => ({ type: "Feature", properties: {}, geometry: s.g })),
          }
        : null,
    [outline],
  );
  const maxArea = Math.max(1, ...regions.map((r) => r.area_ha));
  const grown = regions.filter((r) => r.status === "grown");
  // Remount the layer whenever the regions change so styles refresh.
  const key = `${regions.length}-${regions[0]?.id ?? 0}-${cropLabel}`;

  return (
    <MapContainer center={[22, 80]} zoom={4} zoomSnap={0.25} className="atlas-map" scrollWheelZoom>
      <MapSettle />
      <TileLayer
        // Country-scale map: Esri's street map labels countries and cities in English. The
        // openstreetmap.de style used elsewhere shows German names at this zoom (Kolumbien, Brasilien).
        url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}"
        className="sq-street-tiles"
        maxZoom={12}
        attribution="Map &copy; Esri, HERE, Garmin, &copy; OpenStreetMap contributors"
      />
      {data && (
        <GeoJSON
          key={key}
          data={data}
          style={(feature?: Feature) => {
            const r = byId.get(Number(feature?.properties?.id));
            const status = r?.status ?? "little";
            return {
              color: "#3b4a5e",
              weight: 0.6,
              fillColor: ATLAS_COLORS[status],
              fillOpacity: status === "little" ? 0.15 : status === "grown" ? 0.8 : 0.65,
            };
          }}
          onEachFeature={(feature, layer) => {
            const r = byId.get(Number(feature.properties?.id));
            if (!r) return;
            const what =
              r.status === "grown"
                ? `Grown now: ${Math.round(r.area_ha).toLocaleString(numberLocale)} ha`
                : r.status === "suitable"
                  ? `Suitable, little grown (${Math.round((r.suitable_share ?? 0) * 100)}% of land suitable)`
                  : `Little or none (${Math.round(r.area_ha).toLocaleString(numberLocale)} ha)`;
            // Build the tooltip from text nodes: region names never become markup.
            const tip = document.createElement("span");
            const name = document.createElement("b");
            name.textContent = r.name;
            tip.appendChild(name);
            if (r.state) tip.appendChild(document.createTextNode(`, ${r.state}`));
            tip.appendChild(document.createElement("br"));
            tip.appendChild(document.createTextNode(what));
            layer.bindTooltip(tip, { sticky: true });
          }}
        />
      )}
      {outlineData && (
        <GeoJSON key={`o-${outline?.length}`} data={outlineData} style={{ color: "#111827", weight: 1.6, fill: false }} interactive={false} />
      )}
      {grown.slice(0, 25).map((r) => (
        <CircleMarker
          key={`c-${r.id}`}
          center={[r.lat, r.lon]}
          radius={3 + 9 * Math.sqrt(r.area_ha / maxArea)}
          pathOptions={{ color: "#0b3d1a", weight: 1.5, fillColor: "#2f9e44", fillOpacity: 0.6 }}
        >
          <Tooltip>
            {r.name}: {Math.round(r.area_ha).toLocaleString(numberLocale)} ha of {cropLabel}
          </Tooltip>
        </CircleMarker>
      ))}
      <FitBounds data={outlineData ?? data} />
    </MapContainer>
  );
}
