'use client';
import { useCallback, useEffect, useState } from 'react';
import { Bell, Eye, RefreshCw, Trash2, TrendingDown, TrendingUp } from 'lucide-react';
import { useSatQuery } from '@/components/satquery-provider';
import {
  ALERTS_CHANGED,
  addPlace,
  checkNow,
  deletePlace,
  listAlerts,
  listPlaces,
  markAlertsRead,
  updatePlace,
  type WatchAlert,
  type WatchListing,
  type WatchedPlace,
} from '@/lib/watch';

const STATE_TEXT: Record<string, string> = {
  waiting: 'Waiting for first check',
  ok: 'Checked',
  no_new_scene: 'No new clear image',
  too_cloudy: 'New image too cloudy',
  capped: 'Daily limit reached',
  paused: 'Paused',
  error: 'Will retry',
};

function PlaceRow({
  place,
  listing,
  onChange,
}: {
  place: WatchedPlace;
  listing: WatchListing;
  onChange: (message?: string) => void;
}) {
  const { selectBox, status } = useSatQuery();
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const act = async (name: string, job: () => Promise<string | void>) => {
    setBusy(name);
    setError('');
    try {
      onChange((await job()) || undefined);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Something went wrong.');
    } finally {
      setBusy('');
    }
  };
  const label = (id: string) => listing.questions.find((q) => q.id === id)?.label ?? id;
  return (
    <li className="watched-place">
      <div className="watched-place-head">
        <b>{place.name}</b>
        <span className={`watch-state watch-state-${place.state}`}>{STATE_TEXT[place.state] ?? place.state}</span>
      </div>
      <p className="module-note">{place.message}</p>
      {place.last_checked_at && (
        <p className="watched-checked">Last checked {new Date(place.last_checked_at).toLocaleString()}</p>
      )}
      {Object.keys(place.last_values).length > 0 && (
        <p className="watched-values">
          {Object.entries(place.last_values)
            .map(([id, value]) => `${label(id)} ${value.toFixed(1)}%`)
            .join(' · ')}
          {place.last_scene_date && ` (image of ${place.last_scene_date})`}
        </p>
      )}
      <fieldset className="watch-questions" disabled={Boolean(busy)}>
        <legend>Watch for</legend>
        {listing.questions.map((q) => (
          <label key={q.id}>
            <input
              type="checkbox"
              checked={place.questions.includes(q.id)}
              onChange={(event) => {
                const next = event.target.checked
                  ? [...place.questions, q.id]
                  : place.questions.filter((id) => id !== q.id);
                if (!next.length) return setError('Keep at least one thing to watch.');
                void act('questions', async () => {
                  await updatePlace(place.id, { questions: next });
                });
              }}
            />
            {q.label}
          </label>
        ))}
      </fieldset>
      <div className="watched-place-actions">
        <button type="button" disabled={status === 'searching'} onClick={() => selectBox(place.name, place.bbox)}>
          <Eye size={16} aria-hidden="true" /> Use this area
        </button>
        <button
          type="button"
          disabled={Boolean(busy)}
          onClick={() =>
            void act('check', async () => {
              const result = await checkNow(place.id);
              window.dispatchEvent(new Event(ALERTS_CHANGED));
              return `${place.name}: ${result.message} (${result.checks_left_today} “Check now” left today)`;
            })
          }
        >
          <RefreshCw size={16} aria-hidden="true" className={busy === 'check' ? 'animate-spin' : undefined} />
          {busy === 'check' ? 'Checking…' : 'Check now'}
        </button>
        <button
          type="button"
          className="danger"
          disabled={Boolean(busy)}
          onClick={() => {
            if (window.confirm(`Stop watching “${place.name}” and delete its alerts?`))
              void act('delete', async () => {
                await deletePlace(place.id);
                window.dispatchEvent(new Event(ALERTS_CHANGED));
              });
          }}
        >
          <Trash2 size={16} aria-hidden="true" /> Remove
        </button>
      </div>
      {error && (
        <p className="api-error" role="alert">
          {error}
        </p>
      )}
    </li>
  );
}

const ALERT_ICON: Record<string, typeof Bell> = { rise: TrendingUp, drop: TrendingDown };

/** Every alert for the user's places on the page itself (the bell shows the same list in short). */
function AlertList() {
  const { selectBox, status } = useSatQuery();
  const [alerts, setAlerts] = useState<WatchAlert[] | null>(null);
  const [unread, setUnread] = useState(0);
  const [error, setError] = useState('');
  const [places, setPlaces] = useState<WatchedPlace[]>([]);
  const load = useCallback(() => {
    Promise.all([listAlerts(), listPlaces()])
      .then(([value, listing]) => {
        setAlerts(value.alerts);
        setUnread(value.unread);
        setPlaces(listing.places);
        setError('');
      })
      .catch((cause) => setError(cause instanceof Error ? cause.message : 'Alerts are unavailable right now.'));
  }, []);
  useEffect(() => {
    load();
    window.addEventListener(ALERTS_CHANGED, load);
    return () => window.removeEventListener(ALERTS_CHANGED, load);
  }, [load]);
  const markAll = async () => {
    try {
      const value = await markAlertsRead();
      setAlerts(value.alerts);
      setUnread(value.unread);
      window.dispatchEvent(new Event(ALERTS_CHANGED));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not mark alerts as read.');
    }
  };
  return (
    <section className="watch-alerts" aria-labelledby="watch-alerts-heading">
      <div className="watch-alerts-head">
        <h2 id="watch-alerts-heading">
          <Bell size={20} aria-hidden="true" /> Alerts {unread > 0 && <span className="watch-unread">{unread} new</span>}
        </h2>
        {unread > 0 && <button type="button" onClick={() => void markAll()}>Mark all as read</button>}
      </div>
      {error && <p className="api-error" role="alert">{error}</p>}
      {alerts === null && !error && <p className="module-note">Loading alerts…</p>}
      {alerts?.length === 0 && (
        <p className="module-note">No alerts yet. When a watched place gets a new clear image and water, greenery or built-up land changes, the alert shows here and on the bell.</p>
      )}
      {alerts && alerts.length > 0 && (
        <ul className="watch-alert-list">
          {alerts.map((alert) => {
            const Icon = ALERT_ICON[alert.kind] ?? Bell;
            const place = places.find((item) => item.id === alert.place_id);
            return (
              <li key={alert.id} className={`watch-alert alert-${alert.kind}${alert.read ? '' : ' unread'}`}>
                <Icon size={22} aria-hidden="true" />
                <div>
                  <b>{alert.title}</b>
                  <span>{alert.place_name} · image of {alert.scene_date}</span>
                  <p>{alert.message}</p>
                  <small>{new Date(alert.created_at).toLocaleString()}</small>
                </div>
                {place && (
                  <button type="button" disabled={status === 'searching'} onClick={() => selectBox(place.name, place.bbox)}>
                    Show area
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/** "My places": save the selected area and choose what to watch for. */
export default function WatchPlaces() {
  const { bbox, place, hasSelectedLocation } = useSatQuery();
  const [listing, setListing] = useState<WatchListing | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [name, setName] = useState('');
  const [questions, setQuestions] = useState<string[]>(['water', 'vegetation', 'built_up']);
  const [saving, setSaving] = useState(false);
  const refresh = useCallback((message?: string) => {
    if (message) setNotice(message);
    listPlaces()
      .then((value) => {
        setListing(value);
        setError('');
      })
      .catch((cause) => setError(cause instanceof Error ? cause.message : 'Watched places are unavailable.'));
  }, []);
  useEffect(() => {
    let active = true;
    listPlaces()
      .then((value) => active && setListing(value))
      .catch((cause) => active && setError(cause instanceof Error ? cause.message : 'Watched places are unavailable.'));
    return () => {
      active = false;
    };
  }, []);
  const span = Math.max(bbox[2] - bbox[0], bbox[3] - bbox[1]);
  const tooBig = listing ? span > listing.max_box_degrees : false;
  const full = listing ? listing.places.length >= listing.max_places : false;
  const save = async () => {
    setSaving(true);
    setError('');
    try {
      const saved = await addPlace({ name: name.trim() || place || 'My place', bbox, questions });
      setName('');
      refresh(`Now watching “${saved.name}”. It is checked about once a day when a new clear image exists.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'This place could not be saved.');
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="watch-places">
      {listing?.pause.paused && (
        <p className="model-notice" role="note">
          <b>Watching is paused</b> until {new Date(listing.pause.until ?? '').toLocaleString()}. {listing.pause.reason}
        </p>
      )}
      <section className="watch-add" aria-labelledby="watch-add-heading">
        <h2 id="watch-add-heading">Watch the selected area</h2>
        {!hasSelectedLocation ? (
          <p className="module-note">Pick an area above (or press “Use my location”) first.</p>
        ) : (
          <>
            <label className="watch-name">
              <span>Name</span>
              <input
                value={name}
                maxLength={80}
                placeholder={place || 'My place'}
                onChange={(event) => setName(event.target.value)}
              />
            </label>
            <fieldset className="watch-questions">
              <legend>Watch for</legend>
              {(listing?.questions ?? []).map((q) => (
                <label key={q.id}>
                  <input
                    type="checkbox"
                    checked={questions.includes(q.id)}
                    onChange={(event) =>
                      setQuestions((current) =>
                        event.target.checked ? [...current, q.id] : current.filter((id) => id !== q.id),
                      )
                    }
                  />
                  {q.label}
                </label>
              ))}
            </fieldset>
            {tooBig && (
              <p className="api-error" role="alert">
                This area is too big to watch (keep it under about 55 km per side). Zoom in, pick a city, or use “Use
                my location”.
              </p>
            )}
            <button
              type="button"
              className="run-button"
              disabled={saving || tooBig || full || !questions.length || !listing}
              onClick={() => void save()}
            >
              {saving ? 'Saving…' : full ? `You already watch ${listing?.max_places} places` : 'Watch this place'}
            </button>
          </>
        )}
      </section>
      {notice && (
        <output className="module-note">{notice}</output>
      )}
      {error && (
        <p className="api-error" role="alert">
          {error}
        </p>
      )}
      <section aria-labelledby="watch-list-heading">
        <h2 id="watch-list-heading">
          My places {listing && `(${listing.places.length} of ${listing.max_places})`}
        </h2>
        {listing && listing.places.length === 0 && <p className="module-note">You are not watching any places yet.</p>}
        <ul className="watched-list">
          {listing?.places.map((item) => (
            <PlaceRow key={item.id} place={item} listing={listing} onChange={refresh} />
          ))}
        </ul>
      </section>
      <AlertList />
    </div>
  );
}
