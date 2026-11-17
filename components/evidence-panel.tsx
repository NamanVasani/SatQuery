'use client';
import Image from 'next/image';
import { useRef, useState } from 'react';
import Link from 'next/link';
import { Download, BarChart2, PieChart as PieIcon, Activity } from 'lucide-react';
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
import type { AnalysisMode } from '@/lib/modules';

export function EvidenceImage({ src, alt, slot }: { src?: string; alt: string; slot?: 'image' | 'before' | 'after' | 'evidence' | 'beforeEvidence' | 'afterEvidence' }) {
  const { imageErrors, retryImage } = useSatQuery();
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [open, setOpen] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const drag = useRef<{ x: number; y: number } | null>(null);
  const error = slot ? imageErrors[slot] : undefined;
  const reset = () => { setZoom(1); setPan({ x: 0, y: 0 }); };
  if (failed || error) return (
    <div className="image-failure" role="alert">
      <p>{error || 'Image could not be displayed.'} Measurements and sources remain available.</p>
      <button type="button" onClick={() => {
        setFailed(false); setRetry(value => value + 1);
        if (slot) retryImage(slot);
      }}>Retry Image</button>
    </div>
  );
  if (!src) return <output className="image-failure">Loading raster… Measurements are available below.</output>;
  return (
    <Dialog open={open} onOpenChange={value => { setOpen(value); reset(); }}>
      <button type="button" className="evidence-image-trigger" aria-label={`Inspect ${alt}`} onClick={() => setOpen(true)}>
        <Image key={`${src}-${retry}`} src={src} alt={alt} fill unoptimized style={{ objectFit: "contain" }} onError={() => setFailed(true)} />
      </button>
      <DialogContent className="image-lightbox">
        <DialogTitle>{alt}</DialogTitle>
        <DialogDescription>Drag to pan. Zoom to inspect pixels; download preserves the original raster resolution.</DialogDescription>
        <div className="lightbox-controls">
          <button type="button" onClick={() => setZoom(value => Math.max(1, value - 0.5))} disabled={zoom <= 1}>Zoom out</button>
          <span aria-live="polite">{Math.round(zoom * 100)}%</span>
          <button type="button" onClick={() => setZoom(value => Math.min(8, value + 0.5))} disabled={zoom >= 8}>Zoom in</button>
          <button type="button" onClick={reset}>Reset</button>
          <a href={src} download={`satquery-${slot ?? 'evidence'}.png`}>Download original PNG</a>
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
          onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}>
          <Image src={src} alt={alt} width={1024} height={1024} unoptimized draggable={false}
            style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }} />
        </button>
      </DialogContent>
    </Dialog>
  );
}

function LandcoverCharts({
  classes,
  bbox,
  validFraction,
}: {
  classes: Array<{ id: number; label: string; fraction: number; color: string }>;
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
    name: c.label,
    value: Number((c.fraction * 100).toFixed(1)),
    fill: c.color,
  }));

  const barData = classes.map((c) => ({
    name: c.label,
    hectares: Number((c.fraction * (totalAreaKm2 ?? 0) * 100).toFixed(1)),
    km2: Number((c.fraction * (totalAreaKm2 ?? 0)).toFixed(2)),
    percentage: Number((c.fraction * 100).toFixed(1)),
    fill: c.color,
  }));

  return (
    <div className="chart-section">
      <div className="chart-section-header">
        <h3>
          <PieIcon size={12} className="inline mr-1" /> Land-Cover Breakdown & Surface Area
        </h3>
        <span>{totalAreaKm2 === null ? "Upload area unavailable" : `Valid sampled area: ~${totalAreaKm2.toFixed(1)} km²`}</span>
      </div>
      <div className="chart-grid">
        <div className="chart-card">
          <div className="chart-card-title">Class Distribution (%)</div>
          <div style={{ width: '100%', height: 180 }}>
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
                  contentStyle={{ fontSize: '11px', borderRadius: '4px', background: '#fff', border: '1px solid #d8e3f0' }}
                />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="chart-card">
          <div className="chart-card-title">{hasArea ? "Surface Area per Class (Hectares)" : "Class Distribution (%)"}</div>
          <div style={{ width: '100%', height: 180 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={barData} layout="vertical" margin={{ top: 5, right: 20, left: 20, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#e2e8f0" />
                <XAxis type="number" tick={{ fontSize: 9 }} unit={hasArea ? " ha" : "%"} stroke="#64748b" />
                <YAxis dataKey="name" type="category" tick={{ fontSize: 9 }} width={65} stroke="#64748b" />
                <Tooltip
                  formatter={(val) => [val != null ? `${String(val)}${hasArea ? ' ha' : '%'}` : '', hasArea ? 'Estimated Area' : 'Class Fraction']}
                  contentStyle={{ fontSize: '11px', borderRadius: '4px', background: '#fff', border: '1px solid #d8e3f0' }}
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
            {hasArea && <span className="text-slate-400 text-[8px]">({item.hectares} ha)</span>}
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

  const comparisonData = [{ metric: change.index.toUpperCase(), Before: change.mean_before, After: change.mean_after }];
  const areaData = [
    { metric: 'Gain', km2: change.estimated_gain_km2 },
    { metric: 'Loss', km2: change.estimated_loss_km2 },
  ];

  const hasHistory = Boolean(history && history.records && history.records.length > 0);
  const trajectoryData: Array<{ year: string; buildings?: number; roadsKm?: number; indexMean?: number }> = hasHistory
    ? history!.records.map((r) => ({
        year: String(r.year),
        buildings: r.building_count,
        roadsKm: Number(r.road_length_km.toFixed(1)),
      }))
    : [
        { year: String(beforeYear), indexMean: Number(change.mean_before.toFixed(3)) },
        { year: String(afterYear), indexMean: Number(change.mean_after.toFixed(3)) },
      ];

  return (
    <div className="chart-section">
      <div className="chart-section-header">
        <h3>
          <BarChart2 size={12} className="inline mr-1" /> Comparative Change & Trajectory Analytics
        </h3>
        <span>{beforeYear} → {afterYear}</span>
      </div>
      <div className="chart-grid">
        <div className="chart-card">
          <div className="chart-card-title">Before vs. After Index Mean</div>
          <div style={{ width: '100%', height: 180 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={comparisonData} margin={{ top: 10, right: 10, left: 0, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="metric" tick={{ fontSize: 9 }} stroke="#64748b" />
                <YAxis tick={{ fontSize: 9 }} stroke="#64748b" />
                <Tooltip contentStyle={{ fontSize: '11px', borderRadius: '4px', background: '#fff', border: '1px solid #d8e3f0' }} />
                <Legend wrapperStyle={{ fontSize: '10px' }} />
                <Bar dataKey="Before" fill="#3b82f6" radius={[4, 4, 0, 0]} />
                <Bar dataKey="After" fill="#10b981" radius={[4, 4, 0, 0]} />

              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="chart-card">
          <div className="chart-card-title">Changed Surface Area (km²)</div>
          <div style={{ width: '100%', height: 180 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={areaData} margin={{ top: 10, right: 10, left: 0, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="metric" tick={{ fontSize: 9 }} stroke="#64748b" />
                <YAxis tick={{ fontSize: 9 }} unit=" km²" stroke="#64748b" />
                <Tooltip formatter={(value) => [value == null ? '' : `${String(value)} km²`, 'Area']} />
                <Bar dataKey="km2" fill="#10b981" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="chart-card">
          <div className="chart-card-title">
            {hasHistory ? 'Historical Infrastructure Growth (OSM)' : `${change.index.toUpperCase()} Trajectory`}
          </div>
          <div style={{ width: '100%', height: 180 }}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={trajectoryData} margin={{ top: 10, right: 15, left: 0, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="year" tick={{ fontSize: 9 }} stroke="#64748b" />
                <YAxis yAxisId="left" tick={{ fontSize: 9 }} stroke="#64748b" />
                {hasHistory && <YAxis yAxisId="right" orientation="right" unit=" km" tick={{ fontSize: 9 }} stroke="#64748b" />}
                <Tooltip contentStyle={{ fontSize: '11px', borderRadius: '4px', background: '#fff', border: '1px solid #d8e3f0' }} />
                <Legend wrapperStyle={{ fontSize: '10px' }} />
                {hasHistory ? (
                  <>
                    <Line yAxisId="left" type="linear" dataKey="buildings" stroke="#246bfe" strokeWidth={2} dot={{ r: 3 }} name="Buildings" />
                    <Line yAxisId="right" type="linear" dataKey="roadsKm" stroke="#f59e0b" strokeWidth={2} dot={{ r: 3 }} name="Roads (km)" />
                  </>
                ) : (
                  <Line yAxisId="left" type="linear" dataKey="indexMean" stroke="#246bfe" strokeWidth={2} dot={{ r: 4 }} name={`${change.index.toUpperCase()} Mean`} />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-card-label">Surface Gain</div>
          <div className="kpi-card-value text-emerald-600">+{change.estimated_gain_km2.toFixed(2)} km²</div>
          <span className="text-[9px] text-slate-500">({(change.gain_fraction * 100).toFixed(1)}% of jointly valid pixels)</span>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-label">Surface Loss</div>
          <div className="kpi-card-value text-rose-600">-{change.estimated_loss_km2.toFixed(2)} km²</div>
          <span className="text-[9px] text-slate-500">({(change.loss_fraction * 100).toFixed(1)}% of jointly valid pixels)</span>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-label">Net Delta</div>
          <div className="kpi-card-value">{change.mean_delta > 0 ? `+${change.mean_delta.toFixed(3)}` : change.mean_delta.toFixed(3)}</div>
          <span className="text-[9px] text-slate-500">Stable: {(change.stable_fraction * 100).toFixed(1)}%</span>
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
  const idx = stat.index.toUpperCase();
  const thresh = stat.target_threshold ?? (stat.index === 'ndvi' ? 0.3 : stat.index === 'ndwi' ? 0.2 : 0.1);
  const color = stat.index === 'ndvi' ? '#10b981' : stat.index === 'ndwi' ? '#0ea5e9' : '#f97316';

  const distributionData = [
    { bracket: '10th percentile', value: stat.p10 },
    { bracket: 'Median', value: stat.median },
    { bracket: '90th percentile', value: stat.p90 },
  ];

  return (
    <div className="chart-section">
      <div className="chart-section-header">
        <h3>
          <Activity size={12} className="inline mr-1" /> {idx} Observed Index Quantiles
        </h3>
        <span>Target Threshold: &gt; {thresh}</span>
      </div>
      <div className="chart-card">
        <div className="chart-card-title">Measured Index Values (dimensionless)</div>
        <div style={{ width: '100%', height: 160 }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={distributionData} margin={{ top: 10, right: 10, left: 0, bottom: 5 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="bracket" tick={{ fontSize: 9 }} stroke="#64748b" />
              <YAxis tick={{ fontSize: 9 }} stroke="#64748b" />
              <Tooltip
                formatter={(val) => [val != null ? String(val) : '', `${idx} index value`]}
                contentStyle={{ fontSize: '11px', borderRadius: '4px', background: '#fff', border: '1px solid #d8e3f0' }}
              />
              <Bar dataKey="value" fill={color} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-card-label">Mean {idx}</div>
          <div className="kpi-card-value">{stat.mean.toFixed(3)}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-label">Median {idx}</div>
          <div className="kpi-card-value">{stat.median.toFixed(3)}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-label">Target Coverage</div>
          <div className="kpi-card-value text-emerald-600">{(stat.target_fraction * 100).toFixed(1)}%</div>
        </div>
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
    { band: 'VV Backscatter', db: Number(stats.mean_vv_db.toFixed(2)), fill: '#3b82f6' },
    { band: 'VH Backscatter', db: Number(stats.mean_vh_db.toFixed(2)), fill: '#10b981' },
    { band: 'VV - VH Difference', db: Number(stats.mean_vv_vh_difference_db.toFixed(2)), fill: '#f59e0b' },
  ];

  const surfaceData = [
    { name: 'Low backscatter', value: Number((stats.low_backscatter_fraction * 100).toFixed(1)), fill: '#0ea5e9' },
    { name: 'Strong backscatter', value: Number((stats.strong_backscatter_fraction * 100).toFixed(1)), fill: '#ef4444' },
    { name: 'Intermediate backscatter', value: Number((Math.max(0, 1 - stats.low_backscatter_fraction - stats.strong_backscatter_fraction) * 100).toFixed(1)), fill: '#84cc16' },
  ];

  return (
    <div className="chart-section">
      <div className="chart-section-header">
        <h3>
          <BarChart2 size={12} className="inline mr-1" /> Sentinel-1 SAR Polarimetric Analytics
        </h3>
        <span>Terrain-Corrected dB Values</span>
      </div>
      <div className="chart-grid">
        <div className="chart-card">
          <div className="chart-card-title">Backscatter Intensity (dB)</div>
          <div style={{ width: '100%', height: 180 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={barData} margin={{ top: 10, right: 10, left: 0, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="band" tick={{ fontSize: 9 }} stroke="#64748b" />
                <YAxis tick={{ fontSize: 9 }} unit=" dB" stroke="#64748b" />
                <Tooltip
                  formatter={(val) => [val != null ? `${String(val)} dB` : '', 'Backscatter']}
                  contentStyle={{ fontSize: '11px', borderRadius: '4px', background: '#fff', border: '1px solid #d8e3f0' }}
                />
                <Bar dataKey="db" radius={[4, 4, 0, 0]} fill="#3b82f6" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="chart-card">
          <div className="chart-card-title">Surface Scatter Partition (%)</div>
          <div style={{ width: '100%', height: 180 }}>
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
                  contentStyle={{ fontSize: '11px', borderRadius: '4px', background: '#fff', border: '1px solid #d8e3f0' }}
                />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
      <div className="metric-chips-row">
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

export default function EvidencePanel({
  mode,
  uploaded = false,
  report = false,
}: {
  mode?: AnalysisMode;
  uploaded?: boolean;
  report?: boolean;
}) {
  const [view, setView] = useState<"both" | "images" | "graphs">("images");
  const {
    resultQuery,
    place,
    status,
    scene,
    analysis,
    changeAnalysis,
    sarAnalysis,
    landcoverAnalysis,
    imageUrl,
    beforeImageUrl,
    afterImageUrl,
    evidenceImageUrl,
    beforeEvidenceImageUrl,
    afterEvidenceImageUrl,
    imageSources,
    imageErrors,
    searchNotice,
    queryPlan,
    infrastructureBefore,
    infrastructureAfter,
    infrastructureHistory,
    trace,
    describeBBox,
    downloadReport,
    completedAt,
    historyError,
    reportExporting,
    reportExportError,
  } = useSatQuery();
  const matches =
    resultQuery &&
    (!mode ||
      (resultQuery.analysis_mode === mode &&
        (resultQuery.source === 'uploaded_geotiff') === uploaded));
  if (!matches)
    return (
      <div className="module-empty" aria-live="polite">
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
            : 'Choose an area and run an analysis, or upload an RGB GeoTIFF.'}
        </span>
        {resultQuery && (
          <Link className="module-link" href="/reports">
            View the latest result
          </Link>
        )}
      </div>
    );
  const requiredImages = changeAnalysis ? ['before', 'after'] : sarAnalysis ? ['image'] : ['image', 'evidence'];
  const imagePending = requiredImages.some(slot => {
    const source = slot === 'before' ? beforeImageUrl : slot === 'after' ? afterImageUrl : slot === 'evidence' ? evidenceImageUrl : imageUrl;
    return !source && !imageErrors[slot as keyof typeof imageErrors];
  });
  return (
    <div className="evidence-view">
      {report && <p className="module-note">Completed {completedAt ? new Date(completedAt).toLocaleString() : 'in this session'} · Original area: {Array.isArray(resultQuery.bbox) ? resultQuery.bbox.join(', ') : 'Uploaded raster'}</p>}
      {Array.isArray(resultQuery.bbox) && resultQuery.bbox.length === 4 && (
        <p className="area-description"><b>Analysed area:</b> {describeBBox(resultQuery.bbox as [number, number, number, number]).summary}.</p>
      )}
      {searchNotice && <output className="module-note">{searchNotice}</output>}
      {queryPlan && <p className="module-note">AI understood this as {queryPlan.mode} analysis using {queryPlan.mode === 'sar' ? 'Sentinel-1 radar' : queryPlan.mode === 'landcover' ? 'experimental land cover' : queryPlan.index.toUpperCase()}{queryPlan.mode === 'change' ? `, ${queryPlan.before_year} to ${queryPlan.after_year}` : ''}. Area: {place}.</p>}
      <div className="result-status">
        <i />
        <span>
          {landcoverAnalysis
            ? 'MODEL LAND-COVER ESTIMATE'
            : changeAnalysis
              ? 'VERIFIED BI-TEMPORAL RESULT'
              : sarAnalysis
                ? 'VERIFIED SENTINEL-1 SAR RESULT'
                : 'VERIFIED SCENE RESULT'}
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
      {sarAnalysis && sarAnalysis.statistics.valid_fraction < .5 && <p className="model-notice" role="note">Only {(sarAnalysis.statistics.valid_fraction*100).toFixed(1)}% of this area has valid radar pixels. Dark masked regions are missing observations; measurements describe the available pixels only. Try another date window for better coverage.</p>}
      {Object.entries(imageSources).map(([slot, source]) => <p className="module-note" key={`caption-${slot}`}>{slot} · {source.collection} · contributing dates: {[...new Set(source.sources.map(tile => tile.datetime.slice(0,10)))].join(", ")}. PNG dimensions do not add source detail; masking and resampling can limit clarity.</p>)}
      <fieldset className="result-view-controls">
        <legend className="sr-only">Result view</legend>
        {([['images', 'Images'], ['graphs', 'Graphs'], ['both', 'Images and graphs']] as const).map(([value, label]) => (
          <button key={value} type="button" aria-pressed={view === value} onClick={() => setView(value)}>{label}</button>
        ))}
      </fieldset>
      {view !== 'graphs' && (landcoverAnalysis && imageUrl && evidenceImageUrl ? (
        <div className="comparison-images">
          <div className="result-image">
            <EvidenceImage
              key={imageUrl} src={imageUrl} slot="image"
              alt={uploaded ? "Uploaded RGB source image" : "RGB preview derived from input multispectral reflectance"}
            />
            <div className="image-caption">SOURCE · RGB</div>
          </div>
          <div className="result-image">
            <EvidenceImage
              key={evidenceImageUrl} src={evidenceImageUrl} slot="evidence"
              alt="Model-predicted land-cover class mask; classes listed below"
            />
            <div className="image-caption">DL · PREDICTED CLASSES</div>
          </div>
        </div>
      ) : changeAnalysis ? (
        <div className="comparison-images">
          <div className="result-image">
            <EvidenceImage
                key={beforeImageUrl} src={beforeImageUrl} slot="before"
                alt={`Sentinel-2 before scene from ${new Date(changeAnalysis.before_scene.datetime).getUTCFullYear()}`}
              />
            <div className="image-caption">
              BEFORE ·{' '}
              {new Date(
                changeAnalysis.before_scene.datetime,
              ).toLocaleDateString()}
            </div>
          </div>
          <div className="result-image">
            <EvidenceImage
                key={afterImageUrl} src={afterImageUrl} slot="after"
                alt={`Sentinel-2 after scene from ${new Date(changeAnalysis.after_scene.datetime).getUTCFullYear()}`}
              />
            <div className="image-caption">
              AFTER ·{' '}
              {new Date(
                changeAnalysis.after_scene.datetime,
              ).toLocaleDateString()}
            </div>
          </div>
          {(['before', 'after'] as const).map((period) => {
            const src = period === 'before' ? beforeEvidenceImageUrl : afterEvidenceImageUrl;
            const signal = changeAnalysis.index.toUpperCase();
            return (
              <div className="result-image" key={`${period}-evidence`}>
                <EvidenceImage
                  key={src} src={src} slot={`${period}Evidence`}
                  alt={`${signal} measured-index visualization, ${period} period`}
                />
                <div className="image-caption">{period.toUpperCase()} · {signal} HIGHLIGHT</div>
              </div>
            );
          })}
        </div>
      ) : sarAnalysis ? (
        <div className="result-image">
          <EvidenceImage
            key={imageUrl} src={imageUrl} slot="image"
            alt="Terrain-corrected Sentinel-1 VV and VH radar visualization"
          />
          <div className="image-caption">SAR · TERRAIN-CORRECTED VV/VH</div>
        </div>
      ) : analysis ? (
        <div className="comparison-images">
          <div className="result-image">
            <EvidenceImage
                key={imageUrl} src={imageUrl} slot="image"
                alt="Retrieved Sentinel-2 true-colour scene"
              />
            <div className="image-caption">TRUE COLOR · B04/B03/B02</div>
          </div>
          <div className="result-image">
            <EvidenceImage
              key={evidenceImageUrl} src={evidenceImageUrl} slot="evidence"
              alt={`${analysis.statistics.index.toUpperCase()} measured-index visualization`}
            />
            <div className="image-caption">
              EVIDENCE · {analysis.statistics.index.toUpperCase()} HIGHLIGHT
            </div>
          </div>
        </div>
      ) : (
        <div className="result-image">
          <div className="image-caption">NO IMAGE</div>
        </div>
      ))}
      {landcoverAnalysis ? (
        <>
          <div className="answer-card verified">
            <p>EXPERIMENTAL MODEL ESTIMATE · LOCAL DL</p>
            <h2>{landcoverAnalysis.answer}</h2>
            <span>
              {landcoverAnalysis.model} · valid sampled pixels{' '}
              {(landcoverAnalysis.valid_fraction * 100).toFixed(1)}%.
            </span>
            <ul className="landcover-legend">
              {landcoverAnalysis.classes.map((item) => (
                <li key={item.id}>
                  <i style={{ backgroundColor: item.color }} /> {item.label}:{' '}
                  {(item.fraction * 100).toFixed(1)}%
                </li>
              ))}
            </ul>
            <ul>
              {landcoverAnalysis.limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
            {landcoverAnalysis.raster && (
              <span>
                Uploaded source: {landcoverAnalysis.raster.filename} ·{' '}
                {landcoverAnalysis.raster.crs}
              </span>
            )}
          </div>
          {view !== 'images' && (<LandcoverCharts validFraction={landcoverAnalysis.valid_fraction} classes={landcoverAnalysis.classes} bbox={resultQuery?.bbox as number[] | null} />)}
        </>
      ) : changeAnalysis ? (
        <>
          <div className="answer-card verified">
            <p>VERIFIED CHANGE RESULT · {changeAnalysis.index.toUpperCase()}</p>
            <h2>{changeAnalysis.answer}</h2>
            <span>
              Estimated gain {changeAnalysis.estimated_gain_km2.toFixed(2)} km² ·
              loss {changeAnalysis.estimated_loss_km2.toFixed(2)} km² · data
              quality {(changeAnalysis.confidence * 100).toFixed(0)}%.
            </span>
            <ul>
              {changeAnalysis.limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          </div>
          {view !== 'images' && (<ChangeCharts change={changeAnalysis} history={infrastructureHistory} />)}
        </>
      ) : sarAnalysis ? (
        <>
          <div className="answer-card verified">
            <p>VERIFIED SAR RESULT · VV/VH</p>
            <h2>{sarAnalysis.answer}</h2>
            <span>
              Mean VV {sarAnalysis.statistics.mean_vv_db.toFixed(2)} dB · mean VH{' '}
              {sarAnalysis.statistics.mean_vh_db.toFixed(2)} dB · valid coverage{' '}
              {(sarAnalysis.statistics.valid_fraction * 100).toFixed(1)}%.
            </span>
            <ul>
              {sarAnalysis.limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          </div>
          {view !== 'images' && (<SarCharts sar={sarAnalysis} />)}
        </>
      ) : analysis ? (
        <>
          <div className="answer-card verified">
            <p>
              VERIFIED SPECTRAL RESULT · {analysis.statistics.index.toUpperCase()}
            </p>
            <h2>{analysis.answer}</h2>
            <span>
              Threshold {analysis.statistics.index.toUpperCase()} &gt; {analysis.statistics.target_threshold ?? ({ndvi:0.3,ndwi:0.2,ndbi:0.1}[analysis.statistics.index])} (dimensionless).{' '}
              Data-quality score {(analysis.confidence * 100).toFixed(0)}% · valid
              pixels {(analysis.statistics.valid_fraction * 100).toFixed(1)}%.
              This is measured evidence, not a simulated model confidence.
            </span>
            <ul>
              {analysis.limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          </div>
          {view !== 'images' && (<SpectralCharts analysis={analysis} />)}
        </>
      ) : (
        <div className="answer-card simulated">
          <p>NO VERIFIED RESULT</p>
          <h2>Run a supported vegetation, water, or built-up query.</h2>
        </div>
      )}
      {report && scene && !changeAnalysis && (
        <div className="scene-details">
          <span>Catalogue search reference</span>
          <b>{scene.id}</b>
          <span>{new Date(scene.datetime).toLocaleString()}</span>
        </div>
      )}
      {report &&
        Object.entries(imageSources).map(([label, source]) => (
          <details className="processing-sources" key={label}>
            <summary>
              {label} · {source.sources.length} contributing satellite tile
              {source.sources.length === 1 ? '' : 's'}
            </summary>
            <p>
              {source.collection} · {source.mosaicking_order} ·{' '}
              {source.description}
            </p>
            <ul>
              {source.sources.map((tile) => (
                <li key={tile.id}>
                  <b>Tile {tile.id}</b> ·{' '}
                  {new Date(tile.datetime).toLocaleString()}
                  <br />
                  {tile.data_path}
                </li>
              ))}
            </ul>
            <p>Raster SHA-256: {source.raster_sha256}</p>
          </details>
        ))}
      {changeAnalysis && infrastructureBefore && infrastructureAfter && (
        <div className="infrastructure-history">
          <p>MAPPED INFRASTRUCTURE HISTORY · OSM</p>
          <div className="history-year-grid">
            <section>
              <b>{infrastructureBefore.year}</b>
              <span>
                {infrastructureBefore.building_count.toLocaleString()} buildings
              </span>
              <span>
                {infrastructureBefore.road_length_km.toLocaleString()} km roads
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
              <span>
                {infrastructureAfter.road_length_km.toLocaleString()} km roads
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
          {infrastructureHistory && (
            <p className="module-note">
              {infrastructureHistory.source}
              {infrastructureHistory.retrieved_at &&
                ` · Retrieved ${infrastructureHistory.retrieved_at}`}
            </p>
          )}
        </div>
      )}
      {changeAnalysis && historyError && <output className="module-note">{historyError}</output>}
      {report && (
        <div className="tool-chain">
          <p>EXECUTION TRACE</p>
          {trace.map((step) => (
            <span key={step.name}>
              {step.name} · {step.duration_ms} ms
            </span>
          ))}
        </div>
      )}
      {report && (
        <button
          className="report-button"
          onClick={downloadReport}
          disabled={!resultQuery || status === 'searching' || reportExporting || imagePending}
        >
          <Download size={13} /> {imagePending ? 'Waiting for image results…' : 'Download JSON report'}
        </button>
      )}
      {report && reportExportError && <p className="api-error" role="alert">{reportExportError}</p>}
      <Link className="module-link" href={report ? '/query' : '/reports'}>
        {report ? 'Ask another question' : 'View sources and export report'}
      </Link>
    </div>
  );
}
