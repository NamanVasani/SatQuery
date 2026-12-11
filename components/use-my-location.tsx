'use client';
import { useState } from 'react';
import { LocateFixed } from 'lucide-react';
import { useSatQuery } from '@/components/satquery-provider';

/** Half-width of the box around the user, in km (box is about 4 km × 4 km). */
const HALF_KM = 2;

export function boxAround(latitude: number, longitude: number, halfKm = HALF_KM): [number, number, number, number] {
  const dLat = halfKm / 111.32;
  const dLon = halfKm / (111.32 * Math.max(0.2, Math.cos((latitude * Math.PI) / 180)));
  const round = (value: number) => Math.round(value * 1e5) / 1e5;
  return [
    round(Math.max(-180, longitude - dLon)),
    round(Math.max(-90, latitude - dLat)),
    round(Math.min(180, longitude + dLon)),
    round(Math.min(90, latitude + dLat)),
  ];
}

export function locationProblem(error: { code: number } | null): string {
  if (!error) return '';
  if (error.code === 1)
    return 'Location permission was denied. Allow location for this site in your browser settings, or search for a place instead.';
  if (error.code === 3) return 'Finding your location took too long. Try again, or search for a place instead.';
  return 'Your location is not available right now (no GPS or Wi-Fi position). Search for a place instead.';
}

/**
 * "Use my location": asks the browser for the position once, makes a ~4 km box
 * around it and selects it. The position stays in this browser tab; it is only
 * stored if you save the box as a watched place.
 */
export default function UseMyLocation() {
  const { selectBox, status, bbox } = useSatQuery();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState({ text: '', box: '' });
  // A message belongs to the box it was written for: once another place is picked or saved, it goes away.
  const setMessage = (text: string, box: readonly number[] = bbox) => setNote({ text, box: box.join(',') });
  const message = note.box === bbox.join(',') ? note.text : '';
  const locate = () => {
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      setMessage('This browser cannot share a location. Search for a place instead.');
      return;
    }
    if (!window.isSecureContext) {
      setMessage('Location needs a secure (https://) page. Open SatQuery over https, or search for a place instead.');
      return;
    }
    setBusy(true);
    setMessage('Asking your browser for your location…');
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setBusy(false);
        const { latitude, longitude } = position.coords;
        const mine = boxAround(latitude, longitude);
        selectBox('My location', mine);
        setMessage(
          'Selected a box of about 4 km × 4 km around you. Your location is not saved unless you watch this place.',
          mine,
        );
      },
      (error) => {
        setBusy(false);
        setMessage(locationProblem(error));
      },
      { enableHighAccuracy: false, timeout: 15_000, maximumAge: 300_000 },
    );
  };
  return (
    <div className="use-my-location">
      <button type="button" onClick={locate} disabled={busy || status === 'searching'}>
        <LocateFixed size={18} aria-hidden="true" /> {busy ? 'Finding you…' : 'Use my location'}
      </button>
      {message && (
        <output className="module-note">{message}</output>
      )}
    </div>
  );
}
