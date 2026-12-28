"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import { ImageOverlay, MapContainer, Marker, Polygon, Rectangle, TileLayer, useMap, useMapEvents } from "react-leaflet";
import MapSettle from "@/components/map-settle";
import "leaflet/dist/leaflet.css";
import { borderRings, boxInFrame, countryFrame, maskRings, nearCountry, withinReach, wrapLon, type CountryGeometry } from "@/lib/country-shape";
import { SEA_REACH } from "@/lib/square-area";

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

/**
 * Fit the whole country (or the chosen state) and do not zoom out past the country. The map is only
 * moved here when the country or state changes, never after the person has zoomed or clicked
 * (bug: the outline loading a moment later re-zoomed the map under the person's click).
 */
function CountryView({ bounds, view }: { bounds: FieldBox; view: FieldBox | null }) {
  const map = useMap();
  const key = bounds.join(",");
  const viewKey = view?.join(",") ?? "";
  const touched = useRef(false);
  const fittedView = useRef<string | null>(null);
  useEffect(() => {
    const container = map.getContainer();
    const touch = () => {
      touched.current = true;
    };
    container.addEventListener("pointerdown", touch);
    container.addEventListener("wheel", touch, { passive: true });
    return () => {
      container.removeEventListener("pointerdown", touch);
      container.removeEventListener("wheel", touch);
    };
  }, [map]);
  useEffect(() => {
    const [w, so, e, n] = key.split(",").map(Number);
    const padW = (e - w) * 0.15;
    const padH = (n - so) * 0.15;
    // Panning stays inside the chosen country (with a small margin), also once its outline loads.
    map.setMaxBounds([
      [so - padH, w - padW],
      [n + padH, e + padW],
    ]);
    map.setMinZoom(Math.max(0, map.getBoundsZoom([[so, w], [n, e]]) - 1));
  }, [key, map]);
  const fit = useRef(() => {});
  useEffect(() => {
    fit.current = () => {
      const [w, so, e, n] = (viewKey || key).split(",").map(Number);
      map.fitBounds(
        [
          [so, w],
          [n, e],
        ],
        { padding: [12, 12], animate: false },
      );
    };
    const newView = fittedView.current !== viewKey;
    if (!newView && touched.current) return;
    fittedView.current = viewKey;
    touched.current = false;
    fit.current();
  }, [viewKey, key, map]);
  // The map box changes height as the page settles: keep the country filling it until the person
  // touches the map (bug: the country sat small in a corner after the side panel changed size).
  useEffect(() => {
    const container = map.getContainer();
    const observer = new ResizeObserver(() => {
      map.invalidateSize({ animate: false });
      if (!touched.current) fit.current();
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, [map]);
  return null;
}

/**
 * One click (inside the country) puts a square of the chosen size around that point.
 * Our own press-and-release check instead of Leaflet's "click": Leaflet drops a click when the
 * press lands during a zoom animation right after a drag, or when the hand moves 3 px (bug: "the
 * click sometimes does not register, I need to click twice"). A press that moves less than 8 px
 * and lasts under a second counts; a real drag still pans the map.
 */
function ClickToPlace({
  enabled,
  country,
  sea,
  onPoint,
  onOutside,
}: {
  enabled: boolean;
  country: CountryGeometry | null;
  sea: boolean;
  onPoint: (lon: number, lat: number) => void;
  onOutside: () => void;
}) {
  const map = useMap();
  const latest = useRef({ enabled, country, sea, onPoint, onOutside });
  useEffect(() => {
    latest.current = { enabled, country, sea, onPoint, onOutside };
  });
  useEffect(() => {
    const container = map.getContainer();
    let down: { x: number; y: number; t: number; id: number } | null = null;
    const onDown = (event: PointerEvent) => {
      if (event.button !== 0 || !event.isPrimary) {
        down = null;
        return;
      }
      down = { x: event.clientX, y: event.clientY, t: Date.now(), id: event.pointerId };
    };
    const onUp = (event: PointerEvent) => {
      const start = down;
      down = null;
      if (!start || start.id !== event.pointerId) return;
      if (Math.hypot(event.clientX - start.x, event.clientY - start.y) > 8 || Date.now() - start.t > 1000) return;
      // Zoom buttons, attribution and other controls are not the map.
      if ((event.target as Element | null)?.closest?.(".leaflet-control-container")) return;
      const { enabled: on, country: shape, sea: atSea, onPoint: point, onOutside: outside } = latest.current;
      if (!on) return;
      const { lat, lng: mapLon } = map.mouseEventToLatLng(event);
      // The map may run past 180° (Alaska, Fiji, Chukotka); everything else uses -180 to 180.
      const lng = wrapLon(mapLon);
      if (shape && !(atSea ? withinReach(lng, lat, shape, SEA_REACH) : nearCountry(lng, lat, shape))) {
        outside();
        return;
      }
      point(lng, lat);
    };
    const onCancel = () => {
      down = null;
    };
    container.addEventListener("pointerdown", onDown);
    container.addEventListener("pointerup", onUp);
    container.addEventListener("pointercancel", onCancel);
    return () => {
      container.removeEventListener("pointerdown", onDown);
      container.removeEventListener("pointerup", onUp);
      container.removeEventListener("pointercancel", onCancel);
    };
  }, [map]);
  return null;
}

/** A small square marker (never a round dot): shown on top of the area square when it is too small to see. */
const squareIcon = (size: number, filled: boolean) =>
  L.divIcon({
    className: "sq-square-pin",
    html: `<span style="display:block;width:${size}px;height:${size}px;border:2px solid #facc15;background:${filled ? "rgba(250,204,21,0.55)" : "transparent"};box-sizing:border-box"></span>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });

/** Marks a tiny square at country zoom with a 14 px square marker; hidden once the square itself is big enough to see. */
function SquarePin({ box }: { box: FieldBox }) {
  const map = useMap();
  const [zoom, setZoom] = useState(() => map.getZoom());
  useMapEvents({ zoomend: () => setZoom(map.getZoom()) });
  const a = map.project([box[1], box[0]], zoom);
  const b = map.project([box[3], box[2]], zoom);
  if (Math.abs(b.x - a.x) >= 14) return null;
  return <Marker position={[(box[1] + box[3]) / 2, (box[0] + box[2]) / 2]} icon={squareIcon(14, true)} interactive={false} keyboard={false} />;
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
  return first ? <Marker position={[first[1], first[0]]} icon={squareIcon(12, false)} interactive={false} keyboard={false} /> : null;
}

const FRAME_MARGIN = 0.15;

export default function FieldMap({
  box: realBox,
  start: realStart,
  drawing,
  onBox,
  overlay: realOverlay,
  satellite = true,
  country = null,
  countryBounds: fallbackBounds = null,
  view: realView = null,
  onPoint,
  onOutside,
  fitToBox = false,
  limitBox: realLimit = null,
  sea = false,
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
  /** The chosen city's area, drawn as a dashed outline: the square stays inside it. */
  limitBox?: FieldBox | null;
  /** Ships and oil questions: the sea near the country can be clicked and stays visible. */
  sea?: boolean;
}) {
  // One longitude system for everything drawn: the country in one piece, which may run past 180°.
  const frame = useMemo(() => (country ? countryFrame(country) : null), [country]);
  const countryBounds = useMemo<FieldBox | null>(() => {
    const limits = frame?.box ?? fallbackBounds;
    if (!limits || !sea) return limits;
    return [limits[0] - SEA_REACH, Math.max(-85, limits[1] - SEA_REACH), limits[2] + SEA_REACH, Math.min(85, limits[3] + SEA_REACH)];
  }, [frame, fallbackBounds, sea]);
  const here = (value: FieldBox | null | undefined) => (value ? boxInFrame(value, frame?.box) : null);
  const box = here(realBox);
  const start = boxInFrame(realStart, frame?.box);
  const view = here(realView);
  const limitBox = here(realLimit);
  const overlay = realOverlay ? { png: realOverlay.png, bbox: boxInFrame(realOverlay.bbox, frame?.box) } : null;
  return (
    <MapContainer
      bounds={[
        [start[1], start[0]],
        [start[3], start[2]],
      ]}
      maxZoom={18}
      // A second quick click must place the square again, not zoom the map in.
      doubleClickZoom={false}
      // Quarter zoom steps, so a country fills the map box instead of sitting small in a corner.
      zoomSnap={0.25}
      // Panning stays inside the chosen country (with a small margin); the map is remounted per country.
      maxBounds={
        countryBounds
          ? [
              [countryBounds[1] - (countryBounds[3] - countryBounds[1]) * FRAME_MARGIN, countryBounds[0] - (countryBounds[2] - countryBounds[0]) * FRAME_MARGIN],
              [countryBounds[3] + (countryBounds[3] - countryBounds[1]) * FRAME_MARGIN, countryBounds[2] + (countryBounds[2] - countryBounds[0]) * FRAME_MARGIN],
            ]
          : undefined
      }
      maxBoundsViscosity={countryBounds ? 1 : undefined}
      className={`leaflet-root field-map${satellite ? " field-map-satellite" : ""}`}
      style={{ cursor: drawing ? "crosshair" : undefined }}
    >
      <MapSettle />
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
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>, map style by <a href="https://www.openstreetmap.de">openstreetmap.de</a>'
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
      {limitBox && (
        <Rectangle
          bounds={[
            [limitBox[1], limitBox[0]],
            [limitBox[3], limitBox[2]],
          ]}
          interactive={false}
          pathOptions={{ color: "#1d4ed8", weight: 2, dashArray: "6 6", fillOpacity: 0 }}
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
      {box && !drawing && <SquarePin box={box} />}
      {frame && (
        <>
          <Polygon
            positions={maskRings(frame.geometry)}
            interactive={false}
            // Colour and strength come from the theme (.country-mask); lighter over the sea for ships.
            pathOptions={{ stroke: false, className: sea ? "country-mask country-mask-sea" : "country-mask" }}
          />
          <Polygon
            positions={borderRings(frame.geometry)}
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
        sea={sea}
        onPoint={(lon, lat) => onPoint?.(lon, lat)}
        onOutside={() => onOutside?.()}
      />
    </MapContainer>
  );
}
