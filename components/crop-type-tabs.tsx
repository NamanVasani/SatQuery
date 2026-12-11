"use client";
import { useState } from "react";
import CropAtlas from "@/components/crop-atlas";
import CropType from "@/components/crop-type";

const TABS = [
  { key: "atlas", label: "Where is it grown?" },
  { key: "model", label: "Identify a field (own model)" },
] as const;

export default function CropTypeTabs() {
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("atlas");
  return (
    <div className="module-page crop-page">
      <div className="crop-tabs" role="tablist" aria-label="Crop tools">
        {TABS.map((t) => (
          <button key={t.key} type="button" role="tab" aria-selected={tab === t.key} className={tab === t.key ? "active" : ""} onClick={() => setTab(t.key)}>
            {t.label}
          </button>
        ))}
      </div>
      {tab === "atlas" ? (
        <>
          <header className="page-heading">
            <p>FREE CROP MAPS · STATE &amp; DISTRICT LEVEL</p>
            <h1>Where is this crop grown?</h1>
            <span>
              Pick a crop and a country. The map shows where it is grown now (green) and where the climate and soil
              could also suit it (orange), with lists of states and districts.
            </span>
          </header>
          <CropAtlas />
        </>
      ) : (
        <CropType embedded />
      )}
    </div>
  );
}
