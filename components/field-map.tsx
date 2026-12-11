"use client";

import { useEffect, useState } from "react";
import { ImageOverlay, MapContainer, Rectangle, TileLayer, CircleMarker, useMap, useMapEvents } from "react-leaflet";
import "leaflet/dist/leaflet.css";

export type FieldBox = [number, number, number, number];

function Fit({ box }: { box: FieldBox | null }) {
  const map = useMap();
  const key = box?.join(",") ?? "";
  useEffect(() => {
    if (!key) return;
    const [w, so, e, n] = key.split(",").map(Number);
    map.fitBounds(
      [
        [so, w],
        [n, e],
      ],
      { padding: [24, 24], maxZoom: 17 },
    );
  }, [key, map]);
  return null;
}

/** Two taps (one corner, then the opposite corner) mark a box; works with a mouse or a finger. */
function TwoTap({ enabled, onBox }: { enabled: boolean; onBox: (box: FieldBox) => void }) {
  const [first, setFirst] = useState<[number, number] | null>(null);
  useMapEvents({
    click(event) {
      if (!enabled) return;
      const point: [number, number] = [event.latlng.lng, event.latlng.lat];
      if (!first) {
        setFirst(point);
        return;
      }
      setFirst(null);
      onBox([
        Math.min(first[0], point[0]),
        Math.min(first[1], point[1]),
        Math.max(first[0], point[0]),
        Math.max(first[1], point[1]),
      ]);
    },
  });
  return first ? <CircleMarker center={[first[1], first[0]]} radius={7} pathOptions={{ color: "#246bfe" }} /> : null;
}

export default function FieldMap({
  box,
  start,
  drawing,
  onBox,
  overlay,
  satellite = true,
}: {
  box: FieldBox | null;
  start: FieldBox;
  drawing: boolean;
  onBox: (box: FieldBox) => void;
  overlay?: { png: string; bbox: FieldBox } | null;
  satellite?: boolean;
}) {
  return (
    <MapContainer
      bounds={[
        [start[1], start[0]],
        [start[3], start[2]],
      ]}
      maxZoom={18}
      className="leaflet-root field-map"
      style={{ cursor: drawing ? "crosshair" : undefined }}
    >
      {satellite ? (
        <TileLayer
          url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
          maxZoom={18}
          attribution="Imagery &copy; Esri, Maxar, Earthstar Geographics"
        />
      ) : (
        <TileLayer
          url="https://tile.openstreetmap.de/{z}/{x}/{y}.png"
          maxZoom={19}
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>, labels in English and local script by <a href="https://www.openstreetmap.de">openstreetmap.de</a>'
        />
      )}
      {overlay && (
        <ImageOverlay
          url={`data:image/png;base64,${overlay.png}`}
          bounds={[
            [overlay.bbox[1], overlay.bbox[0]],
            [overlay.bbox[3], overlay.bbox[2]],
          ]}
          opacity={0.85}
          className="pixelated-overlay"
        />
      )}
      {box && (
        <Rectangle
          bounds={[
            [box[1], box[0]],
            [box[3], box[2]],
          ]}
          interactive={false}
          pathOptions={{ color: "#facc15", weight: 2, fillOpacity: 0 }}
        />
      )}
      <Fit box={box} />
      <TwoTap enabled={drawing} onBox={onBox} />
    </MapContainer>
  );
}
