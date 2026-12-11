"use client";
// Real night-lights map: NASA's free Black Marble picture (GIBS tiles, no key needed) under the
// chosen area, with the area drawn as a box. With a NASA token the measured brightness picture
// for the chosen year is laid on top at its exact place.
import "leaflet/dist/leaflet.css";
import { useEffect } from "react";
import { ImageOverlay, MapContainer, Rectangle, TileLayer, useMap } from "react-leaflet";

export type FreeMap = { template: string; years: number[]; max_native_zoom: number; credit: string };

type Props = {
  bbox: [number, number, number, number];
  freeMap: FreeMap;
  year: number;
  overlay?: { png: string; opacity: number } | null;
  label: string;
};

function Fit({ bbox }: { bbox: [number, number, number, number] }) {
  const map = useMap();
  const [west, south, east, north] = bbox;
  useEffect(() => {
    map.fitBounds([[south, west], [north, east]], { padding: [16, 16] });
  }, [map, west, south, east, north]);
  return null;
}

export default function NightLightsMap({ bbox, freeMap, year, overlay, label }: Props) {
  const [west, south, east, north] = bbox;
  const url = freeMap.template.replace("{year}", String(year));
  return (
    <MapContainer
      className="night-map-canvas"
      bounds={[[south, west], [north, east]]}
      maxZoom={freeMap.max_native_zoom + 4}
      scrollWheelZoom
      attributionControl
      aria-label={label}
    >
      <Fit bbox={bbox} />
      <TileLayer key={url} url={url} maxNativeZoom={freeMap.max_native_zoom} attribution={freeMap.credit} />
      <TileLayer
        url="https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"
        attribution="Place names © Esri"
        opacity={0.85}
      />
      {overlay && (
        <ImageOverlay url={`data:image/png;base64,${overlay.png}`} bounds={[[south, west], [north, east]]} opacity={overlay.opacity} />
      )}
      <Rectangle bounds={[[south, west], [north, east]]} pathOptions={{ color: "#38bdf8", weight: 3, fill: false, dashArray: "8 6" }} />
    </MapContainer>
  );
}
