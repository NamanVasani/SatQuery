"use client";
import { Upload } from "lucide-react";
import EvidencePanel from "@/components/evidence-panel";
import UploadPair from "@/components/upload-pair";
import UploadFusion from "@/components/upload-fusion";
import SceneQuestion from "@/components/scene-question";
import { useSatQuery } from "@/components/satquery-provider";
export default function UploadsPage() {
  const { status, runLandcover, uploadResult, error } = useSatQuery();
  return (
    <section className="module-page">
      <header className="page-heading">
        <p>YOUR OWN IMAGES</p>
        <h1>GeoTIFF Uploads</h1>
        <span>Analyze your own satellite or aerial image. It goes only to this SatQuery server and is not shared.</span>
      </header>
      <div className="analysis-workspace">
        <section className="module-card analysis-controls">
          <Upload size={28} />
          <h2>Choose a GeoTIFF</h2>
          <p className="module-note">
            Use a .tif or .tiff up to 50 MiB, with a CRS, georeferencing and three 8-bit RGB bands.
            A fourth alpha band is optional.
          </p>
          <label className="module-field" htmlFor="geotiff-file">
            Choose your image file
          </label>
          <input
            className="file-picker"
            id="geotiff-file"
            type="file"
            accept=".tif,.tiff,image/tiff"
            disabled={status === "searching"}
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file && status !== "searching") void runLandcover(file);
            }}
          />
          {uploadResult && (
            <output className="upload-result">
              {uploadResult}
            </output>
          )}
          {error && (
            <p className="api-error" role="alert">
              {error}
            </p>
          )}
          <p className="module-note">
            The file goes only to this SatQuery server and is not shared. Empty (no-data) parts of the image are ignored. Results
            are saved to Reports.
          </p>
          <p className="model-notice">
            These land-cover estimates are experimental and can be wrong, especially for satellite
            images.
          </p>
        </section>
        <section className="module-card result-panel" aria-label="Uploaded image result">
          <h2>Result</h2>
          <EvidencePanel mode="landcover" uploaded />
        </section>
      </div>
      <UploadPair />
      <UploadFusion />
      <SceneQuestion uploaded />
    </section>
  );
}
