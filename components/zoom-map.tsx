"use client";
// Deep-zoom viewer: the result picture sits on the real map at its exact place, so zooming in shows
// every 10 m satellite pixel (kept sharp, not blurred) and the highlight layer stays aligned on top.
import "leaflet/dist/leaflet.css";
import { useEffect, useState } from "react";
import { ImageOverlay, MapContainer, TileLayer, useMap, useMapEvents } from "react-leaflet";
import MapSettle from "@/components/map-settle";
import type { LatLngBoundsExpression } from "leaflet";

type Props = {
  bbox: [number, number, number, number];
  src: string;
  alt: string;
  overlay?: { src: string; label: string };
  // Fetch the native 10 m versions (picture / highlight) in the background; shown when they arrive.
  loadHd?: () => Promise<string | null>;
  loadOverlayHd?: () => Promise<string | null>;
};

function Fit({ bbox }: { bbox: [number, number, number, number] }) {
  const map = useMap();
  const [west, south, east, north] = bbox;
  useEffect(() => {
    map.fitBounds([[south, west], [north, east]], { padding: [8, 8] });
  }, [map, west, south, east, north]);
  return null;
}

function ZoomReadout({ onZoom }: { onZoom: (zoom: number) => void }) {
  const map = useMapEvents({ zoomend: () => onZoom(map.getZoom()) });
  useEffect(() => onZoom(map.getZoom()), [map, onZoom]);
  return null;
}

export default function ZoomMap({ bbox, src, alt, overlay, loadHd, loadOverlayHd }: Props) {
  const hasOverlay = Boolean(overlay);
  const [hdSrc, setHdSrc] = useState<string | null>(null);
  const [hdOverlay, setHdOverlay] = useState<string | null>(null);
  const [hdState, setHdState] = useState<"loading" | "ready" | "failed" | "none">(loadHd ? "loading" : "none");
  useEffect(() => {
    let active = true;
    void loadHd?.().then((url) => {
      if (!active) return;
      setHdSrc(url);
      setHdState(url ? "ready" : "failed");
    });
    if (hasOverlay) void loadOverlayHd?.().then((url) => active && setHdOverlay(url));
    return () => {
      active = false;
    };
  }, [loadHd, loadOverlayHd, hasOverlay]);
  const [west, south, east, north] = bbox;
  const bounds: LatLngBoundsExpression = [[south, west], [north, east]];
  const [showOverlay, setShowOverlay] = useState(Boolean(overlay));
  const [opacity, setOpacity] = useState(0.6);
  const [zoom, setZoom] = useState(0);
  // Metres per screen pixel at this zoom (Web Mercator), to tell people how close they are.
  const mid = ((south + north) / 2) * (Math.PI / 180);
  const metres = (156_543.03 * Math.cos(mid)) / 2 ** zoom;
  return (
    <div className="zoom-map">
      <div className="zoom-map-controls">
        <span className="zoom-map-hd" aria-live="polite">
          {hdState === "loading" ? "Loading full 10 m detail…" : hdState === "ready" ? "Full 10 m detail" : hdState === "failed" ? "Full detail unavailable right now; showing the quick picture" : ""}
        </span>
        <span aria-live="polite">{zoom ? `${metres < 1 ? metres.toFixed(2) : metres.toFixed(1)} m per screen pixel${metres < 10 ? " · each square is one 10 m satellite pixel" : ""}` : ""}</span>
        {overlay && (
          <>
            <label>
              <input type="checkbox" checked={showOverlay} onChange={(event) => setShowOverlay(event.target.checked)} /> Show {overlay.label}
            </label>
            <label>
              Opacity{" "}
              <input type="range" min={0} max={1} step={0.05} value={opacity} disabled={!showOverlay}
                aria-label={`${overlay.label} opacity`} onChange={(event) => setOpacity(Number(event.target.value))} />{" "}
              {Math.round(opacity * 100)}%
            </label>
          </>
        )}
      </div>
      <MapContainer className="zoom-map-canvas" bounds={bounds} maxZoom={19} zoomSnap={0.5} scrollWheelZoom attributionControl>
        <MapSettle />
        <TileLayer
          maxNativeZoom={17}
          maxZoom={19}
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>, map style by <a href="https://www.openstreetmap.de">openstreetmap.de</a>'
          url="https://tile.openstreetmap.de/{z}/{x}/{y}.png"
          className="sq-street-tiles"
        />
        <ImageOverlay url={hdSrc ?? src} bounds={bounds} className="zoom-map-image" alt={alt} />
        {overlay && showOverlay && (
          <ImageOverlay url={hdOverlay ?? overlay.src} bounds={bounds} opacity={opacity} className="zoom-map-image" alt={overlay.label} />
        )}
        <Fit bbox={bbox} />
        <ZoomReadout onZoom={setZoom} />
      </MapContainer>
    </div>
  );
}
