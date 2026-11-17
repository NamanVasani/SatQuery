'use client';
import { useId, useMemo } from 'react';
import { ChevronDown, Search } from 'lucide-react';
import { useSatQuery } from '@/components/satquery-provider';
export default function PlacePicker() {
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
    selectedKind,
    selectedOption,
    locationError,
    locationDataError,
    retryLocations,
  } = useSatQuery();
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
  return (
    <div className="place-picker">
      <label className="search-box">
        <Search size={16} />
        <input
          list={listId}
          value={place}
          onChange={(event) => {
            setPlace(event.target.value);
            if (
              placeOptions.some((option) => option.label === event.target.value)
            )
              resolvePlace(event.target.value);
          }}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault();
              resolvePlace(event.currentTarget.value);
            }
          }}
          placeholder="Search a country, state, or city"
          aria-label="Search worldwide locations"
          disabled={status === 'searching'}
        />
        <datalist id={listId}>
          {placeOptions.map((option, index) => (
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
      {selectedOption && (
        <label className="refine-place">
          <span>{refineKind === 'state' ? 'State / union territory' : 'City'} in {selectedOption.countryName}</span>
          {refineOptions.length ? (
            <select
              value={selectedOption.kind === refineKind ? selectedOption.label : ''}
              disabled={status === 'searching'}
              onChange={(event) => resolvePlace(event.target.value || countryLabel || '')}
            >
              <option value="">Whole country (sample box only)</option>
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
      <div className="coordinate-box">
        <span>BBOX · WGS84</span>
        <code>{hasSelectedLocation ? bboxLabel : 'Choose a location'}</code>
      </div>
      {hasSelectedLocation && (
        <p className="area-description">
          <b>Analysed area:</b> {areaDescription.size}, centred {areaDescription.near || `at ${areaDescription.centre}`}.
          {selectedKind === 'country' && ' Picking a country analyses this sample box, not the whole country. Choose a state or city to target a specific place.'}
        </p>
      )}
      {locationError && (
        <p className="api-error" role="alert">
          {locationError}
        </p>
      )}
      {locationDataError && <div className="api-error" role="alert">{locationDataError} <button type="button" onClick={retryLocations}>Retry location data</button></div>}
    </div>
  );
}
