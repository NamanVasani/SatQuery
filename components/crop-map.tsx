"use client";
import { useEffect, useRef } from "react";
import { CircleMarker, MapContainer, TileLayer, useMap, useMapEvents } from "react-leaflet";
import MapSettle from "@/components/map-settle";
import "leaflet/dist/leaflet.css";

function ClickPicker({ onPick }: { onPick: (lat: number, lon: number) => void }) {
  useMapEvents({
    click: (event) => {
      onPick(event.latlng.lat, event.latlng.lng);
    },
  });
  return null;
}

/** Typed (or example) coordinates move the map to the point, zooming in to field level. */
function FollowPoint({ lat, lon, clicked }: { lat: number | null; lon: number | null; clicked: { current: [number, number] | null } }) {
  const map = useMap();
  useEffect(() => {
    // A map click already shows its point: do not jump the map around.
    if (clicked.current && clicked.current[0] === lat && clicked.current[1] === lon) return;
    if (lat === null || lon === null || !Number.isFinite(lat) || !Number.isFinite(lon)) return;
    if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return;
    const timer = window.setTimeout(() => {
      map.setView([lat, lon], Math.max(map.getZoom(), 14));
    }, 400);
    return () => window.clearTimeout(timer);
  }, [lat, lon, map, clicked]);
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
  const clicked = useRef<[number, number] | null>(null);
  const picked = (a: number, b: number) => {
    clicked.current = [Number(a.toFixed(5)), Number(b.toFixed(5))];
    onPick(a, b);
  };
  return (
    <MapContainer center={[25.5, 82.5]} zoom={5} className="crop-map" scrollWheelZoom>
      <MapSettle />
      <TileLayer
        url="https://tile.openstreetmap.de/{z}/{x}/{y}.png"
        className="sq-street-tiles"
        maxZoom={19}
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>, map style by <a href="https://www.openstreetmap.de">openstreetmap.de</a>'
      />
      <ClickPicker onPick={picked} />
      <FollowPoint lat={lat} lon={lon} clicked={clicked} />
      {lat !== null && lon !== null && (
        <CircleMarker center={[lat, lon]} radius={9} pathOptions={{ color: "#d9480f", weight: 3 }} />
      )}
    </MapContainer>
  );
}
