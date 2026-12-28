"use client";
// Leaflet 1.9 ends a zoom animation a quarter of a second after it began. When the map was taken off the page
// in that time (another place was picked), that step read a map that no longer exists and threw
// "Cannot read properties of undefined (reading '_leaflet_pos')". Put this inside a MapContainer: when the map
// leaves the page, a running zoom counts as finished.
import { useEffect } from "react";
import { useMap } from "react-leaflet";

export default function MapSettle() {
  const map = useMap();
  useEffect(
    () => () => {
      (map as unknown as { _animatingZoom: boolean })._animatingZoom = false;
    },
    [map],
  );
  return null;
}
