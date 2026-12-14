"use client";

import { useEffect, useState } from "react";
import { ImageOverlay, MapContainer, Polygon, Rectangle, TileLayer, CircleMarker, useMap, useMapEvents } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { borderRings, maskRings, pointInCountry, type CountryGeometry } from "@/lib/country-shape";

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

/** Fit the whole country (or the chosen state) and do not zoom out past the country. */
function CountryView({ bounds, view }: { bounds: FieldBox; view: FieldBox | null }) {
  const map = useMap();
  const key = bounds.join(",");
  const viewKey = view?.join(",") ?? "";
  useEffect(() => {
    const [w, so, e, n] = key.split(",").map(Number);
    map.setMinZoom(Math.max(0, map.getBoundsZoom([[so, w], [n, e]]) - 1));
  }, [key, map]);
  useEffect(() => {
    const [w, so, e, n] = (viewKey || key).split(",").map(Number);
    map.fitBounds(
      [
        [so, w],
        [n, e],
      ],
      { padding: [12, 12] },
    );
  }, [viewKey, key, map]);
  return null;
}

/** One click (inside the country) puts a box of the chosen size around that point. */
function ClickToPlace({
  enabled,
  country,
  onPoint,
  onOutside,
}: {
  enabled: boolean;
  country: CountryGeometry | null;
  onPoint: (lon: number, lat: number) => void;
  onOutside: () => void;
}) {
  useMapEvents({
    click(event) {
      if (!enabled) return;
      const lon = event.latlng.lng;
      const lat = event.latlng.lat;
      if (country && !pointInCountry(lon, lat, country)) {
        onOutside();
        return;
      }
      onPoint(lon, lat);
    },
  });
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
  country = null,
  countryBounds = null,
  view = null,
  onPoint,
  onOutside,
  fitToBox = false,
}: {
  box: FieldBox | null;
  start: FieldBox;
  drawing: boolean;
  onBox: (box: FieldBox) => void;
  overlay?: { png: string; bbox: FieldBox } | null;
  satellite?: boolean;
  /** Outline of the chosen country: everything outside is greyed out and clicks there are refused. */
  country?: CountryGeometry | null;
  countryBounds?: FieldBox | null;
  /** State / region to zoom to inside the country. */
  view?: FieldBox | null;
  onPoint?: (lon: number, lat: number) => void;
  onOutside?: () => void;
  /** Zoom to the box whenever it changes. Off by default: a click only draws the box, the user zooms. */
  fitToBox?: boolean;
}) {
  return (
    <MapContainer
      bounds={[
        [start[1], start[0]],
        [start[3], start[2]],
      ]}
      maxZoom={18}
      // Panning stays inside the chosen country (with a small margin); the map is remounted per country.
      maxBounds={
        countryBounds
          ? [
              [countryBounds[1] - (countryBounds[3] - countryBounds[1]) * 0.15, countryBounds[0] - (countryBounds[2] - countryBounds[0]) * 0.15],
              [countryBounds[3] + (countryBounds[3] - countryBounds[1]) * 0.15, countryBounds[2] + (countryBounds[2] - countryBounds[0]) * 0.15],
            ]
          : undefined
      }
      maxBoundsViscosity={countryBounds ? 1 : undefined}
      className="leaflet-root field-map"
      style={{ cursor: drawing ? "crosshair" : undefined }}
    >
      {satellite ? (
        <TileLayer
          url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
          maxZoom={19}
          // Esri has real imagery to about level 17 everywhere; deeper levels are stretched instead of blank.
          maxNativeZoom={17}
          attribution="Imagery &copy; Esri, Maxar, Earthstar Geographics"
        />
      ) : (
        <TileLayer
          url="https://tile.openstreetmap.de/{z}/{x}/{y}.png"
          className="sq-street-tiles"
          maxZoom={19}
          maxNativeZoom={18}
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
      {box && !drawing && (
        // A pin at the box centre, so a small box is easy to find before zooming in.
        <CircleMarker
          center={[(box[1] + box[3]) / 2, (box[0] + box[2]) / 2]}
          radius={6}
          interactive={false}
          pathOptions={{ color: "#facc15", weight: 2, fillColor: "#facc15", fillOpacity: 0.6 }}
        />
      )}
      {country && (
        <>
          <Polygon
            positions={maskRings(country)}
            interactive={false}
            pathOptions={{ stroke: false, fillColor: "#eef2f7", fillOpacity: 0.92 }}
          />
          <Polygon
            positions={borderRings(country)}
            interactive={false}
            pathOptions={{ color: "#1d4ed8", weight: 2, fill: false }}
          />
        </>
      )}
      {countryBounds && <CountryView bounds={countryBounds} view={view} />}
      <Fit box={fitToBox ? box : null} />
      <TwoTap enabled={drawing} onBox={onBox} />
      <ClickToPlace
        enabled={!drawing && Boolean(onPoint)}
        country={country}
        onPoint={(lon, lat) => onPoint?.(lon, lat)}
        onOutside={() => onOutside?.()}
      />
    </MapContainer>
  );
}
