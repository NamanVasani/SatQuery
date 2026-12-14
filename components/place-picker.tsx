'use client';
import { useId, useMemo } from 'react';
import { ChevronDown, Search } from 'lucide-react';
import { useSatQuery } from '@/components/satquery-provider';
import UseMyLocation from '@/components/use-my-location';
import AreaMap from '@/components/area-map';
/** `map`: show the country-only area map under the picker (every module except Home, which has its globe). */
/** wholeCountry: this page treats a country on its own as the whole country (Night lights). */
export default function PlacePicker({ map = false, wholeCountry = false }: { map?: boolean; wholeCountry?: boolean }) {
  const listId = useId();
  const {
    place,
    setPlace,
    placeOptions,
    resolvePlace,
    status,
    hasSelectedLocation,
    bboxLabel,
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
  const controls = (
    <div className="place-picker">
      <label className="search-box">
        <Search size={16} />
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
        <ChevronDown size={15} />
      </label>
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
      {hasSelectedLocation && !wholeCountry && (
        <div className="coordinate-box" title="Bounding box (WGS84: west, south, east, north)">
          <span>Coordinates</span>
          <code>{bboxLabel}</code>
        </div>
      )}
      {hasSelectedLocation && wholeCountry && pickedActive && selectedOption?.kind === 'country' ? (
        <p className="area-description">
          <b>Analysed area:</b> the whole of {selectedOption.countryName || selectedOption.label}, cut out along its border.
        </p>
      ) : hasSelectedLocation && (
        <p className="area-description">
          <b>Analysed area:</b> {areaDescription.size}, centred {areaDescription.near || `at ${areaDescription.centre}`}.
          {pickedActive && selectedOption?.coversWhole && ` This covers the whole ${selectedOption.kind === 'country' ? 'country' : 'state'}.`}
          {pickedActive && selectedOption && !selectedOption.coversWhole && selectedOption.kind !== 'city' &&
            ` This ${selectedOption.kind} is larger than the 2° (~220 km) satellite processing limit, so a sample box at its centre is used. Pick a ${selectedOption.kind === 'country' ? (selectedOption.country === 'IND' ? 'state' : 'city') : 'city'} below, or search a smaller place above.`}
        </p>
      )}
      <small className="module-note">Search a country, then pick a state or city from the list or click the map.</small>
      {locationError && (
        <p className="api-error" role="alert">
          {locationError}
        </p>
      )}
      {locationDataError && <div className="api-error" role="alert">{locationDataError} <button type="button" onClick={retryLocations}>Retry location data</button></div>}
    </div>
  );
  // Map modules: these controls go in the left box of row 1, the map on the right.
  return map ? <AreaMap before={controls} wholeCountry={wholeCountry} /> : controls;
}
