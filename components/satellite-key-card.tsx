"use client";
import { useEffect, useState } from "react";
import { API_URL, apiError, apiFetch } from "@/lib/api";

type KeyStatus = {
  ok: boolean;
  state: string;
  message: string;
  last_success?: string | null;
  last_failure?: string | null;
  last_failure_state?: string | null;
  expires_on?: string | null;
  expires_in_days?: number | null;
  warning?: string | null;
  client_id_hint?: string;
  source?: string;
  updated_at?: string | null;
  updates_enabled?: boolean;
  processing_calls?: number;
  processing_refused?: number;
  last_processing_ok?: string | null;
};

const when = (value?: string | null) => (value ? new Date(value).toLocaleString() : "never");

// Admin: see whether the Copernicus key works and replace it without editing files or restarting.
export default function SatelliteKeyCard() {
  const [status, setStatus] = useState<KeyStatus | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [expires, setExpires] = useState("");

  useEffect(() => {
    let active = true;
    apiFetch(`${API_URL}/api/admin/satellite-key`)
      .then(async (response) => {
        const payload = await response.json().catch(() => null);
        if (!active) return;
        if (!response.ok) {
          setError(apiError(payload, "The key status could not be loaded."));
          return;
        }
        setStatus(payload as KeyStatus);
        setExpires((payload as KeyStatus).expires_on ?? "");
      })
      .catch(() => active && setError("The key status could not be loaded."));
    return () => {
      active = false;
    };
  }, []);

  async function send(path: string, body: object, done: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await apiFetch(`${API_URL}${path}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(payload, "The key could not be saved."));
      setStatus(payload as KeyStatus);
      setExpires((payload as KeyStatus).expires_on ?? "");
      setNotice(done);
      setSecret("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The key could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="module-card key-card" aria-labelledby="key-title">
      <h2 id="key-title">Copernicus satellite key</h2>
      {status && (
        <dl className="key-facts">
          <div><dt>Status</dt><dd className={status.ok ? "key-ok" : /backup provider/i.test(status.message) ? "key-warn" : "key-bad"}>{status.ok ? "Working" : /backup provider/i.test(status.message) ? "Paused, backup source in use" : "Not working"} · {status.message}</dd></div>
          <div><dt>Key in use</dt><dd>{status.client_id_hint || "none"} ({status.source === "admin" ? "saved on this page" : "server settings file"})</dd></div>
          <div><dt>Last worked</dt><dd>{when(status.last_success)}</dd></div>
          {status.last_failure && <div><dt>Last failure</dt><dd>{when(status.last_failure)} ({status.last_failure_state})</dd></div>}
          <div><dt>This month</dt><dd>Satellite processing requests: {status.processing_calls ?? 0} ({status.processing_refused ?? 0} refused) · last picture made {when(status.last_processing_ok)}. SatQuery does not read the remaining allowance; check it in the Copernicus Sentinel Hub dashboard.</dd></div>
          <div><dt>Expires</dt><dd>{status.expires_on ? `${status.expires_on}${status.expires_in_days != null ? ` (${status.expires_in_days} days)` : ""}` : "not set"}</dd></div>
        </dl>
      )}
      {status?.warning && <p className="model-notice" role="note">{status.warning}</p>}
      {error && <p className="api-error" role="alert">{error}</p>}
      {notice && <output className="key-notice">{notice}</output>}
      <details className="key-help">
        <summary>How to get a new key</summary>
        <ol>
          <li>Sign in at dataspace.copernicus.eu and open the Sentinel Hub dashboard → User settings → OAuth clients.</li>
          <li>Create a new OAuth client. Copy its client id and secret (the secret is shown only once) and note its expiry date.</li>
          <li>Paste them below and press Save. SatQuery tests the key with Copernicus first and only saves a key that works.</li>
        </ol>
      </details>
      {status && status.updates_enabled === false ? (
        <p className="model-notice" role="note">
          Saving a key here is switched off because SATQUERY_SECRET_KEY is not set on the server. Set it (any long
          random text) in the hosting secrets once; until then update CDSE_CLIENT_ID / CDSE_CLIENT_SECRET there.
        </p>
      ) : (
        <form
          className="key-form"
          onSubmit={(event) => {
            event.preventDefault();
            void send("/api/admin/satellite-key", { client_id: clientId, client_secret: secret, expires_on: expires || null }, "New key tested and saved. Satellite analyses use it now.");
          }}
        >
          <label>
            Client id
            <input value={clientId} onChange={(e) => setClientId(e.target.value)} autoComplete="off" required minLength={3} />
          </label>
          <label>
            Client secret
            <input type="password" value={secret} onChange={(e) => setSecret(e.target.value)} autoComplete="new-password" required minLength={8} />
          </label>
          <label>
            Expiry date (optional)
            <input type="date" value={expires} onChange={(e) => setExpires(e.target.value)}
              className={expires ? undefined : "expiry-input-empty"} aria-describedby="expiry-help" />
            <span id="expiry-help" className="field-help">
              {expires ? `Key ends on ${expires}.` : "No end date set. Leave empty if the key has no end date."}
            </span>
          </label>
          <div className="key-actions">
            <button type="submit" disabled={busy}>{busy ? "Testing key…" : "Test and save key"}</button>
            <button type="button" disabled={busy} onClick={() => void send("/api/admin/satellite-key/expiry", { expires_on: expires || null }, "Expiry date saved.")}>
              Save expiry date only
            </button>
          </div>
          <p className="key-small">The secret is stored encrypted on the server and is never shown again or sent to any browser.</p>
        </form>
      )}
    </section>
  );
}
