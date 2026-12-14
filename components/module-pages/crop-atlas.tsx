import CropAtlas from "@/components/crop-atlas";
export default function CropAtlasPage() {
  return (
    <div className="module-page crop-page">
      <header className="page-heading">
        <p>Free crop maps · state &amp; district level</p>
        <h1>Where is this crop grown?</h1>
        <span>
          Pick a crop and a country. The map shows where it is grown now (green) and where the climate and soil
          could also suit it (orange), with lists of states and districts.
        </span>
      </header>
      <CropAtlas />
    </div>
  );
}
