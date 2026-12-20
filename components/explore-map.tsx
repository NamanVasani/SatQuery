"use client";
import { useRef, useState } from "react";
import dynamic from "next/dynamic";
import EarthGlobe from "@/components/earth-globe";
import { API_URL, useSatQuery } from "@/components/satquery-provider";
const AOIMap = dynamic(() => import("@/components/aoi-map"), {
  ssr: false,
  loading: () => <div className="map-loading">Loading geographic workspace…</div>,
});
export default function ExploreMap() {
  const [drawing, setDrawing] = useState(false);
  // The browser fires a click right after a drag ends; ignore it.
  const lastDrawnAt = useRef(0);
  const {
    resolvePlace,
    status,
    showGlobe,
    setShowGlobe,
    center,
    mapZoom,
    viewBounds,
    bbox,
    showInfrastructure,
    mapAccessApproved,
    setInfrastructureStatus,
    infrastructureRetry,
    setBbox,
    setHasSelectedLocation,
    setPlace,
    setStatus,
    place,
    toggleInfrastructure,
    infrastructureStatus,
    setInfrastructureRetry,
    savedMapView,
    setSavedMapView,
  } = useSatQuery();
  return (
    <section className="map-stage">
      {showGlobe ? (
        <div className="globe-workspace">
          <EarthGlobe
            onSelect={(country) => {
              resolvePlace(country, true);
            }}
            disabled={status === "searching"}
          />
        </div>
      ) : (
        <>
          <AOIMap
            center={center}
            zoom={mapZoom}
            viewBounds={viewBounds}
            initialView={savedMapView ?? undefined}
            onViewChange={setSavedMapView}
            bbox={bbox}
            apiUrl={API_URL}
            showInfrastructure={showInfrastructure}
            showTiles={mapAccessApproved}
            onInfrastructureStatus={setInfrastructureStatus}
            infrastructureRetry={infrastructureRetry}
            drawing={drawing}
            onDrawn={(next) => {
              if (status === "searching") return;
              lastDrawnAt.current = Date.now();
              setDrawing(false);
              setBbox(next);
              setHasSelectedLocation(true);
              setPlace("Custom drawn area");
              setStatus("ready");
            }}
            onBBoxChange={(next) => {
              if (status === "searching" || Date.now() - lastDrawnAt.current < 500) return;
              setBbox(next);
              setHasSelectedLocation(true);
              setPlace("Custom AOI");
              setStatus("ready");
            }}
          />
          <button
            type="button"
            className={`draw-area-toggle${drawing ? " active" : ""}`}
            aria-pressed={drawing}
            onClick={() => setDrawing((value) => !value)}
            disabled={status === "searching"}
          >
            {drawing ? "Drag on the map to draw… (click to cancel)" : "▭ Draw my own area"}
          </button>
          <button
            type="button"
            className="globe-return"
            onClick={() => setShowGlobe(true)}
            disabled={status === "searching"}
          >
            ← Earth globe
          </button>
          {/* Small label only: big info boxes covered much of the map. */}
          <div className="map-title" title="Click anywhere on the map to move the area">
            <strong>{place || "Custom area"}</strong>
          </div>
          <div className="map-legend">
            <span>
              <i className="aoi-swatch" /> Selected AOI
            </span>
            <span>
              <i className="scene-swatch" /> Countries · states · cities
            </span>
            <button
              type="button"
              className={
                showInfrastructure ? "infrastructure-toggle active" : "infrastructure-toggle"
              }
              onClick={toggleInfrastructure}
              aria-pressed={showInfrastructure}
              title={infrastructureStatus}
            >
              <i className="building-swatch" />{" "}
              {mapAccessApproved
                ? `${showInfrastructure ? "Hide" : "Show"} building & hospital details`
                : "Enable street maps & details"}
            </button>
          </div>
          {showInfrastructure && (
            <div className="infrastructure-status">
              {infrastructureStatus}
              {infrastructureStatus.startsWith("Could not") && (
                <button
                  type="button"
                  className="infrastructure-toggle"
                  onClick={() => setInfrastructureRetry((value) => value + 1)}
                >
                  Retry map details
                </button>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
