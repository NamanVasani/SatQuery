"use client";
// oxlint-disable jsx-a11y/prefer-tag-over-role -- Interactive SVG paths cannot be HTML buttons.

import { useEffect, useMemo, useRef, useState } from "react";
import { geoGraticule10, geoOrthographic, geoPath } from "d3-geo";
import type { FeatureCollection, Geometry } from "geojson";
import { earthTexturePixels } from "@/lib/earth-texture";
import { withLocal } from "@/lib/local-names";

export default function EarthGlobe({
  onSelect,
  disabled,
}: {
  onSelect: (country: string) => void;
  disabled: boolean;
}) {
  const [countries, setCountries] = useState<FeatureCollection<Geometry, { NAME: string; NAME_LOCAL?: string }> | null>(
    null,
  );
  const [error, setError] = useState("");
  const [texture, setTexture] = useState<ImageData | null>(null);
  const textureCanvas = useRef<HTMLCanvasElement>(null);
  const [rotation, setRotation] = useState<[number, number]>([-65, -20]);
  const [zoom, setZoom] = useState(1);
  // Match the viewBox to the element's aspect so the globe can grow past the
  // central square without imagery being cut off while outlines continue.
  const [viewWidth, setViewWidth] = useState(640);
  // Sharper imagery when zoomed in; capped to keep per-frame reprojection cheap.
  const textureHeight = zoom > 2 ? 768 : 512;
  const [hovered, setHovered] = useState("");
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{
    x: number;
    y: number;
    rotation: [number, number];
  } | null>(null);
  const moved = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/data/countries.geojson", { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error();
        return response.json();
      })
      .then((data) => setCountries(data as FeatureCollection<Geometry, { NAME: string; NAME_LOCAL?: string }>))
      .catch((reason: unknown) => {
        if (!(reason instanceof DOMException && reason.name === "AbortError"))
          setError("Could not load country boundaries. Reload to try again.");
      });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    const element = svg.current;
    if (!element) return;
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      setZoom((value) => Math.max(0.8, Math.min(6, value * (event.deltaY > 0 ? 0.9 : 1.1))));
    };
    element.addEventListener("wheel", wheel, { passive: false });
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      if (width > 0 && height > 0)
        setViewWidth(Math.max(640, Math.round((640 * width) / height)));
    });
    observer.observe(element);
    return () => {
      element.removeEventListener("wheel", wheel);
      observer.disconnect();
    };
  }, []);
  const projection = useMemo(
    () =>
      geoOrthographic()
        .translate([viewWidth / 2, 320])
        .scale(280 * zoom)
        .rotate(rotation)
        .precision(0.8),
    [rotation, zoom, viewWidth],
  );
  useEffect(() => {
    let active = true;
    const image = new window.Image();
    image.onload = () => {
      if (!active) return;
      const source = document.createElement("canvas");
      source.width = image.naturalWidth;
      source.height = image.naturalHeight;
      const context = source.getContext("2d");
      if (!context) return;
      context.drawImage(image, 0, 0);
      setTexture(context.getImageData(0, 0, source.width, source.height));
    };
    image.onerror = () => {
      if (active) setError("Earth imagery could not load. The country explorer remains available.");
    };
    image.src = "/data/earth-blue-marble.jpg";
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    const context = textureCanvas.current?.getContext("2d");
    if (!texture || !context) return;
    const width = Math.round((textureHeight * viewWidth) / 640);
    context.putImageData(
      new ImageData(
        earthTexturePixels(texture, projection, width, textureHeight, viewWidth, 640),
        width,
        textureHeight,
      ),
      0,
      0,
    );
  }, [texture, projection, viewWidth, textureHeight]);
  const path = geoPath(projection);
  const textureWidth = Math.round((textureHeight * viewWidth) / 640);
  const rotate = (longitude: number, latitude: number) =>
    setRotation(([x, y]) => [x + longitude, Math.max(-85, Math.min(85, y + latitude))]);
  return (
    <div className="earth-globe">
      <header>
        <span>Explore earth</span>
        <h2>One Earth. Endless discovery.</h2>
        <p>Drag to rotate. Select a country, then zoom to its streets.</p>
      </header>
      <svg
        ref={svg}
        className="earth-sphere"
        data-textured={texture ? "true" : "false"}
        viewBox={`0 0 ${viewWidth} 640`}
        role="group"
        aria-label="Round Earth country explorer"
        onPointerDown={(event) => {
          if (event.button !== 0) return;
          moved.current = false;
          drag.current = { x: event.clientX, y: event.clientY, rotation };
        }}
        onPointerMove={(event) => {
          if (!drag.current) return;
          const dx = event.clientX - drag.current.x,
            dy = event.clientY - drag.current.y;
          if (Math.abs(dx) + Math.abs(dy) > 5) {
            moved.current = true;
            event.currentTarget.setPointerCapture(event.pointerId);
          }
          setRotation([
            drag.current.rotation[0] + (dx * 0.35) / zoom,
            Math.max(-85, Math.min(85, drag.current.rotation[1] - (dy * 0.35) / zoom)),
          ]);
        }}
        onPointerUp={() => {
          drag.current = null;
        }}
        onPointerCancel={() => {
          drag.current = null;
        }}
      >
        <foreignObject x="0" y="0" width={viewWidth} height="640" pointerEvents="none">
          <canvas
            ref={textureCanvas}
            width={textureWidth}
            height={textureHeight}
            className="earth-texture"
            aria-hidden="true"
          />
        </foreignObject>
        <path className="earth-ocean" d={path({ type: "Sphere" }) ?? ""} />
        <path className="earth-grid" d={path(geoGraticule10()) ?? ""} />
        {countries?.features.map((feature) => {
          const outline = path(feature);
          if (!outline) return null;
          const name = feature.properties.NAME;
          const shown = withLocal(name, feature.properties.NAME_LOCAL);
          return (
            <path
              key={name}
              className="earth-country"
              d={outline}
              role="button"
              tabIndex={disabled ? -1 : 0}
              aria-label={`Explore ${shown}`}
              aria-disabled={disabled}
              onPointerEnter={() => setHovered(shown)}
              onPointerLeave={() => setHovered("")}
              onFocus={() => setHovered(shown)}
              onBlur={() => setHovered("")}
              onClick={() => {
                if (!disabled && !moved.current) onSelect(name);
              }}
              onKeyDown={(event) => {
                if (!disabled && (event.key === "Enter" || event.key === " ")) {
                  event.preventDefault();
                  onSelect(name);
                }
              }}
            >
              <title>{shown}</title>
            </path>
          );
        })}
      </svg>
      <div className="earth-controls">
        <button type="button" aria-label="Rotate Earth west" onClick={() => rotate(-25, 0)}>
          ←
        </button>
        <button
          type="button"
          aria-label="Zoom out Earth"
          onClick={() => setZoom((value) => Math.max(0.8, value / 1.2))}
        >
          −
        </button>
        <span aria-live="polite">
          {error ||
            hovered ||
            (countries ? `${countries.features.length} countries & territories` : "Loading Earth…")}
        </span>
        <button
          type="button"
          aria-label="Zoom in Earth"
          onClick={() => setZoom((value) => Math.min(6, value * 1.2))}
        >
          +
        </button>
        <button type="button" aria-label="Rotate Earth east" onClick={() => rotate(25, 0)}>
          →
        </button>
      </div>
      <a
        className="earth-credit"
        href="https://science.nasa.gov/earth/earth-observatory/the-blue-marble-true-color-global-imagery-at-1km-resolution/"
        target="_blank"
        rel="noopener noreferrer"
      >
        Earth imagery: NASA Blue Marble · historical mosaic
      </a>
    </div>
  );
}
