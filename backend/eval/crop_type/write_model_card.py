"""Write docs/CROP_TYPE_MODEL.md from backend/models/crop_type/model_card.json."""

import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[3]
card = json.loads((root / "backend/models/crop_type/model_card.json").read_text())
m = card["metrics"]
classes = card["classes"]


def pct(v):
    return f"{v * 100:.1f}%"


lines = [
    "# Crop-type model card",
    "",
    f"**{card['name']}**, version {card['version']}. {card['model_type']}.",
    f"Model file `backend/models/crop_type/{card.get('model_file', 'model.txt')}`, SHA-256 `{card['model_sha256']}` (checked at load).",
    "",
    "## What it does",
    "",
    "Given a point in India and a rabi (winter) season, it reads every usable Sentinel-2 image of that",
    "20 m pixel from 1 November to 30 April, builds NDVI, EVI2 and NDMI curves plus phenology",
    "(green-up, peak, dry-down dates) and predicts one of: "
    + ", ".join(card["class_labels"][c] for c in classes)
    + ".",
    "",
    f"Intended use: {card['intended_use']}",
    "",
    f"Not for: {card['not_for']}",
    "",
    "## Data and licences",
    "",
]
td = card["training_data"]
lines += [
    f"- Labels: {td['labels']}. Licence **{td['labels_licence']}**, DOI {td['labels_doi']}.",
    f"- Label season: {td['label_season']}.",
    f"- Imagery: {td['imagery']}. No Copernicus processing quota is used.",
    f"- States: {td['states']}. Sampling: {td['sampling']}.",
    f"- Fields: {td['fields_used']} used, {td['fields_dropped_cloudy']} dropped (fewer than 4 clear dates).",
    "- Class counts: " + ", ".join(f"{c} {n}" for c, n in td["class_counts"].items()) + ".",
    "- **Cotton is not available** in any free Indian ground-label set we could use, so the model has no cotton class.",
    "  Other free sources checked: ESA WorldCereal (CC-BY-4.0, but these are model-made maps with maize/cereal",
    "  classes only, not ground truth), SICKLE (Tamil Nadu paddy, access by request, non-commercial).",
    "- **No free kharif (monsoon) ground labels for India were found** (checked Dec 2026): AgriFieldNet is rabi-only;",
    "  CropHarvest (CC BY-SA 4.0) has no Indian crop-type labels; Plantix-based kharif labels (Wang et al. 2020,",
    "  Andhra Pradesh/Telangana rice and cotton) are not openly released; EuroCrops and LUCAS are Europe-only.",
    "  So rice, cotton and kharif maize cannot be trained or measured honestly.",
    "- Sentinel-1 radar (would help rice) was tried but not used: reading it needs tens of MB per map block,",
    "  which the project's home connection cannot do without slowing the live app.",
    "",
    "## How it was tested (no leakage)",
    "",
    f"{card['split']['method']}. Train {card['split']['train_fields']} fields, test {card['split']['test_fields']} fields"
    f" in {card['split']['test_blocks']} blocks the model never saw.",
    "",
    "## Results on the held-out test blocks",
    "",
    "| Model | Overall accuracy | Macro F1 |",
    "|---|---|---|",
]
for key in ["majority_class", "curve_rule", "baseline", "previous_model", "model"]:
    if key not in m or (key == "baseline" and "previous_model" in m):
        continue
    name = (
        m[key].get("name", card["model_type"])
        if key != "model"
        else f"**v{card['version']}**: {card['model_type']}"
    )
    lines.append(f"| {name} | {pct(m[key]['overall_accuracy'])} | {m[key]['macro_f1']:.3f} |")
if "v2_minus_v1_bootstrap" in m:
    b = m["v2_minus_v1_bootstrap"]
    lines += [
        "",
        f"v2 minus v1, 95% interval from {b['resamples']} resamples of whole test blocks: macro F1 "
        f"{b['macro_f1_diff_95ci'][0]:+.3f} to {b['macro_f1_diff_95ci'][1]:+.3f}; accuracy "
        f"{b['accuracy_diff_95ci'][0] * 100:+.1f} to {b['accuracy_diff_95ci'][1] * 100:+.1f} points. "
        "Macro F1 gain is clear; the accuracy gain is likely but its interval touches zero.",
    ]
lines += [
    "",
    "Per class (final model; previous model's F1 on the same fields for comparison).",
    "Classes with fewer than 10 test fields are **not tested**: their numbers mean nothing.",
    "",
    "| Class | Precision | Recall | F1 | Previous model F1 | Test fields |",
    "|---|---|---|---|---|---|",
]
for c in classes:
    r = m["model"]["per_class"][c]
    old = m.get("previous_model", {}).get("per_class", {}).get(c)
    if r["support"] < card.get("min_test_fields_for_tested", 10):
        lines.append(f"| {c} | not tested | not tested | not tested | not tested | {r['support']} |")
        continue
    prev = f"{old['f1']:.2f}" if old else "-"
    lines.append(
        f"| {c} | {pct(r['precision'])} | {pct(r['recall'])} | {r['f1']:.2f} | {prev} | {r['support']} |"
    )
cm = m["confusion_matrix"]["rows_true_cols_predicted"]
lines += [
    "",
    "Confusion matrix (rows = true, columns = predicted):",
    "",
    "| true \\ pred | " + " | ".join(classes) + " |",
    "|---" * (len(classes) + 1) + "|",
]
for c, row in zip(classes, cm):
    lines.append(f"| {c} | " + " | ".join(str(v) for v in row) + " |")
for r, v in m.get("per_region", {}).items():
    lines.append(
        f"| {r} | {v['fields']} | {pct(v['overall_accuracy'])} | {v['macro_f1']:.3f} | {pct(v['baseline_rf_accuracy'])} |"
    )
lines += [
    "",
    "Is the confidence meaningful? Accuracy of test fields grouped by the model's top probability:",
    "",
    "| Confidence | Fields | Accuracy |",
    "|---|---|---|",
]
for b in m["confidence_vs_accuracy"]:
    lines.append(
        f"| {b['confidence_from']:.1f}-{b['confidence_to']:.1f} | {b['fields']} | {pct(b['accuracy'])} |"
    )
cv = m["cross_validation_train_part"]
lines += ["", "5-fold blocked cross-validation on the training part (used only to choose the model):", ""]
lines += [
    f"- {k}: accuracy {pct(v['overall_accuracy'])}, macro F1 {v['macro_f1']:.3f}" for k, v in cv.items()
]
lines += [
    "",
    "Most useful features (model importance): "
    + ", ".join(f["feature"] for f in card["top_features"][:10])
    + ".",
    "",
    "## Limits",
    "",
]
sys.path.insert(0, str(root / "backend"))
from app.crop_type import CAVEATS  # noqa: E402

lines += [f"- {c}" for c in CAVEATS]
lines += [
    "- Small test set for minority classes (see 'Test fields'): their scores have wide uncertainty.",
    "",
]
(root / "docs/CROP_TYPE_MODEL.md").write_text("\n".join(lines))
print("wrote docs/CROP_TYPE_MODEL.md")
