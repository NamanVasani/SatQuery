"use client";

import { useEffect, useState } from "react";
import { MapPin, X } from "lucide-react";
import { AREA_PROMPT_EVENT } from "@/lib/area-guard";

const DEFAULT =
  "Select an area on the map first: choose a state or city, click the map, or draw your own box, and pick the box size in km.";

/** Pop-up at the top of the screen when someone runs an analysis with no area picked. */
export function AreaPrompt() {
  const [message, setMessage] = useState("");
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const show = (event: Event) => {
      setMessage((event as CustomEvent<string>).detail || DEFAULT);
      clearTimeout(timer);
      timer = setTimeout(() => setMessage(""), 7000);
    };
    window.addEventListener(AREA_PROMPT_EVENT, show);
    return () => {
      window.removeEventListener(AREA_PROMPT_EVENT, show);
      clearTimeout(timer);
    };
  }, []);
  if (!message) return null;
  return (
    <div className="area-prompt" role="alert">
      <MapPin aria-hidden="true" />
      <p>
        <b>Select from the map</b>
        {message}
      </p>
      <button type="button" aria-label="Close" onClick={() => setMessage("")}>
        <X aria-hidden="true" />
      </button>
    </div>
  );
}
