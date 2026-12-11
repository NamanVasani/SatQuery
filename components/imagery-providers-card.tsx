"use client";
import { ArrowDown, ArrowUp } from "lucide-react";
import { useEffect, useState } from "react";
import { API_URL, apiError, apiFetch } from "@/lib/api";

type Settings = { order: string[]; force: string | null; labels: Record<string, string> };

// Admin: which imagery provider is tried first, or force one (e.g. while Copernicus quota is used up).
export default function ImageryProvidersCard() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    apiFetch(`${API_URL}/api/admin/imagery-providers`)
      .then(async (response) => {
        const payload = await response.json().catch(() => null);
        if (!active) return;
        if (response.ok) setSettings(payload as Settings);
        else setError(apiError(payload, "Provider settings could not be loaded."));
      })
      .catch(() => active && setError("Provider settings could not be loaded."));
    return () => {
      active = false;
    };
  }, []);

  async function save(order: string[], force: string | null) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await apiFetch(`${API_URL}/api/admin/imagery-providers`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ order, force }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) throw new Error(apiError(payload, "Provider settings could not be saved."));
      setSettings(payload as Settings);
      setNotice("Saved. New analyses use this order.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Provider settings could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  const move = (index: number, step: number) => {
    if (!settings) return;
    const order = [...settings.order];
    const [item] = order.splice(index, 1);
    order.splice(index + step, 0, item);
    void save(order, settings.force);
  };

  return (
    <section className="module-card key-card" aria-labelledby="providers-title">
      <h2 id="providers-title">Imagery providers</h2>
      <p>
        SatQuery tries these in order. If Copernicus cannot make a picture (quota used up, key problem or outage), the
        same free Copernicus Sentinel data is read from the next provider automatically.
      </p>
      {error && <p role="alert">{error}</p>}
      {notice && <output>{notice}</output>}
      {settings && (
        <>
          <ol className="provider-order">
            {settings.order.map((name, index) => (
              <li key={name}>
                <span>{settings.labels[name] ?? name}</span>
                <button type="button" disabled={busy || index === 0} onClick={() => move(index, -1)} aria-label={`Move ${settings.labels[name]} up`} className="order-button"><ArrowUp size={18} aria-hidden="true" /> Move up</button>
                <button type="button" disabled={busy || index === settings.order.length - 1} onClick={() => move(index, 1)} aria-label={`Move ${settings.labels[name]} down`} className="order-button"><ArrowDown size={18} aria-hidden="true" /> Move down</button>
              </li>
            ))}
          </ol>
          <label>
            Use only{" "}
            <select value={settings.force ?? ""} disabled={busy} onChange={(event) => void save(settings.order, event.target.value || null)}>
              <option value="">Automatic (order above)</option>
              {settings.order.map((name) => (
                <option key={name} value={name}>{settings.labels[name] ?? name}</option>
              ))}
            </select>
          </label>
        </>
      )}
    </section>
  );
}
