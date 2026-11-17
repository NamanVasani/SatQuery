'use client';
import Link from 'next/link';
import { ScanSearch, Sparkles } from 'lucide-react';
import { Button } from '@/components/ui/button';
import PlacePicker from '@/components/place-picker';
import ObservationSettings from '@/components/observation-settings';
import EvidencePanel from '@/components/evidence-panel';
import { useSatQuery } from '@/components/satquery-provider';
import { MODULES, ANALYSIS_ROUTES } from '@/lib/modules';
import type { AnalysisMode } from '@/lib/modules';

export default function AnalysisWorkspace({ mode }: { mode: AnalysisMode }) {
  const workspace = useSatQuery();
  const {
    status,
    hasSelectedLocation,
    error,
    beforeYear,
    afterYear,
    changeIndex,
    setChangeIndex,
    question,
    setQuestion,
    setQueryPlan,
    runAnalysis,
    runChangeAnalysis,
    runSarAnalysis,
    runLandcover,
  } = workspace;
  const moduleInfo = MODULES.find(
    (item) => item.href === ANALYSIS_ROUTES[mode],
  )!;
  const run = () => {
    if (status === 'searching' || !hasSelectedLocation) return;
    setQueryPlan(null);
    if (mode === 'change') void runChangeAnalysis();
    else if (mode === 'sar') void runSarAnalysis();
    else if (mode === 'landcover') void runLandcover();
    else void runAnalysis(changeIndex);
  };
  return (
    <section className="module-page">
      <header className="page-heading">
        <p>SATELLITE ANALYSIS</p>
        <h1>{moduleInfo.title}</h1>
        <span>{moduleInfo.description}</span>
      </header>
      {mode === 'landcover' && (
        <p className="module-info-note" role="note">
          About this model: it sorts each pixel into four broad classes (water,
          trees, built-up, other land). It is an estimate, not a map of
          individual buildings or roads. Choose an area and click “Estimate land
          cover with DL” to see the result.
        </p>
      )}
      <div className="analysis-workspace">
        <section className="module-card analysis-controls">
          <h2>Configure analysis</h2>
          <div className="analysis-settings">
            <PlacePicker />
            <ObservationSettings mode={mode} />
            {mode === 'current' && (
              <label className="module-field">
                Spectral index
                <select
                  value={changeIndex}
                  onChange={(event) =>
                    setChangeIndex(
                      event.target.value as 'ndbi' | 'ndvi' | 'ndwi',
                    )
                  }
                  disabled={status === 'searching'}
                >
                  <option value="ndbi">Built-up · NDBI</option>
                  <option value="ndvi">Vegetation · NDVI</option>
                  <option value="ndwi">Water · NDWI</option>
                </select>
              </label>
            )}
            {(mode === 'current' || mode === 'sar') && (
              <label className="module-field">
                {mode === 'sar' ? 'Radar question' : 'Analysis question'}
                <textarea
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                  maxLength={500}
                  disabled={status === 'searching'}
                />
              </label>
            )}
          </div>
          <Button
            className="run-button"
            onClick={run}
            disabled={status === 'searching' || !hasSelectedLocation}
          >
            {status === 'searching' ? (
              <>
                <ScanSearch className="animate-pulse" /> Running analysis…
              </>
            ) : (
              <>
                <Sparkles />
                {mode === 'change'
                  ? `Compare ${beforeYear} → ${afterYear}`
                  : mode === 'landcover'
                    ? 'Estimate land cover with DL'
                    : mode === 'sar'
                      ? 'Analyze Sentinel-1 SAR'
                      : 'Analyze real satellite scene'}
              </>
            )}
          </Button>
          {error && (
            <p className="api-error" role="alert">
              {error}
            </p>
          )}
          <Link className="module-link" href="/query">
            Let AI choose a tool instead →
          </Link>
        </section>
        <section
          className="module-card result-panel"
          aria-label="Analysis result"
        >
          <h2>Result & imagery</h2>
          <EvidencePanel mode={mode} />
        </section>
      </div>
    </section>
  );
}
