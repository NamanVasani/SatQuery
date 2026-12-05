"use client";
// oxlint-disable jsx-a11y/prefer-tag-over-role -- Interactive SVG paths cannot be HTML buttons.

import { useEffect, useMemo, useRef, useState } from "react";
import { geoGraticule10, geoOrthographic, geoPath } from "d3-geo";
import type { FeatureCollection, Geometry } from "geojson";
import { createTextureSampler } from "@/lib/earth-texture";
import { usePrefersReducedMotion } from "@/hooks/use-reduced-motion";

/** Idle spin speed. Slow enough to read country names while it turns. */
const SPIN_DEGREES_PER_SECOND = 4;
/** Resume the idle spin this long after the last user interaction. */
const RESUME_AFTER_MS = 5_000;
/** Longitude is periodic, so wrapping it is visually seamless. */
const wrapLongitude = (value: number) => ((((value + 180) % 360) + 360) % 360) - 180;
const easeInOut = (t: number) => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2);

export default function EarthGlobe({
  onSelect,
  disabled,
}: {
  onSelect: (country: string) => void;
  disabled: boolean;
}) {
  const [countries, setCountries] = useState<FeatureCollection<Geometry, { NAME: string }> | null>(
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
  const reducedMotion = usePrefersReducedMotion();
  const hovering = useRef(false);
  const lastInteraction = useRef(0);
  const tween = useRef<number | null>(null);
  const noteInteraction = () => {
    lastInteraction.current = performance.now();
  };
  useEffect(() => {
    const controller = new AbortController();
    fetch("/data/countries.geojson", { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error();
        return response.json();
      })
      .then((data) => setCountries(data as FeatureCollection<Geometry, { NAME: string }>))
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
      lastInteraction.current = performance.now();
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
  // The expensive inverse projection only depends on tilt, zoom and size, so a
  // pure longitude spin redraws the imagery with a cheap lookup every frame.
  const tilt = rotation[1];
  const sampler = useMemo(() => {
    const width = Math.round((textureHeight * viewWidth) / 640);
    const base = geoOrthographic().translate([viewWidth / 2, 320]).scale(280 * zoom).rotate([0, tilt]).precision(0.8);
    return { width, render: createTextureSampler(base, width, textureHeight, viewWidth, 640) };
  }, [tilt, zoom, viewWidth, textureHeight]);
  useEffect(() => {
    const context = textureCanvas.current?.getContext("2d");
    if (!texture || !context) return;
    context.putImageData(
      new ImageData(sampler.render(texture, rotation[0]), sampler.width, textureHeight),
      0,
      0,
    );
  }, [texture, sampler, rotation, textureHeight]);
  // Idle spin: time-based (no speed change when frames drop), paused while the
  // user hovers, drags, or recently interacted, and off for reduced motion.
  useEffect(() => {
    if (reducedMotion) return;
    let frame = 0;
    let previous = performance.now();
    const step = (now: number) => {
      // Clamp so a background tab or a long frame never causes a visible jump.
      const elapsed = Math.min(now - previous, 50);
      previous = now;
      const idle =
        !drag.current &&
        !hovering.current &&
        tween.current === null &&
        !document.hidden &&
        now - lastInteraction.current > RESUME_AFTER_MS;
      if (idle) setRotation(([x, y]) => [wrapLongitude(x + (SPIN_DEGREES_PER_SECOND * elapsed) / 1000), y]);
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [reducedMotion]);
  useEffect(() => () => {
    if (tween.current !== null) cancelAnimationFrame(tween.current);
  }, []);
  const path = geoPath(projection);
  const textureWidth = Math.round((textureHeight * viewWidth) / 640);
  const rotate = (longitude: number, latitude: number) => {
    noteInteraction();
    if (tween.current !== null) cancelAnimationFrame(tween.current);
    const clampTilt = (y: number) => Math.max(-85, Math.min(85, y));
    if (reducedMotion) {
      tween.current = null;
      setRotation(([x, y]) => [wrapLongitude(x + longitude), clampTilt(y + latitude)]);
      return;
    }
    const [startX, startY] = rotation;
    const started = performance.now();
    const step = (now: number) => {
      const t = Math.min(1, (now - started) / 450);
      const k = easeInOut(t);
      setRotation([wrapLongitude(startX + longitude * k), clampTilt(startY + latitude * k)]);
      if (t < 1) tween.current = requestAnimationFrame(step);
      else {
        tween.current = null;
        noteInteraction();
      }
    };
    tween.current = requestAnimationFrame(step);
  };
  return (
    <div className="earth-globe">
      <header>
        <span>EXPLORE EARTH</span>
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
        onPointerEnter={() => {
          hovering.current = true;
        }}
        onPointerLeave={() => {
          hovering.current = false;
          noteInteraction();
        }}
        onPointerDown={(event) => {
          if (event.button !== 0) return;
          noteInteraction();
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
          noteInteraction();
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
          return (
            <path
              key={name}
              className="earth-country"
              d={outline}
              role="button"
              tabIndex={disabled ? -1 : 0}
              aria-label={`Explore ${name}`}
              aria-disabled={disabled}
              onPointerEnter={() => setHovered(name)}
              onPointerLeave={() => setHovered("")}
              onFocus={() => setHovered(name)}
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
              <title>{name}</title>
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
          onClick={() => {
            noteInteraction();
            setZoom((value) => Math.max(0.8, value / 1.2));
          }}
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
          onClick={() => {
            noteInteraction();
            setZoom((value) => Math.min(6, value * 1.2));
          }}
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
