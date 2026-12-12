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

/** Distance in km between two [lat, lon] points. */
function km(a: [number, number], b: [number, number]) {
  const r = Math.PI / 180;
  const x = (b[1] - a[1]) * r * Math.cos(((a[0] + b[0]) / 2) * r);
  const y = (b[0] - a[0]) * r;
  return Math.sqrt(x * x + y * y) * 6371;
}

/**
 * "Use my location": after the browser's own permission pop-up, finds which
 * city / state / country you are in (worked out on this device from SatQuery's
 * built-in place list; the position is not sent anywhere) and selects it.
 * Then asks whether to also use your exact spot. "No" forgets the coordinates.
 */
export default function UseMyLocation() {
  const { selectBox, resolvePlace, placeOptions, status, bbox } = useSatQuery();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState({ text: '', box: '' });
  const [pending, setPending] = useState<[number, number] | null>(null);
  const setMessage = (text: string, box: readonly number[] = bbox) => setNote({ text, box: box.join(',') });
  const message = note.box === bbox.join(',') ? note.text : '';
  const nearestPlace = (here: [number, number]) => {
    const pick = (kind: 'city' | 'state' | 'country', maxKm: number) =>
      placeOptions
        .filter((option) => option.kind === kind)
        .map((option) => ({ option, d: km(here, option.center) }))
        .filter((item) => item.d <= maxKm)
        .sort((x, y) => x.d - y.d)[0]?.option;
    return pick('city', 60) ?? pick('state', 400) ?? pick('country', 1500);
  };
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
    setPending(null);
    setMessage('Your browser will ask for permission to share your location…');
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setBusy(false);
        const here: [number, number] = [position.coords.latitude, position.coords.longitude];
        const place = nearestPlace(here);
        if (!place) {
          setMessage('Could not tell which city or state you are in. Search for a place instead.');
          return;
        }
        resolvePlace(place.label);
        setPending(here);
        setNote({ text: `You are in or near ${place.label.replace(/ — (country|state\/province|city)$/, '')}. Selected it.`, box: '' });
      },
      (error) => {
        setBusy(false);
        setMessage(locationProblem(error));
      },
      { enableHighAccuracy: false, timeout: 15_000, maximumAge: 300_000 },
    );
  };
  const chooseExact = (yes: boolean) => {
    const here = pending;
    setPending(null);
    if (yes && here) {
      const mine = boxAround(here[0], here[1]);
      selectBox('My location', mine);
      setMessage('Using a box of about 4 km × 4 km around your exact spot. It is not saved unless you watch this place.', mine);
    } else {
      setNote({ text: 'Your exact coordinates were not used and have been forgotten. Only the city or state is selected.', box: '' });
    }
  };
  return (
    <div className="use-my-location">
      <button type="button" onClick={locate} disabled={busy || status === 'searching'}>
        <LocateFixed size={18} aria-hidden="true" /> {busy ? 'Finding you…' : 'Use my location'}
      </button>
      {(note.box === '' ? note.text : message) && (
        <output className="module-note">{note.box === '' ? note.text : message}</output>
      )}
      {pending && (
        <fieldset className="exact-spot-ask">
          <p>Do you also want to use your exact coordinates (a 4 km box around you)?</p>
          <button type="button" className="secondary-button" onClick={() => chooseExact(true)}>Yes, use exact spot</button>
          <button type="button" className="secondary-button" onClick={() => chooseExact(false)}>No, city / state only</button>
        </fieldset>
      )}
    </div>
  );
}
