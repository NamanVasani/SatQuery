"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { pictureWords } from "@/lib/ready";
import { fetchPreview, PREVIEW_NOTE } from "@/lib/preview";

/** A quick low-detail picture with a clear note that the Full HD one is still coming. */
export function PreviewPicture({ src, alt, label }: { src: string; alt: string; label?: string }) {
  return (
    <figure className="quick-preview" aria-live="polite">
      {/* eslint-disable-next-line @next/next/no-img-element -- a temporary blob picture */}
      <img src={src} alt={`${alt} (quick preview)`} />
      <figcaption>{label ? `${label} · ${PREVIEW_NOTE}` : PREVIEW_NOTE}</figcaption>
    </figure>
  );
}

/**
 * Placeholder while a Full HD picture is still being made: a soft moving shimmer with plain text,
 * never an empty dark box (Naman, 15 Dec: dark boxes looked broken).
 */
export function ImageLoading({ text = "Making the Full HD picture…" }: { text?: string }) {
  return (
    <output className="image-loading" aria-live="polite">
      <span className="image-loading-spinner" aria-hidden="true" />
      <span>{pictureWords(text)}</span>
    </output>
  );
}

/** For pages with their own run button: start a preview, drop it when the full result is shown. */
export function useQuickPreview() {
  const [src, setSrc] = useState<string | null>(null);
  const run = useRef<AbortController | null>(null);
  const clear = useCallback(() => {
    run.current?.abort();
    run.current = null;
    setSrc(old => {
      if (old) URL.revokeObjectURL(old);
      return null;
    });
  }, []);
  const start = useCallback((endpoint: string, body: object) => {
    clear();
    const controller = new AbortController();
    run.current = controller;
    void fetchPreview(endpoint, body, controller.signal).then(url => {
      if (!url) return;
      if (controller.signal.aborted) URL.revokeObjectURL(url);
      else setSrc(url);
    });
  }, [clear]);
  useEffect(() => clear, [clear]);
  return { src, start, clear };
}

/** The last `days` days up to today, as the date strings the picture service wants. */
export function recentWindow(days: number, until = new Date()) {
  const from = new Date(until.getTime() - days * 86_400_000);
  return { date_from: from.toISOString().slice(0, 10), date_to: until.toISOString().slice(0, 10) };
}
