'use client';
import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Bell } from 'lucide-react';
import { ALERTS_CHANGED, listAlerts, markAlertsRead, type WatchAlert } from '@/lib/watch';

const REFRESH_MS = 5 * 60_000;
/** Fired when the alerts panel opens, so other top-bar popovers can close. */
export const BELL_OPENED = 'sq-bell-opened';

/** Top-bar bell: alerts from watched places (new water, vegetation drop, new built-up…). */
export default function NotificationsBell() {
  const [alerts, setAlerts] = useState<WatchAlert[]>([]);
  const [unread, setUnread] = useState(0);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState('');
  const box = useRef<HTMLDivElement>(null);
  const refresh = useCallback(() => {
    listAlerts()
      .then((value) => {
        setAlerts(value.alerts);
        setUnread(value.unread);
        setError('');
      })
      .catch((cause) => setError(cause instanceof Error ? cause.message : 'Alerts are unavailable.'));
  }, []);
  useEffect(() => {
    refresh();
    const timer = window.setInterval(refresh, REFRESH_MS);
    window.addEventListener(ALERTS_CHANGED, refresh);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener(ALERTS_CHANGED, refresh);
    };
  }, [refresh]);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === 'Escape' : !box.current?.contains(event.target as Node))
        setOpen(false);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', close);
    };
  }, [open]);
  const readAll = () =>
    markAlertsRead()
      .then((value) => {
        setAlerts(value.alerts);
        setUnread(value.unread);
      })
      .catch(() => undefined);
  return (
    <div className="notifications" ref={box}>
      <button
        type="button"
        className="notifications-button"
        aria-label={unread ? `Alerts, ${unread} unread` : 'Alerts'}
        aria-expanded={open}
        onClick={() => {
          setOpen((value) => !value);
          if (!open) {
            refresh();
            window.dispatchEvent(new Event(BELL_OPENED));
          }
        }}
      >
        <Bell size={20} aria-hidden="true" />
        {unread > 0 && <span className="notifications-count">{unread > 9 ? '9+' : unread}</span>}
      </button>
      {open && (
        <section className="notifications-panel" aria-label="Alerts from your watched places">
          <div className="notifications-head">
            <b>Alerts</b>
            {unread > 0 && (
              <button type="button" onClick={() => void readAll()}>
                Mark all read
              </button>
            )}
          </div>
          {error && <p className="api-error">{error}</p>}
          {!error && alerts.length === 0 && (
            <p className="module-note">
              No alerts yet. Watch a place and SatQuery tells you here when a new satellite image shows a change.
            </p>
          )}
          <ul>
            {alerts.map((alert) => (
              <li key={alert.id} className={`alert-${alert.kind}${alert.read ? '' : ' unread'}`}>
                <b>
                  {alert.title} · {alert.place_name}
                </b>
                <span>{alert.message}</span>
                <small>{new Date(alert.created_at).toLocaleString()}</small>
              </li>
            ))}
          </ul>
          <Link href="/places" onClick={() => setOpen(false)}>
            Manage my places →
          </Link>
        </section>
      )}
    </div>
  );
}
