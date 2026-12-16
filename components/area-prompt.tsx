"use client";

import { useEffect, useState } from "react";
import { MapPin, X } from "lucide-react";
import { AREA_PICKED_EVENT, AREA_PROMPT_EVENT } from "@/lib/area-guard";

const DEFAULT =
  "Select an area on the map first: click inside your country, state or city to put a square there, and pick the square size in km.";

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
    // An area was picked on the map: the pop-up has done its job (bug: it stayed after the click).
    const hide = () => {
      clearTimeout(timer);
      setMessage("");
    };
    window.addEventListener(AREA_PROMPT_EVENT, show);
    window.addEventListener(AREA_PICKED_EVENT, hide);
    return () => {
      window.removeEventListener(AREA_PROMPT_EVENT, show);
      window.removeEventListener(AREA_PICKED_EVENT, hide);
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
