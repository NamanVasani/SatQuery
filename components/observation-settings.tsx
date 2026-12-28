'use client';
import { CalendarDays, CloudSun } from 'lucide-react';
import { Slider } from '@/components/ui/slider';
import { useSatQuery } from '@/components/satquery-provider';
import { useAuth } from '@/components/auth-provider';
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
    bbox,
  } = useSatQuery();
  const { light } = useAuth();
  // Ground size of one picture pixel. Sentinel-2's sharpest detail is 10 m, so a big box
  // in a small picture looks blurry however good the satellite is.
  const [west, south, east] = bbox;
  const widthM = Math.abs(east - west) * 111320 * Math.cos((((south + bbox[3]) / 2) * Math.PI) / 180);
  const metresPerPixel = (size: number) => Math.max(1, Math.round(widthM / size));
  const detail = metresPerPixel(light ? 1024 : 1920);
  return (
    <fieldset
      className="observation-settings"
      disabled={status === 'searching'}
    >
      <legend>Observation settings</legend>
      {mode !== 'change' ? (
        <div className="date-grid">
          <label>
            From date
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
            To date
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
            Before year
            <select
              value={beforeYear}
              onChange={(event) => setBeforeYear(event.target.value)}
            >
              {Array.from({ length: new Date().getFullYear() - 2016 }, (_, index) =>
                String(2017 + index),
              ).map((year) => (
                <option key={year} value={year}>
                  {year}
                </option>
              ))}
            </select>
          </label>
          <label>
            After year
            <select
              value={afterYear}
              onChange={(event) => setAfterYear(event.target.value)}
            >
              {Array.from({ length: new Date().getFullYear() - 2016 }, (_, index) =>
                String(2017 + index),
              ).map((year) => (
                <option key={year} value={year}>
                  {year}
                </option>
              ))}
            </select>
          </label>
          <label>
            Change signal
            <select
              value={changeIndex}
              onChange={(event) =>
                setChangeIndex(event.target.value as 'ndbi' | 'ndvi' | 'ndwi')
              }
            >
              <option value="ndbi">Built-up surfaces</option>
              <option value="ndvi">Vegetation</option>
              <option value="ndwi">Surface water</option>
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
      {mode === 'landcover' ? null : (
        <p className="detail-hint" aria-live="polite">
          {light ? "Picture" : "Full HD picture"} · about {detail} m per pixel
          {detail <= 10 ? ' (full satellite detail).' : ' · draw a smaller box for more ground detail.'}
        </p>
      )}
    </fieldset>
  );
}
