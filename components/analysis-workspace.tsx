'use client';
import Link from 'next/link';
import { useState } from 'react';
import { ScanSearch, Sparkles } from 'lucide-react';
import { Button } from '@/components/ui/button';
import PlacePicker from '@/components/place-picker';
import ObservationSettings from '@/components/observation-settings';
import EvidencePanel from '@/components/evidence-panel';
import { useSatQuery } from '@/components/satquery-provider';
import { MODULES, ANALYSIS_ROUTES } from '@/lib/modules';
import type { AnalysisMode } from '@/lib/modules';

// Only questions the tools can really answer; other questions belong elsewhere
// (comparisons in Historical Change, free wording in AI Query).
export const OPTICAL_QUESTIONS = [
  { index: 'ndvi', label: 'How much of this area is covered by vegetation?' },
  { index: 'ndwi', label: 'How much of this area is covered by surface water?' },
  { index: 'ndbi', label: 'How much of this area is built-up (buildings, roads, paved ground)?' },
] as const;
export const SAR_QUESTIONS = [
  { index: 'ndwi', label: 'Is there surface water or a flood signal?' },
  { index: 'ndbi', label: 'How much of this area has rough surfaces (buildings, rocks, rough ground)?' },
] as const;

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
    setQueryPlan,
    runAnalysis,
    runChangeAnalysis,
    runSarAnalysis,
    runLandcover,
  } = workspace;
  const [sarIndex, setSarIndex] = useState<'ndwi' | 'ndbi'>('ndwi');
  const moduleInfo = MODULES.find(
    (item) => item.href === ANALYSIS_ROUTES[mode],
  )!;
  const run = () => {
    if (status === 'searching' || !hasSelectedLocation) return;
    setQueryPlan(null);
    if (mode === 'change') void runChangeAnalysis();
    else if (mode === 'sar')
      void runSarAnalysis(sarIndex, SAR_QUESTIONS.find((item) => item.index === sarIndex)!.label);
    else if (mode === 'landcover') void runLandcover();
    else void runAnalysis(changeIndex, OPTICAL_QUESTIONS.find((item) => item.index === changeIndex)!.label);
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
          This sorts the area into four broad classes (water, trees, built-up,
          other land). It is an estimate, not a map of individual buildings or
          roads. Choose an area and click “Estimate land cover” to see the
          result.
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
                Question
                <select
                  aria-label="Optical question"
                  value={changeIndex}
                  onChange={(event) =>
                    setChangeIndex(event.target.value as 'ndbi' | 'ndvi' | 'ndwi')
                  }
                  disabled={status === 'searching'}
                >
                  {OPTICAL_QUESTIONS.map((item) => (
                    <option key={item.index} value={item.index}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {mode === 'sar' && (
              <label className="module-field">
                Question
                <select
                  aria-label="Radar question"
                  value={sarIndex}
                  onChange={(event) => setSarIndex(event.target.value as 'ndwi' | 'ndbi')}
                  disabled={status === 'searching'}
                >
                  {SAR_QUESTIONS.map((item) => (
                    <option key={item.index} value={item.index}>
                      {item.label}
                    </option>
                  ))}
                </select>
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
                    ? 'Estimate land cover'
                    : mode === 'sar'
                      ? 'Answer with radar'
                      : 'Answer with satellite image'}
              </>
            )}
          </Button>
          {error && (
            <p className="api-error" role="alert">
              {error}
            </p>
          )}
          {mode !== 'current' && mode !== 'sar' && (
            <Link className="module-link" href="/query">
              Ask in your own words instead →
            </Link>
          )}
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
