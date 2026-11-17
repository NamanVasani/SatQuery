'use client';
import { useSatQuery } from '@/components/satquery-provider';
import { HISTORY_LIMIT } from '@/lib/report-history';

const MODE_NAMES: Record<string, string> = {
  current: 'Optical analysis',
  change: 'Historical change',
  sar: 'SAR radar',
  landcover: 'DL land cover',
};

export default function ReportHistory() {
  const { history, historyStorageError, openSavedReport, removeSavedReport, downloadSavedReport, status } =
    useSatQuery();
  return (
    <section className="module-card report-history" aria-labelledby="history-heading">
      <h2 id="history-heading">Saved history</h2>
      <p className="module-note">
        Completed runs are saved automatically in this browser (newest {HISTORY_LIMIT}). They survive
        refreshes and restarts, but stay on this computer only.
      </p>
      {historyStorageError && <p className="api-error" role="alert">{historyStorageError}</p>}
      {history.length === 0 ? (
        <p className="module-note">No saved runs yet. Run any analysis module and it will appear here.</p>
      ) : (
        <ul>
          {history.map((entry) => (
            <li key={entry.id}>
              <div>
                <strong>{MODE_NAMES[entry.mode] ?? entry.mode} · {entry.place}</strong>
                <span>{new Date(entry.saved_at).toLocaleString()}</span>
                <p>{entry.summary}</p>
              </div>
              <div className="report-history-actions">
                <button type="button" disabled={status === 'searching'} onClick={() => void openSavedReport(entry.id)}>Open</button>
                <button type="button" onClick={() => void downloadSavedReport(entry.id)}>Download</button>
                <button type="button" onClick={() => { if (window.confirm('Delete this saved run?')) void removeSavedReport(entry.id); }}>Delete</button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
