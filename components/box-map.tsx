"use client";
// Map of coloured boxes (one per place) used by Ask the Earth and Monsoon floods.
import { MapContainer, Rectangle, TileLayer, Tooltip } from "react-leaflet";
import MapSettle from "@/components/map-settle";
import type { LatLngBoundsExpression } from "leaflet";
import "leaflet/dist/leaflet.css";

export type MapBox = { id: string; bbox: number[]; color: string; label: string; detail: string };

export default function BoxMap({ boxes, bounds }: { boxes: MapBox[]; bounds: LatLngBoundsExpression }) {
  return (
    <MapContainer bounds={bounds} scrollWheelZoom={false} className="box-map" attributionControl>
      <MapSettle />
      <TileLayer
        url="https://tile.openstreetmap.de/{z}/{x}/{y}.png"
        className="sq-street-tiles"
        maxZoom={12}
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>, map style by <a href="https://www.openstreetmap.de">openstreetmap.de</a>'
      />
      {boxes.map((box) => (
        <Rectangle
          key={box.id}
          bounds={[
            [box.bbox[1], box.bbox[0]],
            [box.bbox[3], box.bbox[2]],
          ]}
          pathOptions={{ color: "#1f2937", weight: 2, fillColor: box.color, fillOpacity: 0.75 }}
        >
          <Tooltip sticky>
            <b>{box.label}</b>
            <br />
            {box.detail}
          </Tooltip>
        </Rectangle>
      ))}
    </MapContainer>
  );
}
