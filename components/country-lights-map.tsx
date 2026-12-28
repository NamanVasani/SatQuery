"use client";
// Whole-country night-lights map: only the chosen country is drawn. No base map tiles, so nothing
// outside the border shows, at any zoom. The picture from the API is already transparent outside
// the country; the map uses a plain longitude/latitude grid (EPSG:4326) so the picture and the
// border line up exactly.
import "leaflet/dist/leaflet.css";
import L from "leaflet";
import { useEffect } from "react";
import { GeoJSON, ImageOverlay, MapContainer, useMap } from "react-leaflet";
import MapSettle from "@/components/map-settle";
import type { CountryGeometry } from "@/lib/country-shape";
import type { GeoJsonObject } from "geojson";

type Box = [number, number, number, number];

function FitCountry({ box }: { box: Box }) {
  const map = useMap();
  const [west, south, east, north] = box;
  useEffect(() => {
    const bounds = L.latLngBounds([south, west], [north, east]);
    map.setMinZoom(-4);
    // Small countries (Singapore, Bahrain…) need more zoom than large ones to fill the box, so the
    // zoom-in limit follows the country's own fitted zoom instead of one fixed number.
    map.setMaxZoom(18);
    const fitZoom = map.getBoundsZoom(bounds, false, L.point(24, 24));
    map.setMaxZoom(Math.max(9, fitZoom + 4));
    map.fitBounds(bounds, { padding: [12, 12] });
    // Zooming out never goes past the whole country; panning stays near it.
    map.setMinZoom(map.getZoom());
    map.setMaxBounds(bounds.pad(0.15));
  }, [map, west, south, east, north]);
  return null;
}

export default function CountryLightsMap({
  geometry,
  box,
  png,
  label,
}: {
  geometry: CountryGeometry;
  box: Box;
  png?: string | null;
  label: string;
}) {
  const [west, south, east, north] = box;
  const shape = geometry as unknown as GeoJsonObject;
  return (
    <MapContainer
      className="night-map-canvas country-lights-map"
      crs={L.CRS.EPSG4326}
      bounds={[[south, west], [north, east]]}
      zoomSnap={0.25}
      maxZoom={18}
      maxBoundsViscosity={1}
      scrollWheelZoom
      attributionControl={false}
      aria-label={label}
    >
      <MapSettle />
      <FitCountry box={box} />
      {/* Country shape (shown at once when a country is chosen; removed once the night picture arrives so it cannot cover it). */}
      {!png && <GeoJSON
        key={`fill-${west},${south}`}
        data={shape}
        style={{ color: "transparent", weight: 0, fillColor: "#05081a", fillOpacity: 1 }}
        interactive={false}
      />}
      {png && <ImageOverlay key={png.slice(-32)} url={`data:image/png;base64,${png}`} bounds={[[south, west], [north, east]]} />}
      <GeoJSON
        key={`line-${west},${south}`}
        data={shape}
        style={{ color: "#38bdf8", weight: 1.5, fill: false }}
        interactive={false}
      />
    </MapContainer>
  );
}
