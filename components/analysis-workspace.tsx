'use client';
import { plainError } from "@/lib/plain-text";
import { askForArea } from '@/lib/area-guard';
import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { ScanSearch, Sparkles } from 'lucide-react';
import { Button } from '@/components/ui/button';
import PlacePicker from '@/components/place-picker';
import ObservationSettings from '@/components/observation-settings';
import EvidencePanel from '@/components/evidence-panel';
import ReadyPlaces, { OwnPlaceCheck, RunError, useReadyOnly } from '@/components/ready-places';
import QuestionPicker from '@/components/question-picker';
import { useSatQuery } from '@/components/satquery-provider';
import { AskedNote, useAskHandoff } from '@/components/ask-handoff';
import type { AnalysisMode } from '@/lib/modules';
import {
  OPTICAL_QUESTIONS,
  SAR_QUESTIONS,
  SAR_SEA,
  SAR_TWO_DATE,
  type OpticalQuestionId,
  type SarQuestionId,
} from '@/lib/questions';

// Scroll only the panel's own scrolling container (the app frame), never the whole page,
// so the top bar stays in place.
function scrollToTop(element: HTMLElement) {
  let box = element.parentElement;
  while (box && !(/(auto|scroll)/.test(getComputedStyle(box).overflowY) && box.scrollHeight > box.clientHeight))
    box = box.parentElement;
  const offset = element.getBoundingClientRect().top - (box ? box.getBoundingClientRect().top : 0) - 16;
  if (box) box.scrollBy({ top: offset, behavior: 'smooth' });
  else window.scrollBy({ top: offset, behavior: 'smooth' });
}

const PAGE_INFO: Record<AnalysisMode, { title: string; description: string }> = {
  current: { title: 'Greenness today', description: 'Measure vegetation, leaf moisture, water, built-up and bare-soil signals from free satellite pictures.' },
  change: { title: 'Before / after', description: 'Compare two years with before/after pictures and measured changes.' },
  sar: { title: 'Radar measurements', description: 'Satellite radar sees through clouds: water, vegetation and rough surfaces; changes between two dates (floods, forest loss, construction, crops, landslides); ships and oil-like patches at sea.' },
  landcover: { title: 'Land types', description: 'Estimate how much of an area is water, trees, built-up or other land.' },
};

export default function AnalysisWorkspace({ mode }: { mode: AnalysisMode }) {
  const workspace = useSatQuery();
  const {
    status,
    areaReady,
    error,
    beforeYear,
    afterYear,
    setQueryPlan,
    analysis,
    sarAnalysis,
    runAnalysis,
    runChangeAnalysis,
    runSarAnalysis,
    runLandcover,
    runReady,
  } = workspace;
  const page = mode === 'current' ? '/analysis' : mode === 'change' ? '/change' : mode === 'sar' ? '/radar' : '/landcover';
  const readyOnly = useReadyOnly(page);
  const asked = useAskHandoff(page, () => undefined);
  const [opticalQuestion, setOpticalQuestion] = useState<OpticalQuestionId>('vegetation');
  const [sarQuestion, setSarQuestion] = useState<SarQuestionId>('surface_water');
  // A question routed from AI Query shows up as the picked card.
  const answeredOptical = analysis?.question_id;
  const answeredSar = sarAnalysis?.question_id;
  const [seen, setSeen] = useState({ optical: answeredOptical, sar: answeredSar });
  if (seen.optical !== answeredOptical || seen.sar !== answeredSar) {
    setSeen({ optical: answeredOptical, sar: answeredSar });
    if (answeredOptical) setOpticalQuestion(answeredOptical);
    if (answeredSar) setSarQuestion(answeredSar);
  }
  // Results sit below the settings: bring a finished answer into view.
  const resultRef = useRef<HTMLElement>(null);
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && status === 'complete' && resultRef.current) scrollToTop(resultRef.current);
    wasRunning.current = status === 'searching';
  }, [status]);
  const moduleInfo = PAGE_INFO[mode];
  const run = () => {
    if (status === 'searching') return;
    if (!areaReady) return askForArea();
    setQueryPlan(null);
    if (mode === 'change') void runChangeAnalysis();
    else if (mode === 'sar')
      void runSarAnalysis(undefined, SAR_QUESTIONS.find((item) => item.id === sarQuestion)!.label, sarQuestion);
    else if (mode === 'landcover') void runLandcover();
    else
      void runAnalysis(
        undefined,
        OPTICAL_QUESTIONS.find((item) => item.id === opticalQuestion)!.label,
        opticalQuestion,
      );
  };
  return (
    <section className="module-page">
      <header className="page-heading">
        <p>{mode === 'sar' ? 'Floods' : 'Land & change'}</p>
        <h1>{moduleInfo.title}</h1>
        <span>{moduleInfo.description}</span>
      </header>
      <AskedNote asked={asked} />
      <ReadyPlaces page={page} busy={status === 'searching'} onPick={runReady} />
      {mode === 'landcover' && (
        <p className="module-info-note" role="note">
          This sorts the area into four broad classes (water, trees, built-up,
          other land). It is an estimate, not a map of individual buildings or
          roads.{readyOnly ? '' : ' Choose an area and click “Estimate land types” to see the result.'}
        </p>
      )}
      <div className="analysis-workspace layout-a">
        <PlacePicker map readyOnly={readyOnly} sea={mode === 'sar' && SAR_SEA.includes(sarQuestion)} />
        <section className="module-card analysis-controls">
          <h2>{mode === 'current' || mode === 'sar' ? 'Question' : mode === 'change' ? 'Years to compare' : 'Land types'}</h2>
          <OwnPlaceCheck page={page} busy={status === 'searching'}>
          {mode === 'current' && (
            <QuestionPicker
              label="Optical question"
              questions={OPTICAL_QUESTIONS}
              value={opticalQuestion}
              onChange={setOpticalQuestion}
              disabled={status === 'searching'}
            />
          )}
          {mode === 'sar' && (
            <QuestionPicker
              label="Radar question"
              questions={SAR_QUESTIONS}
              value={sarQuestion}
              onChange={setSarQuestion}
              disabled={status === 'searching'}
            />
          )}
          {mode === 'sar' && SAR_TWO_DATE.includes(sarQuestion) && (
            <p className="module-info-note" role="note">
              This question compares the radar picture nearest your From date with the one nearest your To date.
              Set From before the event and To after it, at least 24 days apart.
            </p>
          )}
          <div className="run-box">
          <details className="advanced-settings" open={mode === 'change' || undefined}>
            <summary>{mode === 'change' ? 'Years and settings' : 'Advanced settings'}</summary>
            <ObservationSettings mode={mode} />
          </details>
          <Button
            className="run-button"
            onClick={run}
            disabled={status === 'searching'}
          >
            {status === 'searching' ? (
              <>
                <ScanSearch className="animate-pulse" /> Running analysis… <RunTimer />
              </>
            ) : (
              <>
                <Sparkles />
                {mode === 'change'
                  ? `Compare ${beforeYear} → ${afterYear}`
                  : mode === 'landcover'
                    ? 'Estimate land types'
                    : mode === 'sar'
                      ? 'Answer with radar'
                      : 'Answer with satellite image'}
              </>
            )}
          </Button>
          </div>
          </OwnPlaceCheck>
          <RunError message={error ? plainError(error) : ''} />
          {mode !== 'current' && mode !== 'sar' && (
            <Link className="module-link" href="/">
              Ask in your own words on Home →
            </Link>
          )}
        </section>
        <section
          ref={resultRef}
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

// Long satellite runs: show elapsed time so people know it is still working.
function RunTimer() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = window.setInterval(() => setSeconds(Math.round((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <span className="run-timer" aria-live="off">
      {seconds} s
    </span>
  );
}
