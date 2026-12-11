"use client";
import { useRef, useState } from "react";
import dynamic from "next/dynamic";
import { LocateFixed, Search } from "lucide-react";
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
    countryPrompt,
    setCountryPrompt,
    locationError,
    locationDataError,
    retryLocations,
    placeOptions,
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
          <div className="location-gate">
            <form
              onSubmit={(event) => {
                event.preventDefault();
                resolvePlace(countryPrompt, true);
              }}
            >
              <label>
                <Search size={17} />
                <input
                  list="country-options"
                  value={countryPrompt}
                  onChange={(event) => setCountryPrompt(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      resolvePlace(event.currentTarget.value, true);
                    }
                  }}
                  placeholder="Type a country name"
                  aria-label="Country to explore"
                  disabled={status === "searching"}
                />
                <datalist id="country-options">
                  {placeOptions
                    .filter((option) => option.kind === "country")
                    .map((option) => (
                      <option key={option.label} value={option.label.replace(/ — country$/, "")}>
                        {option.label.replace(/ — country$/, "")}
                      </option>
                    ))}
                </datalist>
              </label>
              {locationError && <small>{locationError}</small>}
              {locationDataError && <small role="alert">{locationDataError} <button type="button" onClick={retryLocations}>Retry location data</button></small>}
              <button type="submit" disabled={!countryPrompt.trim() || !placeOptions.length}>
                {placeOptions.length ? "Open country" : "Loading countries…"}
              </button>
            </form>
          </div>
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
          <div className="map-title">
            <p>Worldwide area of interest</p>
            <strong>{place || "Custom area"}</strong>
            <span>
              <LocateFixed size={13} /> Click anywhere to redefine
            </span>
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
      {!showGlobe && (
        <div className="map-metadata">
          <div>
            <small>Collection</small>
            <b>Sentinel-2 L2A</b>
          </div>
          <div>
            <small>CRS</small>
            <b>EPSG:4326</b>
          </div>
          <div>
            <small>Coverage</small>
            <b>Sentinel-2 · 56°S–84°N</b>
          </div>
        </div>
      )}
    </section>
  );
}
