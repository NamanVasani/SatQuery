"use client";
import { ImageOverlay, MapContainer, Rectangle, TileLayer, useMap, useMapEvents } from "react-leaflet";
import type { LatLngBoundsExpression } from "leaflet";
import { useEffect } from "react";
import "leaflet/dist/leaflet.css";

type Box = [number, number, number, number];
const toBounds = (b: Box): LatLngBoundsExpression => [
  [b[1], b[0]],
  [b[3], b[2]],
];

function ClickToPick({ onPick }: { onPick: (lon: number, lat: number) => void }) {
  useMapEvents({ click: (event) => onPick(event.latlng.lng, event.latlng.lat) });
  return null;
}

function FitTo({ box }: { box: Box }) {
  const map = useMap();
  const [w, s, e, n] = box;
  useEffect(() => {
    map.fitBounds(toBounds([w, s, e, n]), { padding: [24, 24] });
  }, [map, w, s, e, n]);
  return null;
}

export default function FloodRiskMap({
  region,
  area,
  overlay,
  onPick,
}: {
  region: Box | null;
  area: Box | null;
  overlay: { url: string; bounds: Box } | null;
  onPick: (lon: number, lat: number) => void;
}) {
  return (
    // Nothing chosen yet: the whole Earth, no box drawn.
    <MapContainer className="flood-map" center={region ? [(region[1] + region[3]) / 2, (region[0] + region[2]) / 2] : [20, 0]} zoom={region ? 7 : 2} scrollWheelZoom>
      <TileLayer
        url="https://tile.openstreetmap.de/{z}/{x}/{y}.png"
        className="sq-street-tiles"
        maxZoom={18}
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>, labels in English and local script by <a href="https://www.openstreetmap.de">openstreetmap.de</a>'
      />
      {area ? (
        <FitTo box={[area[0] - (area[2] - area[0]), area[1] - (area[3] - area[1]), area[2] + (area[2] - area[0]), area[3] + (area[3] - area[1])]} />
      ) : (
        region && <FitTo box={region} />
      )}
      {region && <Rectangle bounds={toBounds(region)} pathOptions={{ color: "#475569", weight: 1, dashArray: "6 6", fill: false }} />}
      {overlay && <ImageOverlay url={overlay.url} bounds={toBounds(overlay.bounds)} className="flood-overlay" />}
      {area && <Rectangle bounds={toBounds(area)} pathOptions={{ color: "#1d4ed8", weight: 3, fill: false }} />}
      <ClickToPick onPick={onPick} />
    </MapContainer>
  );
}
