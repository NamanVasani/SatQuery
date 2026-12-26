'use client';
import { useEffect, useEffectEvent, useId, useMemo, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { exactCountry, searchCountries } from '@/lib/country-names';

/** Country search with our own dropdown: A-Z list on click, filters while typing, 5 rows visible and scrolls. */
export default function CountryCombo({
  value,
  options,
  onType,
  onPick,
  placeholder,
  ariaLabel,
  disabled,
  loading = false,
}: {
  value: string;
  options: string[];
  onType: (text: string) => void;
  onPick: (label: string) => void;
  placeholder: string;
  ariaLabel: string;
  disabled?: boolean;
  /** The country list is still on its way: what is typed now is used as soon as it arrives. */
  loading?: boolean;
}) {
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const shown = useMemo(() => searchCountries(options, query ?? ''), [options, query]);

  useEffect(() => { if (listRef.current) listRef.current.scrollTop = 0; }, [query, open]);
  useEffect(() => {
    const item = listRef.current?.children[active] as HTMLElement | undefined;
    item?.scrollIntoView({ block: 'nearest' });
  }, [active]);

  const pick = (label: string) => {
    setOpen(false);
    setQuery(null);
    onPick(label);
  };

  // Typed before the list arrived ("Kenya", then the list loads): choose it now.
  const typedEarly = useRef('');
  const pickLatest = useEffectEvent(pick);
  useEffect(() => {
    if (!options.length || !typedEarly.current) return;
    const match = exactCountry(options, typedEarly.current);
    typedEarly.current = '';
    if (match) pickLatest(match);
  }, [options]);
  /** Leaving the box with a complete name typed ("usa") chooses it, like pressing Enter. */
  const settle = () => {
    setOpen(false);
    const match = query === null ? null : exactCountry(options, query);
    if (match) pick(match);
  };

  return (
    <>
      <input
        ref={inputRef}
        value={value}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && shown[active] ? `${listId}-${active}` : undefined}
        autoComplete="off"
        onFocus={() => { setQuery(null); setActive(0); setOpen(true); }}
        onClick={() => setOpen(true)}
        onBlur={settle}
        onChange={(event) => { setQuery(event.target.value); setActive(0); setOpen(true); if (!options.length) typedEarly.current = event.target.value; onType(event.target.value); }}
        onKeyDown={(event) => {
          if (event.key === 'ArrowDown') { event.preventDefault(); setOpen(true); setActive((i) => Math.min(i + 1, shown.length - 1)); }
          else if (event.key === 'ArrowUp') { event.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
          else if (event.key === 'Enter') { event.preventDefault(); if (open && shown[active]) pick(shown[active]); else if (value) pick(value); }
          else if (event.key === 'Escape') { setOpen(false); }
        }}
        placeholder={placeholder}
        aria-label={ariaLabel}
        disabled={disabled}
      />
      <button
        type="button"
        className="search-card-open"
        aria-label="Show country list"
        disabled={disabled}
        onMouseDown={(event) => event.preventDefault()}
        onClick={(event) => {
          event.preventDefault();
          if (open) { setOpen(false); return; }
          setQuery(null);
          setActive(0);
          setOpen(true);
          inputRef.current?.focus();
        }}
      >
        <ChevronDown size={20} aria-hidden="true" />
      </button>
      {open && !disabled && (
        <div ref={listRef} id={listId} className="country-list" aria-label="Countries">
          {shown.length ? shown.map((label, index) => (
            <button
              type="button"
              tabIndex={-1}
              key={label}
              id={`${listId}-${index}`}
              aria-current={index === active ? 'true' : undefined}
              className={index === active ? 'is-active' : undefined}
              onMouseDown={(event) => event.preventDefault()}
              onMouseEnter={() => setActive(index)}
              onClick={(event) => { event.preventDefault(); event.stopPropagation(); pick(label); }}
            >
              {label.replace(/ — country$/, '')}
            </button>
          )) : <p className="country-list-empty">{loading ? 'Loading countries…' : options.length ? `No country matches “${query}”` : 'The country list could not load.'}</p>}
        </div>
      )}
    </>
  );
}
