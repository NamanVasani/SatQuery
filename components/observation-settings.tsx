'use client';
import { CalendarDays, CloudSun } from 'lucide-react';
import { Slider } from '@/components/ui/slider';
import { useSatQuery } from '@/components/satquery-provider';
import type { AnalysisMode } from '@/lib/modules';
export default function ObservationSettings({ mode }: { mode: AnalysisMode }) {
  const {
    status,
    dateFrom,
    setDateFrom,
    dateTo,
    setDateTo,
    beforeYear,
    setBeforeYear,
    afterYear,
    setAfterYear,
    changeIndex,
    setChangeIndex,
    cloud,
    setCloud,
    resolution,
    setResolution,
  } = useSatQuery();
  return (
    <fieldset
      className="observation-settings"
      disabled={status === 'searching'}
    >
      <legend>Observation settings</legend>
      {mode !== 'change' ? (
        <div className="date-grid">
          <label>
            FROM
            <div>
              <CalendarDays size={14} />
              <input
                type="date"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
              />
            </div>
          </label>
          <label>
            TO
            <div>
              <CalendarDays size={14} />
              <input
                type="date"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
              />
            </div>
          </label>
        </div>
      ) : (
        <div className="history-controls">
          <label>
            BEFORE YEAR
            <select
              value={beforeYear}
              onChange={(event) => setBeforeYear(event.target.value)}
            >
              {Array.from({ length: 10 }, (_, index) =>
                String(2017 + index),
              ).map((year) => (
                <option key={year} value={year}>
                  {year}
                </option>
              ))}
            </select>
          </label>
          <label>
            AFTER YEAR
            <select
              value={afterYear}
              onChange={(event) => setAfterYear(event.target.value)}
            >
              {Array.from({ length: 10 }, (_, index) =>
                String(2017 + index),
              ).map((year) => (
                <option key={year} value={year}>
                  {year}
                </option>
              ))}
            </select>
          </label>
          <label>
            CHANGE SIGNAL
            <select
              value={changeIndex}
              onChange={(event) =>
                setChangeIndex(event.target.value as 'ndbi' | 'ndvi' | 'ndwi')
              }
            >
              <option value="ndbi">Built-up · NDBI</option>
              <option value="ndvi">Vegetation · NDVI</option>
              <option value="ndwi">Water · NDWI</option>
            </select>
          </label>
        </div>
      )}
      {mode !== 'sar' && (
        <>
          <div className="cloud-row">
            <span>
              <CloudSun size={15} /> Maximum cloud cover
            </span>
            <b>{cloud[0]}%</b>
          </div>
          <Slider
            value={cloud}
            min={0}
            max={80}
            step={1}
            onValueChange={(value) =>
              setCloud(Array.isArray(value) ? [...value] : [value])
            }
            aria-label="Maximum cloud cover"
          />
        </>
      )}
      {mode === 'landcover' ? (
        <p className="module-note">
          The DL model uses 512 × 512 sampled multispectral pixels (RGB for uploads).
        </p>
      ) : (
        <div className="output-settings">
          <p>Image output size</p>
          <div className="resolution-toggle">
            {['512', '1024'].map((s) => (
              <button
                key={s}
                className={resolution === s ? 'active' : ''}
                onClick={() => setResolution(s)}
              >
                {s} × {s}
              </button>
            ))}
          </div>
        </div>
      )}
    </fieldset>
  );
}
