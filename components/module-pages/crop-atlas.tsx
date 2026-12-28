"use client";
import CropAtlas from "@/components/crop-atlas";
import { useReadyOnly } from "@/components/ready-places";
export default function CropAtlasPage() {
  const readyOnly = useReadyOnly("/crop-atlas");
  return (
    <div className="module-page crop-page">
      <header className="page-heading">
        <p>Free world crop maps{readyOnly ? "" : " · any country"}</p>
        <h1>Where is this crop grown?</h1>
        <span>
          {readyOnly ? "One crop in one country." : "Pick a crop and a country."} The map shows where it is grown now (green) and where the climate and soil
          could also suit it (orange), with a detailed 5.5 km map and lists of states / provinces.
        </span>
      </header>
      <CropAtlas />
    </div>
  );
}
