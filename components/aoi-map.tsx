"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { circleMarker, latLng } from "leaflet";
import { visibleBBoxes, wrapLongitude } from "@/lib/geography";
import { apiFetch } from "@/lib/api";
import type { GeoJsonObject } from "geojson";
import { GeoJSON, MapContainer, Rectangle, TileLayer, useMap, useMapEvents } from "react-leaflet";
import MapSettle from "@/components/map-settle";
import type { LatLngBoundsExpression, Layer } from "leaflet";
import "leaflet/dist/leaflet.css";
import { withLocal } from "@/lib/local-names";

type BBox = [number, number, number, number];
type FeatureProperties = Record<string, string | number | null>;
type LocalFeatureCollection = GeoJsonObject & {
  type: "FeatureCollection";
  features: Array<{
    type: "Feature";
    properties: FeatureProperties;
    geometry: GeoJsonObject;
  }>;
};

function Controller({
  center,
  zoom,
  viewBounds,
  onBBoxChange,
  restoreView = false,
  onViewChange,
  drawing = false,
}: {
  center: [number, number];
  zoom: number;
  viewBounds?: BBox | null;
  onBBoxChange: (bbox: BBox) => void;
  restoreView?: boolean;
  onViewChange?: (view: { center: [number, number]; zoom: number }) => void;
  drawing?: boolean;
}) {
  const map = useMap();
  const skipInitialFit = useRef(restoreView);
  useEffect(() => {
    if (skipInitialFit.current) {
      skipInitialFit.current = false;
      return;
    }
    if (viewBounds) {
      const size = map.getSize();
      const horizontalPadding = Math.max(20, Math.round(size.x * 0.1));
      const verticalPadding = Math.max(20, Math.round(size.y * 0.1));
      map.fitBounds(
        [
          [viewBounds[1], viewBounds[0]],
          [viewBounds[3], viewBounds[2]],
        ],
        {
          paddingTopLeft: [horizontalPadding, verticalPadding],
          paddingBottomRight: [horizontalPadding, verticalPadding],
          animate: false,
        },
      );
      return;
    }
    map.setView(center, zoom, { animate: false });
  }, [center, map, viewBounds, zoom]);
  useMapEvents({
    moveend() {
      const position = map.getCenter();
      onViewChange?.({
        center: [position.lat, position.lng],
        zoom: map.getZoom(),
      });
    },
    click(event) {
      if (drawing) return;
      const d = 0.065;
      const latitude = Math.max(-85, Math.min(85, event.latlng.lat));
      onBBoxChange([
        Math.max(-180, wrapLongitude(event.latlng.lng) - d),
        Math.max(-85, latitude - d * 0.82),
        Math.min(180, wrapLongitude(event.latlng.lng) + d),
        Math.min(85, latitude + d * 0.82),
      ]);
    },
  });
  return null;
}

/** Maximum span the analysis API accepts per axis, in degrees. */
export const MAX_AOI_DEGREES = 2;

function DrawBox({ enabled, onDrawn }: { enabled: boolean; onDrawn: (bbox: BBox) => void }) {
  const map = useMap();
  const start = useRef<[number, number] | null>(null);
  const [preview, setPreview] = useState<BBox | null>(null);
  useEffect(() => {
    if (enabled) map.dragging.disable();
    else map.dragging.enable();
    map.getContainer().style.cursor = enabled ? "crosshair" : "";
    return () => {
      map.dragging.enable();
      map.getContainer().style.cursor = "";
    };
  }, [enabled, map]);
  const boxFrom = (a: [number, number], b: [number, number]): BBox => {
    const clamp = (low: number, high: number, min: number, max: number): [number, number] => {
      const mid = (low + high) / 2,
        half = Math.min((high - low) / 2, MAX_AOI_DEGREES / 2);
      return [Math.max(min, mid - half), Math.min(max, mid + half)];
    };
    const [west, east] = clamp(Math.min(a[1], b[1]), Math.max(a[1], b[1]), -180, 180);
    const [south, north] = clamp(Math.min(a[0], b[0]), Math.max(a[0], b[0]), -85, 85);
    return [west, south, east, north];
  };
  useMapEvents({
    mousedown(event) {
      if (!enabled) return;
      start.current = [event.latlng.lat, wrapLongitude(event.latlng.lng)];
    },
    mousemove(event) {
      if (!enabled || !start.current) return;
      setPreview(boxFrom(start.current, [event.latlng.lat, wrapLongitude(event.latlng.lng)]));
    },
    mouseup(event) {
      if (!enabled || !start.current) return;
      const box = boxFrom(start.current, [event.latlng.lat, wrapLongitude(event.latlng.lng)]);
      start.current = null;
      setPreview(null);
      // Ignore accidental clicks; a real box spans at least ~1 km.
      if (box[2] - box[0] > 0.01 && box[3] - box[1] > 0.01) onDrawn(box);
    },
  });
  return preview ? (
    <Rectangle
      bounds={[[preview[1], preview[0]], [preview[3], preview[2]]]}
      interactive={false}
      pathOptions={{ color: "#f59e0b", weight: 2, fillOpacity: 0.12 }}
    />
  ) : null;
}

function ResizeSync() {
  const map = useMap();
  useEffect(() => {
    const container = map.getContainer();
    const observer = new ResizeObserver(() => map.invalidateSize(false));
    observer.observe(container);
    map.invalidateSize(false);
    return () => observer.disconnect();
  }, [map]);
  return null;
}

function labelFeature(property: string, className: string, localProperty?: string) {
  return (feature: { properties?: FeatureProperties }, layer: Layer) => {
    const english = feature.properties?.[property];
    const local = localProperty ? feature.properties?.[localProperty] : undefined;
    // English first, then the trusted local-script name when there is one: "Dubai (دبي)".
    const value = typeof english === "string" ? withLocal(english, typeof local === "string" ? local : "") : english;
    if (typeof value === "string" && value) {
      // Leaflet renders a string tooltip as HTML: pass a text node so map data can never inject markup.
      const label = document.createElement("span");
      label.textContent = value;
      layer.bindTooltip(label, {
        permanent: true,
        direction: "center",
        className,
      });
    }
  };
}

function WorldLayers() {
  const [zoom, setZoom] = useState(4);
  const [countries, setCountries] = useState<LocalFeatureCollection | null>(null);
  const [states, setStates] = useState<LocalFeatureCollection | null>(null);
  const [cities, setCities] = useState<LocalFeatureCollection | null>(null);
  useMapEvents({
    zoomend(event) {
      setZoom(event.target.getZoom());
    },
  });
  useEffect(() => {
    let active = true;
    Promise.all([
      fetch("/data/countries.geojson").then((response) => response.json()),
      fetch("/data/states.geojson").then((response) => response.json()),
      fetch("/data/cities.geojson").then((response) => response.json()),
    ])
      .then(([countryData, stateData, cityData]) => {
        if (!active) return;
        setCountries(countryData as LocalFeatureCollection);
        setStates(stateData as LocalFeatureCollection);
        setCities(cityData as LocalFeatureCollection);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);
  const visibleCountryLabels = useMemo(
    () =>
      countries
        ? ({
            ...countries,
            features: countries.features.filter(
              (feature) => Number(feature.properties.LABELRANK ?? 7) <= zoom + 2,
            ),
          } as LocalFeatureCollection)
        : null,
    [countries, zoom],
  );
  const visibleCities = useMemo(
    () =>
      cities
        ? ({
            ...cities,
            features: cities.features.filter(
              (feature) => Number(feature.properties.min_zoom ?? 8) <= zoom,
            ),
          } as LocalFeatureCollection)
        : null,
    [cities, zoom],
  );
  return (
    <>
      {countries && (
        <GeoJSON
          data={countries}
          style={{
            color: "#65756c",
            weight: 0.7,
            fillColor: "#18221d",
            fillOpacity: 0.8,
          }}
        />
      )}
      {visibleCountryLabels && (
        <GeoJSON
          data={visibleCountryLabels}
          style={{ opacity: 0, fillOpacity: 0 }}
          onEachFeature={labelFeature("NAME", "country-label", "NAME_LOCAL")}
        />
      )}
      {zoom >= 4 && states && (
        <GeoJSON
          data={states}
          style={{ color: "#48554e", weight: 0.55, fillOpacity: 0 }}
          onEachFeature={labelFeature("name", "state-label")}
        />
      )}
      {visibleCities && (
        <GeoJSON
          data={visibleCities}
          pointToLayer={(_feature, latlng) =>
            circleMarker(latlng, {
              radius: zoom >= 6 ? 2.2 : 1.5,
              color: "#b9ef48",
              weight: 1,
              fillColor: "#b9ef48",
              fillOpacity: 0.8,
            })
          }
          onEachFeature={labelFeature("name", "city-label", "name_local")}
        />
      )}
    </>
  );
}

function DetailedInfrastructure({
  enabled,
  apiUrl,
  onStatus,
  retry,
}: {
  enabled: boolean;
  apiUrl: string;
  onStatus: (status: string) => void;
  retry: number;
}) {
  const map = useMap();
  const [viewport, setViewport] = useState(() => ({
    bounds: [
      map.getBounds().getWest(),
      map.getBounds().getSouth(),
      map.getBounds().getEast(),
      map.getBounds().getNorth(),
    ] as BBox,
    zoom: map.getZoom(),
  }));
  const [features, setFeatures] = useState<LocalFeatureCollection | null>(null);
  const [featureRevision, setFeatureRevision] = useState(0);
  const popupPan = useRef(false);
  const hasLoadedFeatures = useRef(false);
  const loadedArea = useRef("");
  useMapEvents({
    autopanstart() {
      popupPan.current = true;
    },
    moveend() {
      // Popup positioning must not replace its source layer while someone reads it.
      if (popupPan.current) {
        popupPan.current = false;
        return;
      }
      setViewport({
        bounds: [
          map.getBounds().getWest(),
          map.getBounds().getSouth(),
          map.getBounds().getEast(),
          map.getBounds().getNorth(),
        ],
        zoom: map.getZoom(),
      });
    },
    zoomend() {
      setViewport({
        bounds: [
          map.getBounds().getWest(),
          map.getBounds().getSouth(),
          map.getBounds().getEast(),
          map.getBounds().getNorth(),
        ],
        zoom: map.getZoom(),
      });
    },
  });
  useEffect(() => {
    if (!enabled) {
      onStatus("Off — no street-scale location request is sent");
      return;
    }
    const boxes = visibleBBoxes(viewport.bounds);
    if (viewport.zoom < 17 || !boxes.length) {
      onStatus("Zoom in to street level for clickable buildings, hospitals, roads, and shops");
      return;
    }
    const area = JSON.stringify(boxes);
    if (loadedArea.current !== area) {
      // A previous area's coverage cannot describe this viewport after a failure.
      hasLoadedFeatures.current = false;
      setFeatures(null);
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      onStatus("Loading visible buildings, roads, hospitals, and shops…");
      Promise.all(
        boxes.map(([west, south, east, north]) =>
          apiFetch(`${apiUrl}/api/infrastructure/features`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ west, south, east, north }),
            signal: AbortSignal.any([controller.signal, AbortSignal.timeout(65_000)]),
          }).then(async (response) => {
            if (!response.ok) throw new Error("Infrastructure provider unavailable");
            return response.json() as Promise<LocalFeatureCollection & { truncated?: boolean; source_updated_at?: string; retrieved_at?: string; source_kind?: string; source_name?: string }>;
          }),
        ),
      )
        .then((collections) => {
          const unique = new Map(
            collections
              .flatMap((data) => data.features)
              .map((feature) => [feature.properties.osm_id, feature]),
          );
          return {
            type: "FeatureCollection" as const,
            features: [...unique.values()],
            feature_count: unique.size,
            truncated: collections.some((data) => data.truncated),
            timestamps: [...new Set(collections.map(data => data.source_updated_at).filter(Boolean))],
            sourceNames: [...new Set(collections.map(data => data.source_kind === "local_extract" ? `Local snapshot: ${data.source_name}` : "Overpass API"))],
          };
        })
        .then((data) => {
          if (controller.signal.aborted) return;
          // Facilities must remain clickable above building outlines on the canvas.
          data.features.sort(
            (a, b) => Number(a.geometry.type === "Point") - Number(b.geometry.type === "Point"),
          );
          hasLoadedFeatures.current = true;
          loadedArea.current = area;
          setFeatures(data);
          setFeatureRevision((revision) => revision + 1);
          onStatus(
            `${data.feature_count ?? data.features.length} mapped features${data.truncated ? " (display limit reached)" : ""} · ${data.sourceNames.join('; ')} · ${data.timestamps.length ? `OSM updated ${data.timestamps.join(', ')}` : 'OSM timestamp unavailable'} · Click a feature for details · © OpenStreetMap contributors`,
          );
        })
        .catch((_error: unknown) => {
          if (controller.signal.aborted) return;
          onStatus(
            hasLoadedFeatures.current
              ? "Could not refresh infrastructure; keeping loaded features from the previous successful request for this area (may be stale)"
              : "Could not load infrastructure. The public provider may be busy.",
          );
        });
    }, 400);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [apiUrl, enabled, map, onStatus, retry, viewport]);
  if (!enabled || viewport.zoom < 17 || !visibleBBoxes(viewport.bounds).length || !features)
    return null;
  return (
    <GeoJSON
      key={featureRevision}
      data={features}
      bubblingMouseEvents={false}
      coordsToLatLng={(coordinates) => {
        const centre = (viewport.bounds[0] + viewport.bounds[2]) / 2;
        return latLng(coordinates[1], centre + wrapLongitude(coordinates[0] - centre));
      }}
      style={(feature) => {
        const category = String(feature?.properties?.category ?? "road");
        if (category === "hospital" || category === "healthcare")
          return {
            color: "#ff7e99",
            weight: 3,
            fillColor: "#ff7e99",
            fillOpacity: 0.6,
          };
        if (category === "building")
          return {
            color: "#e5a83c",
            weight: 1,
            fillColor: "#f6be4f",
            fillOpacity: 0.42,
          };
        if (category === "shop")
          return {
            color: "#b9ef48",
            weight: 2,
            fillColor: "#b9ef48",
            fillOpacity: 0.5,
          };
        if (category === "amenity")
          return {
            color: "#62d7e8",
            weight: 2,
            fillColor: "#62d7e8",
            fillOpacity: 0.45,
          };
        return { color: "#92a8b4", weight: 1.6, opacity: 0.8 };
      }}
      pointToLayer={(feature, latlng) => {
        const category = String(feature.properties?.category ?? "amenity");
        return circleMarker(latlng, {
          radius: category === "hospital" ? 7 : 4,
          color:
            category === "hospital" || category === "healthcare"
              ? "#ff7e99"
              : category === "shop"
                ? "#b9ef48"
                : "#62d7e8",
          weight: 1.5,
          fillOpacity: 0.85,
          bubblingMouseEvents: false,
        });
      }}
      onEachFeature={(feature, layer) => {
        const properties: FeatureProperties = feature.properties ?? {};
        const title = String(
          properties.display_name || properties["name:en"] || properties.int_name || properties.name || properties.category || "Mapped feature",
        );
        const tooltip = document.createElement("span");
        tooltip.textContent = title;
        layer.bindTooltip(tooltip, { sticky: true });
        const popup = document.createElement("div");
        popup.className = "feature-details";
        const heading = document.createElement("h3");
        heading.textContent = title;
        popup.appendChild(heading);
        const details = document.createElement("dl");
        Object.entries(properties).forEach(([key, value]) => {
          if (key === "name" || key === "display_name" || key === "osm_id" || value == null) return;
          const label = document.createElement("dt");
          const content = document.createElement("dd");
          label.textContent = key.replace(/[:_]/g, " ");
          content.textContent = String(value);
          details.appendChild(label);
          details.appendChild(content);
        });
        popup.appendChild(details);
        if (/^(node|way|relation)\/\d+$/.test(String(properties.osm_id))) {
          const source = document.createElement("a");
          source.href = `https://www.openstreetmap.org/${properties.osm_id}`;
          source.textContent = "OpenStreetMap source";
          source.target = "_blank";
          source.rel = "noopener noreferrer";
          popup.appendChild(source);
        }
        layer.bindPopup(popup, {
          minWidth: 220,
          maxWidth: 260,
          maxHeight: 260,
        });
      }}
    />
  );
}

export default function AOIMap({
  center,
  zoom = 4,
  viewBounds,
  bbox,
  onBBoxChange,
  showInfrastructure = false,
  showTiles = false,
  apiUrl,
  onInfrastructureStatus,
  infrastructureRetry = 0,
  initialView,
  onViewChange,
  drawing = false,
  onDrawn,
}: {
  center: [number, number];
  zoom?: number;
  viewBounds?: BBox | null;
  bbox: BBox;
  onBBoxChange: (bbox: BBox) => void;
  showInfrastructure?: boolean;
  showTiles?: boolean;
  apiUrl: string;
  onInfrastructureStatus: (status: string) => void;
  infrastructureRetry?: number;
  initialView?: { center: [number, number]; zoom: number };
  onViewChange?: (view: { center: [number, number]; zoom: number }) => void;
  drawing?: boolean;
  onDrawn?: (bbox: BBox) => void;
}) {
  const [restoredView] = useState(initialView);
  const bounds: LatLngBoundsExpression = [
    [bbox[1], bbox[0]],
    [bbox[3], bbox[2]],
  ];
  return (
    <MapContainer
      center={restoredView?.center ?? center}
      zoom={restoredView?.zoom ?? zoom}
      minZoom={1}
      maxZoom={18}
      worldCopyJump
      zoomControl
      attributionControl
      preferCanvas
      className="leaflet-root"
    >
      <MapSettle />
      <ResizeSync />
      {showTiles ? (
        <TileLayer
          // openstreetmap.de tiles label places and roads in Latin (English) script together with the
          // local script, e.g. "Al Wasl / الوصل" in Dubai. Esri and the standard OpenStreetMap tiles
          // showed many road names in Arabic or Urdu only. Free, no API key.
          url="https://tile.openstreetmap.de/{z}/{x}/{y}.png"
          className="sq-street-tiles"
          maxZoom={19}
          maxNativeZoom={18}
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>, map style by <a href="https://www.openstreetmap.de">openstreetmap.de</a>'
        />
      ) : (
        <WorldLayers />
      )}
      <DetailedInfrastructure
        enabled={showInfrastructure}
        apiUrl={apiUrl}
        onStatus={onInfrastructureStatus}
        retry={infrastructureRetry}
      />
      <Rectangle
        bounds={bounds}
        interactive={false}
        pathOptions={{
          color: "#246bfe",
          weight: 2,
          fillColor: "#246bfe",
          fillOpacity: 0.08,
          dashArray: "8 6",
        }}
      />
      <Controller
        center={center}
        zoom={zoom}
        viewBounds={viewBounds}
        onBBoxChange={onBBoxChange}
        restoreView={Boolean(restoredView)}
        onViewChange={onViewChange}
        drawing={drawing}
      />
      <DrawBox enabled={drawing} onDrawn={(box) => onDrawn?.(box)} />
    </MapContainer>
  );
}
