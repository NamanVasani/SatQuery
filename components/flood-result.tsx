"use client";
// One radar flood-check result (Flooded now and Rainy season tabs share it).
import { plainAnswer } from "@/lib/plain-text";
import type { FieldBox } from "@/components/field-map";

export type FloodResult = {
  bbox: FieldBox;
  latest_scene: { id: string; date: string };
  reference_scene: { id: string; date: string };
  reference_window: [string, string];
  flooded_share: number;
  flooded_km2: number;
  permanent_water_km2: number;
  analysed_km2: number;
  terrain_masked: boolean;
  dry_ground_checked: boolean;
  flooded: boolean;
  answer: string;
  flood_map_png: string;
  notes: string[];
  radar_blind_share?: number | null;
  limitations: string[];
};

const percent = (share: number) => (Math.floor(share * 1000 + 0.5 + 1e-9) / 10).toFixed(1);

/** Plain meaning of the numbers for a normal person. */
export function floodMeaning(result: FloodResult): string {
  const blind = (result.radar_blind_share ?? 0) >= 0.25;
  if (result.flooded_share >= 0.1)
    return "A large part of the open land is under water that was dry land in the dry season: this looks like a real flood (or very wide flooded rice fields).";
  if (result.flooded)
    return "Some open land has turned to water since the dry season: small floods, swollen river banks or newly flooded fields.";
  return blind
    ? "No new water is visible on open land. Much of this box is town or forest, where radar cannot see floods, so this is not proof that it is dry there."
    : "No new water is visible: the open land looks as dry as in the dry season.";
}

export default function FloodResultView({ result }: { result: FloodResult }) {
  return (
    <div className="flood-check-result">
      <p className={`flood-answer ${result.flooded ? "is-flooded" : ""}`}>{plainAnswer(result.answer)}</p>
      <h3>What this means</h3>
      <p>{floodMeaning(result)}</p>
      <div className="stat-row">
        <div className="stat-tile">
          <span>New water</span>
          <strong>{percent(result.flooded_share)}%</strong>
          <small>of checked land</small>
        </div>
        <div className="stat-tile">
          <span>Flooded area</span>
          <strong>{result.flooded_km2.toFixed(2)} km²</strong>
          <small>of {result.analysed_km2.toFixed(1)} km² checked</small>
        </div>
        <div className="stat-tile">
          <span>Usual water</span>
          <strong>{result.permanent_water_km2.toFixed(2)} km²</strong>
          <small>rivers and lakes, not counted</small>
        </div>
      </div>
      <p className="module-note">On the map: bright blue = new water (likely flood), dark blue = water in both pictures, grey = steep ground not checked.</p>
      <dl className="scene-dates">
        <dt>Latest radar pass</dt>
        <dd>{result.latest_scene.date}</dd>
        <dt>Dry-season picture</dt>
        <dd>
          {result.reference_scene.date} (searched {result.reference_window[0]} to {result.reference_window[1]})
        </dd>
        <dt>Hill masking</dt>
        <dd>{result.terrain_masked ? "Yes (Copernicus 30 m terrain)" : "Not available this time"}</dd>
        <dt>Dry-ground check</dt>
        <dd>{result.dry_ground_checked ? "Yes (cloud-free optical picture within 3 days)" : "No cloud-free optical picture close enough"}</dd>
      </dl>
      {result.notes.length > 0 && (
        <ul className="advice-list">
          {result.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      <h3>Please keep in mind</h3>
      <ul className="caveat-list">
        {result.limitations.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}
