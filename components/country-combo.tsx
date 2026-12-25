'use client';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';

/** Country search with our own dropdown: A-Z list on click, filters while typing, 5 rows visible and scrolls. */
export default function CountryCombo({
  value,
  options,
  onType,
  onPick,
  placeholder,
  ariaLabel,
  disabled,
}: {
  value: string;
  options: string[];
  onType: (text: string) => void;
  onPick: (label: string) => void;
  placeholder: string;
  ariaLabel: string;
  disabled?: boolean;
}) {
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const sorted = useMemo(() => [...new Set(options)].sort((a, b) => a.localeCompare(b)), [options]);
  const shown = useMemo(() => {
    const q = (query ?? '').trim().toLowerCase();
    if (!q) return sorted;
    const starts = sorted.filter((o) => o.toLowerCase().startsWith(q));
    const words = sorted.filter((o) => !starts.includes(o) && o.toLowerCase().split(/[\s,()-]+/).some((w) => w.startsWith(q)));
    const inside = sorted.filter((o) => !starts.includes(o) && !words.includes(o) && o.toLowerCase().includes(q));
    return [...starts, ...words, ...inside];
  }, [sorted, query]);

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
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onChange={(event) => { setQuery(event.target.value); setActive(0); setOpen(true); onType(event.target.value); }}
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
          )) : <p className="country-list-empty">No country matches “{query}”</p>}
        </div>
      )}
    </>
  );
}
