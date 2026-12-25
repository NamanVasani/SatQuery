'use client';
import { useId, useMemo } from 'react';
import { ChevronDown, Globe } from 'lucide-react';
import { useSatQuery } from '@/components/satquery-provider';
import UseMyLocation from '@/components/use-my-location';
import AreaMap from '@/components/area-map';
import { placeName } from '@/lib/square-area';
/** `map`: show the country-only area map under the picker (every module except Home, which has its globe). */
/** wholeCountry: this page treats a country on its own as the whole country (Night lights). */
export default function PlacePicker({ map = false, wholeCountry = false, hint = true }: { map?: boolean; wholeCountry?: boolean; hint?: boolean }) {
  const listId = useId();
  const {
    place,
    setPlace,
    placeOptions,
    resolvePlace,
    status,
    hasSelectedLocation,
    areaDescription,
    selectedOption,
    locationError,
    locationDataError,
    retryLocations,
  } = useSatQuery();
  const bbox = useSatQuery().bbox;
  // Notes about a picked country/state apply only while its box is still the active area.
  const pickedActive = Boolean(selectedOption && selectedOption.bbox.every((value, index) => value === bbox[index]));
  // Step 2: after a country, offer its states (India) or its cities (elsewhere).
  const country = selectedOption?.country ?? '';
  const refineKind = country === 'IND' ? 'state' : 'city';
  const refineOptions = useMemo(
    () =>
      country
        ? placeOptions
            .filter((option) => option.country === country && option.kind === refineKind)
            .sort((a, b) => a.label.localeCompare(b.label))
        : [],
    [placeOptions, country, refineKind],
  );
  const countryLabel = placeOptions.find((option) => option.kind === 'country' && option.country === country)?.label;
  const searchBox = (extra = '') => (
    <div className={`search-card${extra}`}>
    <span className="search-card-title">Country</span>
    <label className="search-box">
      <Globe size={22} aria-hidden="true" />
      <input
        list={listId}
        value={place}
        onChange={(event) => {
          setPlace(event.target.value);
          if (
            placeOptions.some((option) => option.kind === 'country' && option.label === event.target.value)
          )
            resolvePlace(event.target.value, true);
        }}
        onKeyDown={(event) => {
          if (event.key === 'Enter') {
            event.preventDefault();
            resolvePlace(event.currentTarget.value, true);
          }
        }}
        placeholder="Search a country"
        aria-label="Search a country"
        disabled={status === 'searching'}
      />
      <button
        type="button"
        className="search-card-open"
        aria-label="Show country list"
        disabled={status === 'searching'}
        onClick={(event) => {
          const input = event.currentTarget.parentElement?.querySelector('input');
          if (!input) return;
          input.focus();
          try { (input as HTMLInputElement & { showPicker?: () => void }).showPicker?.(); } catch { /* browser without list picker */ }
        }}
      >
        <ChevronDown size={20} aria-hidden="true" />
      </button>
    </label>
    </div>
  );
  const controls = (
    <div className="place-picker">
      {searchBox(map ? ' search-box-desktop' : '')}
      <datalist id={listId}>
          {placeOptions.filter((option) => option.kind === 'country').map((option, index) => (
            <option
              key={`${option.kind}-${option.label}-${index}`}
              value={option.label}
            >
              {option.label}
            </option>
          ))}
        </datalist>
      <UseMyLocation />
      {selectedOption && (
        <label className="refine-place">
          <span>{refineKind === 'state' ? 'State / union territory' : 'City'} in {selectedOption.countryName}</span>
          {refineOptions.length ? (
            <select
              value={selectedOption.kind === 'country' ? '' : selectedOption.label}
              disabled={status === 'searching'}
              onChange={(event) => resolvePlace(event.target.value || countryLabel || '')}
            >
              <option value="">{selectedOption.kind === 'country' && !selectedOption.coversWhole && !wholeCountry ? 'Whole country (sample box only)' : 'Whole country'}</option>
              {selectedOption.kind !== 'country' && selectedOption.kind !== refineKind && (
                <option value={selectedOption.label}>{selectedOption.label.replace(/ — (state\/province|city)$/, '')} ({selectedOption.kind})</option>
              )}
              {refineOptions.map((option) => (
                <option key={option.label} value={option.label}>
                  {option.label.replace(/ — (state\/province|city)$/, '').replace(`, ${option.countryName}`, '')}
                </option>
              ))}
            </select>
          ) : (
            <small>No {refineKind} list is available for this country; the country sample box is used.</small>
          )}
        </label>
      )}
      {hasSelectedLocation && wholeCountry && pickedActive && selectedOption?.kind === 'country' ? (
        <p className="area-description">
          <b>Analysed area:</b> the whole of {selectedOption.countryName || selectedOption.label}, cut out along its border.
        </p>
      ) : hasSelectedLocation && !wholeCountry ? (
        <p className="area-description">
          {pickedActive ? (
            <>Click the map to put your square inside {placeName(selectedOption!)}.</>
          ) : (
            <><b>Analysed area:</b> {areaDescription.size} square inside {place}.</>
          )}
        </p>
      ) : hasSelectedLocation && (
        <p className="area-description">
          <b>Analysed area:</b> {areaDescription.size}
          {pickedActive && selectedOption
            ? selectedOption.coversWhole
              ? `, the whole of ${placeName(selectedOption)}`
              : ` at the centre of ${placeName(selectedOption)}. ${placeName(selectedOption)} is larger than the 2° (about 220 km) satellite limit, so a box at its centre is used. Pick a smaller place in the list for another part`
            : ` inside ${place}`}.
        </p>
      )}
      {hint && <small className="module-note">Search a country, then pick a state or city from the list, or click the map to put a square there.</small>}
      {locationError && (
        <p className="api-error" role="alert">
          {locationError}
        </p>
      )}
      {locationDataError && <div className="api-error" role="alert">{locationDataError} <button type="button" onClick={retryLocations}>Retry location data</button></div>}
    </div>
  );
  // Map modules: these controls go in the left box of row 1, the map on the right.
  return map ? <AreaMap before={controls} top={searchBox(' search-box-phone')} wholeCountry={wholeCountry} /> : controls;
}
