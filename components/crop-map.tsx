"use client";
import { CircleMarker, MapContainer, TileLayer, useMapEvents } from "react-leaflet";
import "leaflet/dist/leaflet.css";

function ClickPicker({ onPick }: { onPick: (lat: number, lon: number) => void }) {
  useMapEvents({ click: (event) => onPick(event.latlng.lat, event.latlng.lng) });
  return null;
}

export default function CropMap({
  lat,
  lon,
  onPick,
}: {
  lat: number | null;
  lon: number | null;
  onPick: (lat: number, lon: number) => void;
}) {
  return (
    <MapContainer center={[25.5, 82.5]} zoom={5} className="crop-map" scrollWheelZoom>
      <TileLayer
        url="https://tile.openstreetmap.de/{z}/{x}/{y}.png"
        maxZoom={19}
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>, labels in English and local script by <a href="https://www.openstreetmap.de">openstreetmap.de</a>'
      />
      <ClickPicker onPick={onPick} />
      {lat !== null && lon !== null && (
        <CircleMarker center={[lat, lon]} radius={9} pathOptions={{ color: "#d9480f", weight: 3 }} />
      )}
    </MapContainer>
  );
}
