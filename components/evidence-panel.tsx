'use client';
import { landcoverModelDates } from "@/lib/landcover-dates";
import Image from 'next/image';
import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import dynamic from 'next/dynamic';
import { BarChart2, PieChart as PieIcon, Activity } from 'lucide-react';
import {
  ResponsiveContainer,
  PieChart,
  Pie,
  BarChart,
  Bar,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  Legend,
  CartesianGrid,
} from 'recharts';
import { useSatQuery } from '@/components/satquery-provider';
import { Dialog, DialogContent, DialogTitle, DialogDescription } from '@/components/ui/dialog';
import BeforeAfterSlider from '@/components/before-after-slider';
import RunProgress from '@/components/run-progress';
import { ImageLoading, PreviewPicture } from '@/components/preview-picture';
import type { AnalysisMode } from '@/lib/modules';
import { plainAnswer, plainLimitations } from '@/lib/plain-text';
import { isHighlightIndex } from '@/lib/questions';
import { isLightServer } from '@/lib/ready';
import { useReadyOnly } from '@/components/ready-places';
import { ANALYSIS_ROUTES } from '@/lib/modules';
import { changeGlance, formatKm2, opticalGlance } from '@/lib/result-summary';
import { landcoverHeadline, landcoverMeaning, landcoverTrustNote } from '@/lib/run-progress';

// Leaflet needs the browser, so the deep-zoom viewer loads only on the client.
const ZoomMap = dynamic(() => import('@/components/zoom-map'), { ssr: false, loading: () => <ImageLoading text="Loading zoom viewer…" /> });
type BBox4 = [number, number, number, number];

const INDEX_NAMES = { ndvi: 'Vegetation', ndwi: 'Surface water', ndbi: 'Built-up', mndwi: 'Open water', ndmi: 'Leaf moisture', bsi: 'Bare soil' } as const;
// Colour key for the highlight pictures (matches the Copernicus evalscripts in backend/app/cdse.py).
const HIGHLIGHT_KEY: Record<'ndvi' | 'ndwi' | 'ndbi' | 'ndmi' | 'mndwi' | 'bsi', { from: string; to: string; label: string }> = {
  ndvi: { from: '#59bf1f', to: '#00ff00', label: 'Vegetation: light to bright green = more plants' },
  ndwi: { from: '#0d73d9', to: '#00ccff', label: 'Water: darker to brighter blue = clearer water' },
  ndbi: { from: '#eb8519', to: '#ff4200', label: 'Built-up signal: orange to red-orange = stronger. Bare sand can also show here' },
  ndmi: { from: '#f2c200', to: '#b35900', label: 'Dry plants: yellow to brown = drier' },
  mndwi: { from: '#1a8cff', to: '#00e5ff', label: 'Open water: blue to cyan = clearer water' },
  bsi: { from: '#d9a066', to: '#a0421c', label: 'Bare soil: tan to red-brown = barer' },
};

/** The light server keeps its photos as JPEG; everything else is PNG. */
const pictureEnding = (src: string) => (isLightServer() && !src.startsWith('data:image/png') ? 'jpg' : 'png');

export function HighlightLegend({ index }: { index: string }) {
  const key = HIGHLIGHT_KEY[index as keyof typeof HIGHLIGHT_KEY];
  if (!key) return null;
  return (
    <ul className="highlight-legend" aria-label="Colour key">
      <li><i style={{ background: `linear-gradient(90deg, ${key.from}, ${key.to})` }} /> {key.label}</li>
      <li><i className="highlight-legend-dim" /> Dimmed natural colour: everything else</li>
    </ul>
  );
}

const INDEX_COLORS: Record<keyof typeof INDEX_NAMES, string> = { ndvi: '#10b981', ndwi: '#0ea5e9', ndbi: '#f97316', mndwi: '#0284c7', ndmi: '#65a30d', bsi: '#b45309' };

export function EvidenceImage({ src, alt, slot, bbox, overlay }: { src?: string; alt: string; slot?: 'image' | 'before' | 'after' | 'evidence' | 'beforeEvidence' | 'afterEvidence'; bbox?: BBox4; overlay?: { src?: string; label: string } }) {
  const { imageErrors, retryImage, loadHdImage, previews } = useSatQuery();
  const [failed, setFailed] = useState(false);
  // A Full HD PNG takes a moment to decode: keep the preview (or a loading shimmer) on top until it shows.
  const [shown, setShown] = useState(false);
  const [retry, setRetry] = useState(0);
  const trigger = useRef<HTMLButtonElement>(null);
  // A picture already decoded before React attached onLoad (cache, quick data URI) counts as shown.
  useEffect(() => {
    const img = trigger.current?.querySelector('img');
    if (img?.complete && img.naturalWidth > 0) setShown(true);
  }, [src, retry]);
  const [open, setOpen] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const drag = useRef<{ x: number; y: number } | null>(null);
  const error = slot ? imageErrors[slot] : undefined;
  const reset = () => { setZoom(1); setPan({ x: 0, y: 0 }); };
  if (failed || error) return (
    <div className="image-failure" role="alert">
      <p>{error || 'Image could not be displayed.'} The answer below is still available.</p>
      <button type="button" onClick={() => {
        setFailed(false); setRetry(value => value + 1);
        if (slot) retryImage(slot);
      }}>Try again</button>
    </div>
  );
  if (!src) {
    const preview = slot ? previews[slot] : undefined;
    return preview ? <PreviewPicture src={preview} alt={alt} /> : <ImageLoading />;
  }
  const waitingPreview = slot ? previews[slot] : undefined;
  return (
    <Dialog open={open} onOpenChange={value => { setOpen(value); reset(); }}>
      <button ref={trigger} type="button" className="evidence-image-trigger" aria-label={`Inspect ${alt}`} onClick={() => setOpen(true)}>
        <Image key={`${src}-${retry}`} src={src} alt={alt} fill unoptimized style={{ objectFit: "contain" }} onLoad={() => setShown(true)} onError={() => setFailed(true)} />
      </button>
      {!shown && (
        <div className="image-decoding" aria-hidden="true">
          {waitingPreview ? <PreviewPicture src={waitingPreview} alt={alt} /> : <ImageLoading text="Showing the Full HD picture…" />}
        </div>
      )}
      <DialogContent className="image-lightbox">
        <DialogTitle>{alt}</DialogTitle>
        {bbox ? (
          <>
            <DialogDescription>The picture sits on the map at its real place. Scroll or use + / − to zoom in until you see single 10 m satellite pixels; drag to move.</DialogDescription>
            <div className="lightbox-controls"><a href={src} download={`satquery-${slot ?? 'evidence'}.${pictureEnding(src)}`}>Download picture</a></div>
            <ZoomMap bbox={bbox} src={src} alt={alt} overlay={overlay?.src ? { src: overlay.src, label: overlay.label } : undefined}
              loadHd={slot ? () => loadHdImage(slot) : undefined}
              loadOverlayHd={slot === 'image' ? () => loadHdImage('evidence') : slot === 'before' ? () => loadHdImage('beforeEvidence') : slot === 'after' ? () => loadHdImage('afterEvidence') : undefined} />
          </>
        ) : (
          <>
        <DialogDescription>Drag to move the picture. Zoom in (buttons or mouse wheel) to look closer.</DialogDescription>
          <div className="lightbox-controls">
            <button type="button" onClick={() => setZoom(value => Math.max(1, value - 0.5))} disabled={zoom <= 1}>Zoom out</button>
            <span aria-live="polite">{Math.round(zoom * 100)}%</span>
            <button type="button" onClick={() => setZoom(value => Math.min(8, value + 0.5))} disabled={zoom >= 8}>Zoom in</button>
            <button type="button" onClick={reset}>Reset</button>
            <a href={src} download={`satquery-${slot ?? 'evidence'}.${pictureEnding(src)}`}>Download picture</a>
          </div>
          <button type="button" className="lightbox-viewport" aria-label="Image viewport; use arrow keys or drag to pan"
            onKeyDown={event => {
              const directions: Record<string, [number, number]> = { ArrowLeft: [30, 0], ArrowRight: [-30, 0], ArrowUp: [0, 30], ArrowDown: [0, -30] };
              const delta = directions[event.key];
              if (delta) { event.preventDefault(); setPan(value => ({ x: value.x + delta[0], y: value.y + delta[1] })); }
            }}
            onPointerDown={event => { event.currentTarget.setPointerCapture(event.pointerId); drag.current = { x: event.clientX, y: event.clientY }; }}
            onPointerMove={event => {
              if (!drag.current) return;
              const dx = event.clientX - drag.current.x, dy = event.clientY - drag.current.y;
              setPan(value => ({ x: value.x + dx, y: value.y + dy }));
              drag.current = { x: event.clientX, y: event.clientY };
            }}
            onWheel={event => { setZoom(value => Math.min(8, Math.max(1, value + (event.deltaY < 0 ? 0.5 : -0.5)))); }}
            onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}>
            <Image src={src} alt={alt} width={1024} height={1024} unoptimized draggable={false}
              className={zoom >= 2 ? 'crisp' : undefined}
              style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }} />
          </button>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

const MODEL_GROUP_NAMES = ['Other land', 'Built-up', 'Trees and shrubs', 'Water'];

function WorldCoverReferenceCard({
  analysis,
}: {
  analysis: {
    classes: Array<{ fraction: number }>;
    scene?: { datetime: string } | null;
    provenance?: { sources?: Array<{ datetime: string }> } | null;
    reference?: {
      source: string; source_url: string; year: number; valid_fraction: number;
      classes: Array<{ code: number; name: string; color: string; fraction: number }>;
      group_fractions: number[]; model_agreement: number | null; note: string;
    } | null;
  };
}) {
  const ref = analysis.reference;
  if (!ref) return null;
  const date = landcoverModelDates(analysis);
  return (
    <div className="worldcover-reference">
      <h3>Check against the official ESA WorldCover map ({ref.year}, 10 m)</h3>
      <ul className="landcover-legend">
        {ref.classes.filter((item) => item.fraction >= 0.0005).map((item) => (
          <li key={item.code}>
            <i style={{ backgroundColor: item.color }} /> {item.name}: {(item.fraction * 100).toFixed(1)}%
          </li>
        ))}
      </ul>
      <table className="worldcover-compare">
        <caption>Same four groups side by side</caption>
        <thead>
          <tr><th scope="col">Group</th><th scope="col">Official map {ref.year}</th><th scope="col">SatQuery estimate {date}</th><th scope="col">Difference</th></tr>
        </thead>
        <tbody>
          {MODEL_GROUP_NAMES.map((name, i) => {
            const official = ref.group_fractions[i] ?? 0;
            const latest = analysis.classes[i]?.fraction ?? 0;
            const diff = (latest - official) * 100;
            return (
              <tr key={name}>
                <th scope="row">{name}</th>
                <td>{(official * 100).toFixed(1)}%</td>
                <td>{(latest * 100).toFixed(1)}%</td>
                <td>{diff >= 0 ? '+' : '−'}{Math.abs(diff).toFixed(1)} points</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p>{ref.note}</p>
      <p>
        Source: <a href={ref.source_url} target="_blank" rel="noreferrer">{ref.source}</a>
      </p>
    </div>
  );
}

function LandcoverCharts({
  classes,
  bbox,
  validFraction,
}: {
  classes: Array<{ id: number; label: string; name?: string | null; fraction: number; color: string }>;
  bbox?: number[] | null;
  validFraction: number;
}) {
  const hasArea = Array.isArray(bbox) && bbox.length === 4;
  const totalAreaKm2 = hasArea ? (() => {
    const [w, south, east, north] = bbox;
    const latMid = (south + north) / 2;
    return Math.abs(east - w) * 111.32 * Math.cos(latMid * (Math.PI / 180)) * Math.abs(north - south) * 110.57 * validFraction;
  })() : null;

  const pieData = classes.map((c) => ({
    name: c.name || c.label.replace(/_/g, ' '),
    value: Number((c.fraction * 100).toFixed(1)),
    fill: c.color,
  }));

  const barData = classes.map((c) => ({
    name: c.name || c.label.replace(/_/g, ' '),
    hectares: Number((c.fraction * (totalAreaKm2 ?? 0) * 100).toFixed(1)),
    km2: Number((c.fraction * (totalAreaKm2 ?? 0)).toFixed(2)),
    percentage: Number((c.fraction * 100).toFixed(1)),
    fill: c.color,
  }));

  return (
    <div className="chart-section">
      <div className="chart-section-header">
        <h3>
          <PieIcon size={18} className="inline mr-1" /> Land-cover share and area
        </h3>
        <span>{totalAreaKm2 === null ? "Area not known for uploads" : `Area measured: about ${totalAreaKm2.toFixed(1)} km²`}</span>
      </div>
      <div className="chart-grid">
        <div className="chart-card">
          <div className="chart-card-title">Share of area (%)</div>
          <div style={{ width: '100%', height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={pieData}
                  cx="50%"
                  cy="50%"
                  innerRadius={42}
                  outerRadius={68}
                  paddingAngle={3}
                  dataKey="value"
                />
                <Tooltip
                  formatter={(val) => [val != null ? `${String(val)}%` : '', 'Fraction']}
                  contentStyle={{ fontSize: '16px', borderRadius: '8px', background: 'var(--sq-surface)', border: '1px solid var(--sq-border)', color: 'var(--sq-text)' }}
                />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="chart-card">
          <div className="chart-card-title">{hasArea ? "Area per class (hectares)" : "Share of area (%)"}</div>
          <div style={{ width: '100%', height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={barData} layout="vertical" margin={{ top: 5, right: 20, left: 20, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="var(--sq-border)" />
                <XAxis type="number" tick={{ fontSize: 14 }} unit={hasArea ? " ha" : "%"} stroke="var(--sq-muted)" />
                <YAxis dataKey="name" type="category" tick={{ fontSize: 14 }} width={110} stroke="var(--sq-muted)" />
                <Tooltip
                  formatter={(val) => [val != null ? `${String(val)}${hasArea ? ' ha' : '%'}` : '', hasArea ? 'Estimated Area' : 'Class Fraction']}
                  contentStyle={{ fontSize: '16px', borderRadius: '8px', background: 'var(--sq-surface)', border: '1px solid var(--sq-border)', color: 'var(--sq-text)' }}
                />
                <Bar dataKey={hasArea ? "hectares" : "percentage"} radius={[0, 4, 4, 0]} fill="#246bfe" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
      <div className="metric-chips-row">
        {barData.map((item) => (
          <div key={item.name} className="metric-chip">
            <span className="metric-chip-dot" style={{ backgroundColor: item.fill }} />
            <span>{item.name}:</span>
            <span className="metric-chip-val">{item.percentage}%</span>
            {hasArea && <span className="text-slate-400 text-[15px]">({item.hectares} ha)</span>}
          </div>
        ))}
      </div>
    </div>
  );
}

function ChangeCharts({
  change,
  history,
}: {
  change: NonNullable<ReturnType<typeof useSatQuery>['changeAnalysis']>;
  history: ReturnType<typeof useSatQuery>['infrastructureHistory'];
}) {
  const beforeYear = new Date(change.before_scene.datetime).getUTCFullYear();
  const afterYear = new Date(change.after_scene.datetime).getUTCFullYear();

  // Built-up change is measured as the built-up share of the area (the Optical built-up rule), not an index.
  const share = change.index === 'ndbi';
  const shown = (value: number) => (share ? Number((value * 100).toFixed(1)) : Number(value.toFixed(3)));
  const comparisonData = [{ metric: share ? 'Built-up %' : change.index.toUpperCase(), Before: shown(change.mean_before), After: shown(change.mean_after) }];
  const areaData = [
    { metric: 'Gain', km2: change.estimated_gain_km2 },
    { metric: 'Loss', km2: change.estimated_loss_km2 },
  ];

  const hasHistory = Boolean(history && history.records && history.records.length > 0);
  const hasFootprint = hasHistory && history!.records.every((r) => r.building_area_km2 != null);
  const trajectoryData: Array<{ year: string; buildings?: number; roadsKm?: number; footprintKm2?: number; indexMean?: number }> = hasHistory
    ? history!.records.map((r) => ({
        year: String(r.year),
        buildings: r.building_count,
        roadsKm: Number(r.road_length_km.toFixed(1)),
        footprintKm2: r.building_area_km2 != null ? Number(r.building_area_km2.toFixed(3)) : undefined,
      }))
    : [
        { year: String(beforeYear), indexMean: shown(change.mean_before) },
        { year: String(afterYear), indexMean: shown(change.mean_after) },
      ];

  return (
    <div className="chart-section">
      <div className="chart-section-header">
        <h3>
          <BarChart2 size={18} className="inline mr-1" /> Change between the two years
        </h3>
        <span>{beforeYear} → {afterYear}</span>
      </div>
      <div className="chart-grid">
        <div className="chart-card">
          <div className="chart-card-title">{share ? 'Built-up share of the area (%), before and after' : 'Average index, before and after'}</div>
          <div style={{ width: '100%', height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={comparisonData} margin={{ top: 10, right: 10, left: 0, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--sq-border)" />
                <XAxis dataKey="metric" tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />
                <YAxis tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />
                <Tooltip contentStyle={{ fontSize: '16px', borderRadius: '8px', background: 'var(--sq-surface)', border: '1px solid var(--sq-border)', color: 'var(--sq-text)' }} />
                <Legend wrapperStyle={{ fontSize: '15px' }} />
                <Bar dataKey="Before" fill="#3b82f6" radius={[4, 4, 0, 0]} />
                <Bar dataKey="After" fill="#10b981" radius={[4, 4, 0, 0]} />

              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="chart-card">
          <div className="chart-card-title">Changed area (km²)</div>
          <div style={{ width: '100%', height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={areaData} margin={{ top: 10, right: 10, left: 0, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--sq-border)" />
                <XAxis dataKey="metric" tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />
                <YAxis tick={{ fontSize: 14 }} unit=" km²" stroke="var(--sq-muted)" />
                <Tooltip formatter={(value) => [value == null ? '' : `${String(value)} km²`, 'Area']} />
                <Bar dataKey="km2" fill="#10b981" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="chart-card">
          <div className="chart-card-title">
            {hasFootprint ? 'Mapped buildings and their roof area, 1 January each year (OpenStreetMap)' : hasHistory ? 'Mapped buildings and roads (OpenStreetMap)' : share ? 'Built-up share by year (%)' : 'Average index by year'}
          </div>
          <div style={{ width: '100%', height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={trajectoryData} margin={{ top: 10, right: 15, left: 0, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--sq-border)" />
                <XAxis dataKey="year" tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />
                <YAxis yAxisId="left" tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />
                {hasHistory && <YAxis yAxisId="right" orientation="right" unit={hasFootprint ? ' km²' : ' km'} tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />}
                <Tooltip contentStyle={{ fontSize: '16px', borderRadius: '8px', background: 'var(--sq-surface)', border: '1px solid var(--sq-border)', color: 'var(--sq-text)' }} />
                <Legend wrapperStyle={{ fontSize: '15px' }} />
                {hasHistory ? (
                  <>
                    <Line yAxisId="left" type="linear" dataKey="buildings" stroke="#246bfe" strokeWidth={2} dot={{ r: 3 }} name="Buildings" />
                    {hasFootprint ? (
                      <Line yAxisId="right" type="linear" dataKey="footprintKm2" stroke="#dc2626" strokeWidth={2} dot={{ r: 3 }} name="Building roof area (km²)" />
                    ) : (
                      <Line yAxisId="right" type="linear" dataKey="roadsKm" stroke="#f59e0b" strokeWidth={2} dot={{ r: 3 }} name="Roads (km)" />
                    )}
                  </>
                ) : (
                  <Line yAxisId="left" type="linear" dataKey="indexMean" stroke="#246bfe" strokeWidth={2} dot={{ r: 4 }} name={share ? 'Built-up %' : 'Average index'} />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-card-label">Gain</div>
          <div className="kpi-card-value text-emerald-600">+{change.estimated_gain_km2.toFixed(2)} km²</div>
          <span className="text-[15px] text-slate-500">({(change.gain_fraction * 100).toFixed(1)}% of the clear area)</span>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-label">Loss</div>
          <div className="kpi-card-value text-rose-600">-{change.estimated_loss_km2.toFixed(2)} km²</div>
          <span className="text-[15px] text-slate-500">({(change.loss_fraction * 100).toFixed(1)}% of the clear area)</span>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-label">Average change</div>
          <div className="kpi-card-value">
            {share
              ? `${change.mean_delta > 0 ? '+' : ''}${(change.mean_delta * 100).toFixed(1)} points`
              : change.mean_delta > 0 ? `+${change.mean_delta.toFixed(3)}` : change.mean_delta.toFixed(3)}
          </div>
          <span className="text-[15px] text-slate-500">Unchanged: {(change.stable_fraction * 100).toFixed(1)}%</span>
        </div>
      </div>
    </div>
  );
}

function SpectralCharts({
  analysis,
}: {
  analysis: NonNullable<ReturnType<typeof useSatQuery>['analysis']>;
}) {
  const stat = analysis.statistics;
  const thresh = stat.target_threshold ?? (stat.index === 'ndvi' ? 0.3 : stat.index === 'ndwi' ? 0.2 : 0.1);
  const color = INDEX_COLORS[stat.index];

  const distributionData = [
    { bracket: 'Low (10%)', value: stat.p10 },
    { bracket: 'Middle', value: stat.median },
    { bracket: 'High (90%)', value: stat.p90 },
  ];

  return (
    <div className="chart-section">
      <div className="chart-section-header">
        <h3>
          <Activity size={18} className="inline mr-1" /> Measured index values
        </h3>
        <span>
          Counted when the index is {stat.target_direction === 'below' ? 'below' : 'above'} {thresh}
          {stat.region_label ? ` · measured within: ${stat.region_label.toLowerCase()}` : ''}
        </span>
      </div>
      <div className="chart-card">
        <div className="chart-card-title">Index values: low, middle and high parts of the area</div>
        <div style={{ width: '100%', height: 220 }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={distributionData} margin={{ top: 10, right: 10, left: 0, bottom: 5 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--sq-border)" />
              <XAxis dataKey="bracket" tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />
              <YAxis tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />
              <Tooltip
                formatter={(val) => [val != null ? String(val) : '', 'Index value']}
                contentStyle={{ fontSize: '16px', borderRadius: '8px', background: 'var(--sq-surface)', border: '1px solid var(--sq-border)', color: 'var(--sq-text)' }}
              />
              <Bar dataKey="value" fill={color} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-card-label">Average index</div>
          <div className="kpi-card-value">{stat.mean.toFixed(3)}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-label">Middle value</div>
          <div className="kpi-card-value">{stat.median.toFixed(3)}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-label">{stat.target_label ?? 'Coverage'}</div>
          <div className="kpi-card-value text-emerald-600">{(stat.target_fraction * 100).toFixed(1)}%</div>
        </div>
        {stat.secondary_label && stat.secondary_fraction != null && (
          <div className="kpi-card">
            <div className="kpi-card-label">{stat.secondary_label}</div>
            <div className="kpi-card-value">{(stat.secondary_fraction * 100).toFixed(1)}%</div>
          </div>
        )}
        {stat.region_label && stat.region_fraction != null && (
          <div className="kpi-card">
            <div className="kpi-card-label">{stat.region_label}</div>
            <div className="kpi-card-value">{(stat.region_fraction * 100).toFixed(1)}%</div>
          </div>
        )}
      </div>
    </div>
  );
}

function SarCharts({
  sar,
}: {
  sar: NonNullable<ReturnType<typeof useSatQuery>['sarAnalysis']>;
}) {
  const stats = sar.statistics;
  const barData = [
    { band: 'VV brightness', db: Number(stats.mean_vv_db.toFixed(2)), fill: '#3b82f6' },
    { band: 'VH brightness', db: Number(stats.mean_vh_db.toFixed(2)), fill: '#10b981' },
    { band: 'Difference', db: Number(stats.mean_vv_vh_difference_db.toFixed(2)), fill: '#f59e0b' },
  ];

  const surfaceData = [
    { name: 'Very dark (calm water, smooth ground)', value: Number((stats.low_backscatter_fraction * 100).toFixed(1)), fill: '#0ea5e9' },
    { name: 'Bright (rough surfaces)', value: Number((stats.strong_backscatter_fraction * 100).toFixed(1)), fill: '#ef4444' },
    { name: 'In between', value: Number((Math.max(0, 1 - stats.low_backscatter_fraction - stats.strong_backscatter_fraction) * 100).toFixed(1)), fill: '#84cc16' },
  ];

  return (
    <div className="chart-section">
      <div className="chart-section-header">
        <h3>
          <BarChart2 size={18} className="inline mr-1" /> Radar signal
        </h3>
        <span>Brightness in decibels (dB)</span>
      </div>
      <div className="chart-grid">
        <div className="chart-card">
          <div className="chart-card-title">Radar brightness (dB)</div>
          <div style={{ width: '100%', height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={barData} margin={{ top: 10, right: 10, left: 0, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--sq-border)" />
                <XAxis dataKey="band" tick={{ fontSize: 14 }} stroke="var(--sq-muted)" />
                <YAxis tick={{ fontSize: 14 }} unit=" dB" stroke="var(--sq-muted)" />
                <Tooltip
                  formatter={(val) => [val != null ? `${String(val)} dB` : '', 'Brightness']}
                  contentStyle={{ fontSize: '16px', borderRadius: '8px', background: 'var(--sq-surface)', border: '1px solid var(--sq-border)', color: 'var(--sq-text)' }}
                />
                <Bar dataKey="db" radius={[4, 4, 0, 0]} fill="#3b82f6" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="chart-card">
          <div className="chart-card-title">Surface types (%)</div>
          <div style={{ width: '100%', height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={surfaceData}
                  cx="50%"
                  cy="50%"
                  innerRadius={42}
                  outerRadius={68}
                  paddingAngle={3}
                  dataKey="value"
                />
                <Tooltip
                  formatter={(val) => [val != null ? `${String(val)}%` : '', 'Coverage']}
                  contentStyle={{ fontSize: '16px', borderRadius: '8px', background: 'var(--sq-surface)', border: '1px solid var(--sq-border)', color: 'var(--sq-text)' }}
                />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
      <div className="metric-chips-row">
        {stats.target_label && stats.target_fraction != null && (
          <div className="metric-chip">
            <span className="metric-chip-dot" style={{ backgroundColor: '#246bfe' }} />
            <span>Your question · {stats.target_label}:</span>
            {/* Ships are counted objects: "4 objects", never "0.0%" next to "about 4 ships". */}
            <span className="metric-chip-val">{sar.question_id === 'ships' && typeof sar.extra?.object_count === 'number' ? `${sar.extra.object_count} object${sar.extra.object_count === 1 ? '' : 's'}` : `${(stats.target_fraction * 100).toFixed(1)}%`}</span>
          </div>
        )}
        {surfaceData.map((item) => (
          <div key={item.name} className="metric-chip">
            <span className="metric-chip-dot" style={{ backgroundColor: item.fill }} />
            <span>{item.name}:</span>
            <span className="metric-chip-val">{item.value}%</span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Big-number summary above an optical answer: % of the clear area, km² and what it means. */
function OpticalGlance({ analysis, bbox }: { analysis: NonNullable<ReturnType<typeof useSatQuery>['analysis']>; bbox?: BBox4 }) {
  const stat = analysis.statistics;
  const glance = opticalGlance(stat, bbox);
  const label = stat.target_label ?? INDEX_NAMES[stat.index];
  return (
    <section className="result-glance" aria-label="Result at a glance">
      <div className="glance-figures">
        <div className="glance-figure primary">
          <strong>{glance.percent.toFixed(1)}%</strong>
          <span>{label}{stat.region_label ? ` (share of ${stat.region_label.toLowerCase()})` : ' (share of the clear area)'}</span>
        </div>
        {glance.km2 !== null && (
          <div className="glance-figure">
            <strong>{formatKm2(glance.km2)}</strong>
            <span>estimated ground area</span>
          </div>
        )}
        {glance.clearKm2 !== null && (
          <div className="glance-figure">
            <strong>{formatKm2(glance.clearKm2)}</strong>
            <span>clear area measured ({(stat.valid_fraction * 100).toFixed(0)}% of the box)</span>
          </div>
        )}
      </div>
      <div className="glance-meter" aria-hidden="true">
        <i style={{ width: `${Math.min(100, Math.max(0, glance.percent))}%`, background: INDEX_COLORS[stat.index] }} />
      </div>
      {glance.meaning && <p className="glance-meaning"><b>What this means:</b> {glance.meaning}</p>}
    </section>
  );
}

/** Gain, loss and net change in km² with a one-line verdict, shown above the change answer. */
function ChangeGlance({ change }: { change: NonNullable<ReturnType<typeof useSatQuery>['changeAnalysis']> }) {
  const glance = changeGlance(change);
  return (
    <section className="result-glance" aria-label="Change at a glance">
      <div className="glance-figures">
        <div className="glance-figure gain">
          <strong>+{formatKm2(change.estimated_gain_km2)}</strong>
          <span>gained ({(change.gain_fraction * 100).toFixed(1)}% of the clear area)</span>
        </div>
        <div className="glance-figure loss">
          <strong>−{formatKm2(change.estimated_loss_km2)}</strong>
          <span>lost ({(change.loss_fraction * 100).toFixed(1)}% of the clear area)</span>
        </div>
        <div className="glance-figure">
          <strong>{glance.stablePercent.toFixed(0)}%</strong>
          <span>unchanged</span>
        </div>
      </div>
      <p className="glance-meaning"><b>What this means:</b> {glance.verdict}</p>
    </section>
  );
}

export default function EvidencePanel({
  mode,
}: {
  mode?: AnalysisMode;
}) {
  const [view, setView] = useState<"both" | "images" | "graphs">("images");
  const {
    resultQuery,
    status,
    scene,
    analysis,
    changeAnalysis,
    sarAnalysis,
    landcoverAnalysis,
    landcoverReference,
    imageUrl,
    beforeImageUrl,
    afterImageUrl,
    evidenceImageUrl,
    beforeEvidenceImageUrl,
    afterEvidenceImageUrl,
    imageSources,
    searchNotice,
    infrastructureBefore,
    infrastructureAfter,
    infrastructureHistory,
    describeBBox,
    bbox: currentBox,
    place: currentPlace,
    historyError,
    reportSaveError,
    previews,
  } = useSatQuery();
  const readyOnly = useReadyOnly(ANALYSIS_ROUTES[mode ?? 'current']);
  const earlyPreviews = ([['before', 'Earlier year'], ['after', 'Later year'], ['image', 'Your area']] as const)
    .filter(([slot]) => previews[slot]);
  const matches =
    resultQuery &&
    (!mode ||
      resultQuery.analysis_mode === mode);
  if (!matches)
    return (
      <div className="module-empty" aria-live="polite">
        {status === 'searching' && mode ? (
          <RunProgress mode={mode} />
        ) : (
          <>
            <p>
              {status === 'searching'
                ? 'Processing your request…'
                : mode
                  ? 'Your result will appear here.'
                  : 'No report is ready yet.'}
            </p>
            <span>
              {status === 'searching'
                ? 'The source imagery and analysis are being checked.'
                : readyOnly
                  ? 'Pick a ready place to see its saved result.'
                  : 'Choose an area and run an analysis.'}
            </span>
          </>
        )}
        {status === 'searching' && earlyPreviews.length > 0 && (
          <div className={earlyPreviews.length > 1 ? 'quick-preview-pair' : undefined}>
            {earlyPreviews.map(([slot, label]) => <PreviewPicture key={slot} src={previews[slot]!} alt={label} label={earlyPreviews.length > 1 ? label : undefined} />)}
          </div>
        )}
        {mode === 'landcover' && status === 'searching' && landcoverReference && (
          <div className="answer-card verified worldcover-early" aria-live="polite">
            <p>Official answer ready · our latest-date model is still working</p>
            <h2>
              Official ESA WorldCover {landcoverReference.year}:{' '}
              {landcoverReference.classes.slice(0, 4).map((item) => `${item.name} ${(item.fraction * 100).toFixed(1)}%`).join(', ')}.
            </h2>
            <div className="worldcover-early-map">
              <div className="result-image">
                <EvidenceImage src={landcoverReference.map_png} alt={`Official ESA WorldCover ${landcoverReference.year} land-cover map; legend beside it`} />
              </div>
              <ul className="landcover-legend">
                {landcoverReference.classes.filter((item) => item.fraction >= 0.0005).map((item) => (
                  <li key={item.code}>
                    <i style={{ backgroundColor: item.color }} /> {item.name}: {(item.fraction * 100).toFixed(1)}%
                  </li>
                ))}
              </ul>
            </div>
            <span>Source: {landcoverReference.source}</span>
          </div>
        )}
        {resultQuery && (
          <Link className="module-link" href="/reports">
            View your reports
          </Link>
        )}
      </div>
    );
  const areaBox = Array.isArray(resultQuery.bbox) && resultQuery.bbox.length === 4 ? (resultQuery.bbox as BBox4) : undefined;
  return (
    <div className="evidence-view">
      {landcoverAnalysis ? (
        <>
          <div className="answer-card verified">
            <p>Land types · SatQuery estimate for {landcoverModelDates(landcoverAnalysis)}</p>
            <h2>{landcoverHeadline(landcoverAnalysis.classes)}</h2>
          </div>
          <section className="result-glance" aria-label="Land types at a glance">
            <div className="glance-figures landcover-figures">
              {[...landcoverAnalysis.classes].sort((a, b) => b.fraction - a.fraction).map((item) => (
                <div className="glance-figure landcover-figure" key={item.id} style={{ boxShadow: `inset 6px 0 0 ${item.color}` }}>
                  <strong>{(item.fraction * 100).toFixed(0)}%</strong>
                  <span>{item.name || item.label.replace(/_/g, ' ')}</span>
                </div>
              ))}
            </div>
            <p className="glance-meaning"><b>What this means:</b> {landcoverMeaning(landcoverAnalysis.classes)}{landcoverTrustNote(landcoverAnalysis.reference?.model_agreement)}</p>
          </section>
          {landcoverAnalysis.valid_fraction < 0.995 && (
              <p className="nodata-note" role="note">
                <span className="nodata-swatch" aria-hidden="true" />
                Striped grey = no satellite data here (only clouds or no clear picture on your dates). These parts are left out of the percentages. Pick a longer date range to fill them.
              </p>
            )}
        </>
      ) : changeAnalysis ? (
        <>
          <div className="answer-card verified">
            <p>Change result · {INDEX_NAMES[changeAnalysis.index]}</p>
            <h2>{plainAnswer(changeAnalysis.answer)}</h2>
            <span>
              Estimated gain {changeAnalysis.estimated_gain_km2.toFixed(2)} km² ·
              loss {changeAnalysis.estimated_loss_km2.toFixed(2)} km² · data
              quality {(changeAnalysis.confidence * 100).toFixed(0)}%.
            </span>
          </div>
        </>
      ) : sarAnalysis ? (
        <>
          <div className="answer-card verified">
            <p>Radar result</p>
            <h2>{plainAnswer(sarAnalysis.answer)}</h2>
            <span>
              Area with radar data{' '}
              {(sarAnalysis.statistics.valid_fraction * 100).toFixed(1)}%.
            </span>
          </div>
        </>
      ) : analysis ? (
        <>
          <div className="answer-card verified">
            <p>
              {(analysis.statistics.target_label ?? INDEX_NAMES[analysis.statistics.index])} result
            </p>
            <h2>{plainAnswer(analysis.answer)}</h2>
            <span>
              Data quality {(analysis.confidence * 100).toFixed(0)}% · clear
              area {(analysis.statistics.valid_fraction * 100).toFixed(1)}%.
            </span>
          </div>
        </>
      ) : (
        <div className="answer-card simulated">
          <p>No result</p>
          <h2>Pick a question above, then run the analysis.</h2>
        </div>
      )}
      {analysis && !changeAnalysis && !sarAnalysis && !landcoverAnalysis && <OpticalGlance analysis={analysis} bbox={areaBox} />}
      {changeAnalysis && <ChangeGlance change={changeAnalysis} />}
      {searchNotice && <output className="module-note">{searchNotice}</output>}
      {sarAnalysis && sarAnalysis.statistics.valid_fraction < .5 && <p className="model-notice" role="note">Only {(sarAnalysis.statistics.valid_fraction*100).toFixed(1)}% of this area has valid radar pixels. Dark areas in the image have no radar data; the answer only covers the rest. Try other dates for better coverage.</p>}
      <fieldset className="result-view-controls">
        <legend className="sr-only">Result view</legend>
        {([['images', 'Images'], ['graphs', 'Graphs'], ['both', 'Images and graphs']] as const).map(([value, label]) => (
          <button key={value} type="button" aria-pressed={view === value} onClick={() => setView(value)}>{label}</button>
        ))}
      </fieldset>
      {view !== 'graphs' && (landcoverAnalysis && imageUrl && evidenceImageUrl ? (
        <div className="comparison-images">
          <div className="result-image nodata-hatch">
            <EvidenceImage
              key={imageUrl} src={imageUrl} slot="image"
              alt="Natural-colour satellite image"
            />
            <div className="image-caption">Image</div>
          </div>
          <div className="result-image nodata-hatch">
            <EvidenceImage
              key={evidenceImageUrl} src={evidenceImageUrl} slot="evidence"
              alt="Estimated land-cover classes; listed below"
            />
            <div className="image-caption">{landcoverAnalysis.reference ? `SatQuery estimate · ${landcoverModelDates(landcoverAnalysis)}` : 'Land-cover classes'}</div>
          </div>
          {landcoverAnalysis.reference && (
            <div className="result-image nodata-hatch">
              <EvidenceImage
                key={landcoverAnalysis.reference.map_png.slice(-40)} src={landcoverAnalysis.reference.map_png}
                alt={`Official ESA WorldCover ${landcoverAnalysis.reference.year} land-cover map; legend below`}
              />
              <div className="image-caption">Official ESA WorldCover {landcoverAnalysis.reference.year}</div>
            </div>
          )}
        </div>
      ) : changeAnalysis ? (
        <>
        {(beforeImageUrl || previews.before) && (afterImageUrl || previews.after) && (
          <BeforeAfterSlider
            beforeSrc={(beforeImageUrl || previews.before)!} afterSrc={(afterImageUrl || previews.after)!}
            previewing={!beforeImageUrl || !afterImageUrl}
            beforeDate={changeAnalysis.before_scene.datetime.slice(0, 10)}
            afterDate={changeAnalysis.after_scene.datetime.slice(0, 10)}
            highlight={beforeEvidenceImageUrl && afterEvidenceImageUrl ? { beforeSrc: beforeEvidenceImageUrl, afterSrc: afterEvidenceImageUrl, label: `${INDEX_NAMES[changeAnalysis.index]} highlight` } : undefined}
            legend={<HighlightLegend index={changeAnalysis.index} />}
          />
        )}
        <div className="comparison-images">
          <div className="result-image">
            <EvidenceImage
                key={beforeImageUrl} src={beforeImageUrl} slot="before" bbox={areaBox} overlay={{ src: beforeEvidenceImageUrl, label: "highlight" }}
                alt={`Sentinel-2 before scene from ${new Date(changeAnalysis.before_scene.datetime).getUTCFullYear()}`}
              />
            <div className="image-caption">
              Before ·{' '}
              {changeAnalysis.before_scene.datetime.slice(0, 10)}
            </div>
          </div>
          <div className="result-image">
            <EvidenceImage
                key={afterImageUrl} src={afterImageUrl} slot="after" bbox={areaBox} overlay={{ src: afterEvidenceImageUrl, label: "highlight" }}
                alt={`Sentinel-2 after scene from ${new Date(changeAnalysis.after_scene.datetime).getUTCFullYear()}`}
              />
            <div className="image-caption">
              After ·{' '}
              {changeAnalysis.after_scene.datetime.slice(0, 10)}
            </div>
          </div>
          {(['before', 'after'] as const).map((period) => {
            const src = period === 'before' ? beforeEvidenceImageUrl : afterEvidenceImageUrl;
            const signal = INDEX_NAMES[changeAnalysis.index];
            return (
              <div className="result-image" key={`${period}-evidence`}>
                <EvidenceImage
                  key={src} src={src} slot={`${period}Evidence`} bbox={areaBox}
                  alt={`${signal} highlight, ${period}`}
                />
                <div className="image-caption">{period === 'before' ? 'Before' : period === 'after' ? 'After' : period} · {signal} highlight</div>
              </div>
            );
          })}
        </div>
        <HighlightLegend index={changeAnalysis.index} />
        </>
      ) : sarAnalysis ? (
        <div className={sarAnalysis.map_png ? "comparison-images" : "single-image"}>
          <div className="result-image">
            <EvidenceImage
              key={imageUrl} src={imageUrl} slot="image" bbox={areaBox}
              overlay={sarAnalysis.map_png ? { src: evidenceImageUrl, label: "radar findings" } : undefined}
              alt="Sentinel-1 radar image"
            />
            <div className="image-caption">Radar image{sarAnalysis.scene ? ` · ${sarAnalysis.scene.datetime.slice(0, 10)}` : ''}</div>
          </div>
          {sarAnalysis.map_png && (
            <div className="result-image">
              <EvidenceImage key={evidenceImageUrl} src={evidenceImageUrl} slot="evidence" bbox={areaBox} alt="Radar findings map" />
              <div className="image-caption">
                {sarAnalysis.before_scene ? `Change ${sarAnalysis.before_scene.datetime.slice(0, 10)} → ${sarAnalysis.scene.datetime.slice(0, 10)}` : 'Radar findings'}
              </div>
              <ul className="highlight-legend" aria-label="Colour key">
                {(sarAnalysis.map_legend ?? []).map((item) => (
                  <li key={item.label}><i style={{ background: item.color }} /> {item.label}</li>
                ))}
                <li><i className="highlight-legend-dim" /> Grey: radar picture (brighter = rougher surface)</li>
              </ul>
            </div>
          )}
        </div>
      ) : analysis ? (
        <div className="comparison-images">
          <div className="result-image">
            <EvidenceImage
                key={imageUrl} src={imageUrl} slot="image" bbox={areaBox}
                overlay={isHighlightIndex(analysis.statistics.index) ? { src: evidenceImageUrl, label: `${INDEX_NAMES[analysis.statistics.index].toLowerCase()} highlight` } : undefined}
                alt="Natural-colour satellite image"
              />
            <div className="image-caption">Natural colour</div>
          </div>
          {isHighlightIndex(analysis.statistics.index) && (
            <div className="result-image">
              <EvidenceImage
                key={evidenceImageUrl} src={evidenceImageUrl} slot="evidence" bbox={areaBox}
                alt={`${INDEX_NAMES[analysis.statistics.index]} highlight`}
              />
              <div className="image-caption">
                {INDEX_NAMES[analysis.statistics.index]} highlight
              </div>
            </div>
          )}
          {isHighlightIndex(analysis.statistics.index) && <div className="result-legend-row"><HighlightLegend index={analysis.statistics.index} /></div>}
        </div>
      ) : (
        <div className="result-image single-image">
          <div className="image-caption">No image</div>
        </div>
      ))}
      {landcoverAnalysis && view !== 'graphs' && (
        <div className="landcover-map-key">
          <h3 className="landcover-legend-title">Colours on the SatQuery map</h3>
          <ul className="landcover-legend">
            {landcoverAnalysis.classes.map((item) => (
              <li key={item.id}>
                <i style={{ backgroundColor: item.color }} /> {item.name || item.label.replace(/_/g, ' ')}:{' '}
                {(item.fraction * 100).toFixed(1)}%
              </li>
            ))}
          </ul>
        </div>
      )}
      {landcoverAnalysis && (
        <div className="answer-card landcover-details">
          {landcoverAnalysis.reference && <WorldCoverReferenceCard analysis={landcoverAnalysis} />}
          <span>Clear area used: {(landcoverAnalysis.valid_fraction * 100).toFixed(1)}%.</span>
        </div>
      )}
      {view !== 'images' && (landcoverAnalysis ? (<LandcoverCharts validFraction={landcoverAnalysis.valid_fraction} classes={landcoverAnalysis.classes} bbox={resultQuery?.bbox as number[] | null} />) : changeAnalysis ? (<ChangeCharts change={changeAnalysis} history={infrastructureHistory} />) : sarAnalysis ? (<SarCharts sar={sarAnalysis} />) : analysis ? (<SpectralCharts analysis={analysis} />) : null)}
      <details className="result-details">
        <summary>Details · area, limitations, sources</summary>
        <div className="result-details-body">
      {Array.isArray(resultQuery.bbox) && resultQuery.bbox.length === 4 && (
        <p className="area-description"><b>Analysed area:</b> {describeBBox(resultQuery.bbox as [number, number, number, number]).size} square{(resultQuery.bbox as number[]).every((value, index) => value === currentBox[index]) && currentPlace ? ` inside ${currentPlace}` : ''}.</p>
      )}
      <div className="result-status">
        <i />
        <span>
          {landcoverAnalysis
            ? 'Land-cover estimate'
            : changeAnalysis
              ? 'Change result'
              : sarAnalysis
                ? 'Radar result'
                : 'Satellite result'}
        </span>
        <b>
          {changeAnalysis
            ? `${new Date(changeAnalysis.before_scene.datetime).getUTCFullYear()} → ${new Date(changeAnalysis.after_scene.datetime).getUTCFullYear()}`
            : sarAnalysis
              ? `${(sarAnalysis.confidence * 100).toFixed(0)}% data quality`
              : scene
                ? `${scene.cloud_cover.toFixed(1)}% cloud`
                : ''}
        </b>
      </div>
      {Object.entries(imageSources).map(([slot, source]) => <p className="module-note" key={`caption-${slot}`}>{slot} image taken: {[...new Set(source.sources.map(tile => tile.datetime.slice(0,10)))].join(", ")}</p>)}
      {sarAnalysis?.before_scene && <p className="module-note">Compared with the earlier radar picture of {sarAnalysis.before_scene.datetime.slice(0, 10)}.</p>}
      {(() => {
        const used = analysis?.provenance ?? sarAnalysis?.provenance ?? changeAnalysis?.after_provenance ?? landcoverAnalysis?.provenance ?? Object.values(imageSources)[0];
        return <p className="module-note provider-note">Pictures: Copernicus Sentinel data{used?.provider && used.provider !== 'copernicus' ? ' (from a backup source)' : ''}.</p>;
      })()}
          <ul className="result-limitations">
            {plainLimitations((landcoverAnalysis ?? changeAnalysis ?? sarAnalysis ?? analysis)?.limitations ?? []).map((limitation) => (
              <li key={limitation}>{limitation}</li>
            ))}
          </ul>
        </div>
      </details>
      {changeAnalysis && infrastructureBefore && infrastructureAfter && (
        <div className="infrastructure-history">
          <p>Mapped buildings and roads (OpenStreetMap)</p>
          {infrastructureHistory?.explanation && <p className="history-explanation">{infrastructureHistory.explanation}</p>}
          <div className="history-year-grid">
            <section>
              <b>{infrastructureBefore.year}</b>
              <span>
                {infrastructureBefore.building_count.toLocaleString()} buildings
              </span>
              {infrastructureBefore.building_area_km2 != null && (
                <span>{infrastructureBefore.building_area_km2.toFixed(2)} km² of roofs</span>
              )}
              <span>
                {infrastructureBefore.road_length_km.toLocaleString(undefined, { maximumFractionDigits: 0 })} km roads
              </span>
              <span>
                {infrastructureBefore.shop_count.toLocaleString()} shops
              </span>
              <span>
                {infrastructureBefore.amenity_count.toLocaleString()} amenities
              </span>
            </section>
            <section>
              <b>{infrastructureAfter.year}</b>
              <span>
                {infrastructureAfter.building_count.toLocaleString()} buildings
              </span>
              {infrastructureAfter.building_area_km2 != null && (
                <span>{infrastructureAfter.building_area_km2.toFixed(2)} km² of roofs</span>
              )}
              <span>
                {infrastructureAfter.road_length_km.toLocaleString(undefined, { maximumFractionDigits: 0 })} km roads
              </span>
              <span>
                {infrastructureAfter.shop_count.toLocaleString()} shops
              </span>
              <span>
                {infrastructureAfter.amenity_count.toLocaleString()} amenities
              </span>
            </section>
          </div>
          <small>
            © OpenStreetMap contributors · Mapping history is not proof of
            construction date.
          </small>
        </div>
      )}
      {changeAnalysis && historyError && <output className="module-note">{historyError}</output>}
      {reportSaveError && <p className="api-error" role="alert">{reportSaveError}</p>}
      <Link className="module-link" href="/reports">
        View your reports
      </Link>
    </div>
  );
}
