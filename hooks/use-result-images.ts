"use client";
// Owns rendered result images: fetching, retry, provenance and blob cleanup.
import { useEffect, useRef, useState } from "react";
import { API_URL, imageProvenance, type ImageSlot, type ProcessingProvenance } from "@/lib/satquery/types";

export function useResultImages() {
  const [images, setImages] = useState<Partial<Record<ImageSlot, string>>>({});
  const [imageErrors, setImageErrors] = useState<Partial<Record<ImageSlot, string>>>({});
  const [imageSources, setImageSources] = useState<Record<string, ProcessingProvenance>>({});
  const run = useRef(new AbortController());
  const jobs = useRef<Partial<Record<ImageSlot, () => Promise<void>>>>({});
  const blobUrls = useRef(new Set<string>());

  useEffect(
    () => () => {
      run.current.abort();
      blobUrls.current.forEach((url) => URL.revokeObjectURL(url));
    },
    [],
  );

  /** Fetch one rendered image in the background; failures stay per-slot. */
  function loadImage(slot: ImageSlot, label: string, endpoint: string, body: object) {
    const controller = run.current;
    const job = async () => {
      if (controller.signal.aborted) return;
      setImageErrors((errors) => ({ ...errors, [slot]: undefined }));
      try {
        const response = await fetch(`${API_URL}${endpoint}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(60_000)]),
        });
        if (!response.ok) throw new Error(`Image retrieval failed (${response.status})`);
        const source = imageProvenance(response);
        const blob = await response.blob();
        if (controller.signal.aborted) return;
        const url = URL.createObjectURL(blob);
        blobUrls.current.add(url);
        setImageSources((sources) => ({ ...sources, [label]: source }));
        setImages((current) => ({ ...current, [slot]: url }));
      } catch (cause) {
        if (!controller.signal.aborted)
          setImageErrors((errors) => ({
            ...errors,
            [slot]: cause instanceof Error ? cause.message : "Image unavailable",
          }));
      }
    };
    jobs.current[slot] = job;
    void job();
  }

  /** Cancel in-flight image requests and start a fresh generation. */
  function resetRun() {
    run.current.abort();
    run.current = new AbortController();
    return run.current;
  }

  function clearImages() {
    resetRun();
    jobs.current = {};
    blobUrls.current.forEach((url) => URL.revokeObjectURL(url));
    blobUrls.current.clear();
    setImageErrors({});
    setImages({});
    setImageSources({});
  }

  return {
    images,
    setImages,
    imageErrors,
    setImageErrors,
    imageSources,
    setImageSources,
    loadImage,
    clearImages,
    resetRun,
    /** Signal of the current image generation (for optional side requests). */
    currentSignal: () => run.current.signal,
    retryImage: (slot: ImageSlot) => {
      void jobs.current[slot]?.();
    },
  };
}
