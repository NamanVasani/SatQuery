'use client';
import { plainAnswer, plainLimitations } from "@/lib/plain-text";
import { useCallback, useEffect, useRef, useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Download, FolderOpen, Trash2 } from 'lucide-react';
import { EvidenceImage } from '@/components/evidence-panel';
import BeforeAfterSlider from '@/components/before-after-slider';
import { useSatQuery } from '@/components/satquery-provider';
import {
  deleteReport,
  downloadReportPdf,
  getReport,
  listReports,
  reportsAreLocal,
  loadThumbnail,
  type ReportChart,
  type ReportSummary,
  type SavedReport,
} from '@/lib/reports';

const COLOURS = ['#246bfe', '#10b981', '#f59e0b', '#ef4444', '#0ea5e9', '#84cc16'];

function MiniChart({ chart }: { chart: ReportChart }) {
  const max = Math.max(...chart.bars.map((bar) => Math.abs(bar.value)), 0.0001);
  return (
    <svg className="report-mini-chart" viewBox="0 0 64 40" aria-hidden="true">
      {chart.bars.slice(0, 6).map((bar, i, all) => {
        const width = 56 / all.length - 3;
        const height = Math.max(1.5, (34 * Math.abs(bar.value)) / max);
        return <rect key={bar.label} x={4 + i * (56 / all.length)} y={37 - height} width={width} height={height} rx={1.5} fill={COLOURS[i % COLOURS.length]} />;
      })}
    </svg>
  );
}

function Thumbnail({ id, name }: { id: string; name: string }) {
  const [src, setSrc] = useState('');
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    let url = '';
    loadThumbnail(id, name)
      .then((value) => { url = value; if (active) setSrc(value); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; if (url.startsWith('blob:')) URL.revokeObjectURL(url); };
  }, [id, name]);
  if (failed) return <span className="report-thumb-missing" title={name}>No picture</span>;
  // eslint-disable-next-line @next/next/no-img-element
  return src ? <img src={src} alt={name} title={name} /> : <span className="report-thumb-missing" aria-label={`Loading ${name}`} />;
}

export function ReportChartView({ chart }: { chart: ReportChart }) {
  const data = chart.bars.map((bar, i) => ({ ...bar, fill: COLOURS[i % COLOURS.length] }));
  return (
    <div className="chart-card">
      <div className="chart-card-title">{chart.title}{chart.unit.trim() ? ` (${chart.unit.trim()})` : ''}</div>
      <div style={{ width: '100%', height: 170 }}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 10, right: 10, left: 0, bottom: 5 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--sq-border)" />
            <XAxis dataKey="label" tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />
            <YAxis tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />
            <Tooltip formatter={(value) => [`${String(value)}${chart.unit}`, chart.title]} contentStyle={{ fontSize: '15px', borderRadius: '4px', background: 'var(--sq-surface)', border: '1px solid var(--sq-border)', color: 'var(--sq-text)' }} />
            <Bar dataKey="value" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function ReportView({ report, onClose }: { report: SavedReport; onClose: () => void }) {
  return (
    <section className="module-card result-panel report-view" aria-labelledby="open-report-heading">
      <div className="report-view-header">
        <div>
          <p className="panel-eyebrow">{report.module.charAt(0).toUpperCase() + report.module.slice(1)}</p>
          <h2 id="open-report-heading">{report.question}</h2>
          <span className="module-note">{new Date(report.created_at).toLocaleString()} · {report.area}</span>
        </div>
        <button type="button" onClick={onClose}>Close</button>
      </div>
      <div className="answer-card verified">
        <p>Answer</p>
        <h2>{plainAnswer(report.answer)}</h2>
        {report.details.map((line) => <span key={line}>{plainAnswer(line)}</span>)}
      </div>
      {(() => {
        const names = Object.keys(report.images);
        const before = names.find((name) => /^before \(/i.test(name));
        const after = names.find((name) => /^after \(/i.test(name));
        const date = (name: string) => name.replace(/^(before|after) \((.*)\)$/i, '$2');
        return before && after ? (
          <BeforeAfterSlider beforeSrc={report.images[before]} afterSrc={report.images[after]} beforeDate={date(before)} afterDate={date(after)} />
        ) : null;
      })()}
      {Object.keys(report.images).length > 0 && (
        <div className="comparison-images">
          {Object.entries(report.images).map(([name, src]) => (
            <div className="result-image" key={name}>
              <EvidenceImage src={src} alt={name} />
              <div className="image-caption">{name.charAt(0).toUpperCase() + name.slice(1)}</div>
            </div>
          ))}
        </div>
      )}
      {report.charts.length > 0 && (
        <div className="chart-section">
          <div className="chart-grid">
            {report.charts.map((chart) => <ReportChartView key={chart.title} chart={chart} />)}
          </div>
        </div>
      )}
      {report.limitations.length > 0 && (
        <div className="report-limitations">
          <b>Limitations</b>
          <ul>{plainLimitations(report.limitations).map((line) => <li key={line}>{line}</li>)}</ul>
        </div>
      )}
      {report.credits.length > 0 && <p className="module-note">Data sources: {report.credits.join(' ')}</p>}
    </section>
  );
}

export default function ReportHistory() {
  const { status, completedAt } = useSatQuery();
  const [reports, setReports] = useState<ReportSummary[] | null>(null);
  const [opened, setOpened] = useState<SavedReport | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const viewRef = useRef<HTMLDivElement>(null);
  const refresh = useCallback(() => listReports().then(setReports).catch((cause) => { setReports([]); setError(cause instanceof Error ? cause.message : 'Your reports could not be loaded.'); }), []);
  // Reload when a run finishes (it is saved a moment later).
  useEffect(() => { void refresh(); const timer = window.setTimeout(() => void refresh(), 2500); return () => window.clearTimeout(timer); }, [refresh, completedAt]);
  const act = async (id: string, work: () => Promise<void>) => {
    setBusy(id); setError('');
    try { await work(); } catch (cause) { setError(cause instanceof Error ? cause.message : 'Something went wrong. Try again.'); } finally { setBusy(''); }
  };
  return (
    <div className="layout-a-grid reports-layout">
      <section className="module-card report-history" aria-labelledby="history-heading">
        <h2 id="history-heading">Your analyses</h2>
        <p className="module-note">
          {reportsAreLocal()
            ? 'Demo mode: reports are kept only in this browser tab and disappear when you close it.'
            : 'Every analysis you run is saved here automatically. Only you can see your reports.'}
        </p>
        {error && <p className="api-error" role="alert">{error}</p>}
        {reports === null ? (
          <p className="module-note">Loading your reports…</p>
        ) : reports.length === 0 ? (
          <p className="module-note report-empty">No reports yet. Run any analysis and it will appear here.</p>
        ) : (
          <ul>
            {reports.map((entry) => (
              <li key={entry.id}>
                <div>
                  <strong>{entry.module}</strong>
                  <span>{new Date(entry.created_at).toLocaleString()} · {entry.area}</span>
                  <p className="report-question">{entry.question}</p>
                  <p>{plainAnswer(entry.answer)}</p>
                  {(entry.images.length > 0 || entry.charts.length > 0) && (
                    <div className="report-thumbs">
                      {entry.images.slice(0, 4).map((name) => <Thumbnail key={name} id={entry.id} name={name} />)}
                      {entry.charts.map((chart) => <span key={chart.title} className="report-mini-chart-wrap" title={`${chart.title} graph`}><MiniChart chart={chart} /></span>)}
                    </div>
                  )}
                </div>
                <div className="report-history-actions">
                  <button type="button" disabled={status === 'searching' || busy === entry.id} onClick={() => void act(entry.id, async () => { setOpened(await getReport(entry.id)); viewRef.current?.scrollIntoView({ behavior: 'smooth' }); })}>
                    <FolderOpen size={13} /> Open
                  </button>
                  <button type="button" disabled={busy === entry.id} onClick={() => void act(entry.id, () => downloadReportPdf(entry.id))}>
                    <Download size={13} /> Download PDF
                  </button>
                  <button type="button" disabled={busy === entry.id} onClick={() => {
                    if (!window.confirm('Delete this report? This cannot be undone.')) return;
                    void act(entry.id, async () => { await deleteReport(entry.id); if (opened?.id === entry.id) setOpened(null); await refresh(); });
                  }}>
                    <Trash2 size={13} /> Delete
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
      <div ref={viewRef} className="layout-a-result">
        {opened ? (
          <ReportView report={opened} onClose={() => setOpened(null)} />
        ) : (
          <section className="module-card">
            <h2>Open report</h2>
            <div className="module-empty">
              <p>No report open.</p>
              <span>Press “Open” on any analysis in the list to see its answer, images and graphs here.</span>
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
