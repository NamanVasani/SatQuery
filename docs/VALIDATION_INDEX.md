# Validation evidence — where to look

`backend/validation/` holds every report, protocol and frozen prediction file from
the project's evaluation runs, kept as-is (folders are named by date because
README and reports link to them). Most of it is working history. **Start with the
rows marked "Read first".**

## Read first (headline results)

| What | Result | Evidence |
|---|---|---|
| **Plain-English accuracy of every own model (independent checks)** | Land cover 74 % vs WorldCover on 9 new places; flood risk ROC-AUC 0.91 vs JRC water | [`MODEL_ACCURACY.md`](MODEL_ACCURACY.md) |
| Overall benchmark status (all public datasets) | Summary of every evaluation below, with gates and caveats | [`BENCHMARK_STATUS.md`](../backend/validation/BENCHMARK_STATUS.md) |
| RSVQA-LR VQA specialist, frozen final test | 75.46 % on 10,004 questions / 100 images | [`rsvqa-lr-final-v2/results.json`](../backend/validation/rsvqa-lr-final-v2/results.json), protocol in [`rsvqa-candidate-v2/`](../backend/validation/rsvqa-candidate-v2/) |
| CDVQA change-VQA specialist, frozen final | Test 68.87 % / 39,686 q; Test2 64.11 % / 31,036 q | [`cdvqa-final-v1/results.json`](../backend/validation/cdvqa-final-v1/results.json) |
| VRSBench captioning (deduplicated v2), frozen final | CIDEr 0.208, BLEU-4 0.103 on 9,350 images | [`vrs-caption-final-v2-deduplicated/results.json`](../backend/validation/vrs-caption-final-v2-deduplicated/results.json) |
| VRSBench VQA, frozen final | 54.02 % on 37,409 questions | [`vrs-vqa-final-v1/results.json`](../backend/validation/vrs-vqa-final-v1/results.json) |
| Dynamic World land-cover U-Net, 48-scene holdout | Evaluated once, gates passed | [`dynamicworld-final-amended-20261114/REPORT.md`](../backend/validation/dynamicworld-final-amended-20261114/REPORT.md) |
| No-image answer-prior baselines (is the model really using the image?) | Per-dataset prior vs model | [`answer-prior-baselines.json`](../backend/validation/answer-prior-baselines.json) |
| Uploaded optical + SAR fusion (feature removed; historical) | Method and checks | [`UPLOADED_OPTICAL_SAR.md`](../backend/validation/UPLOADED_OPTICAL_SAR.md) |
| Question planner (210-question benchmark, dev + holdout) | See README "Planner accuracy" | [`backend/eval/`](../backend/eval/) |

## Honesty trail (failures and fixes that were kept, not hidden)

| What | Why it matters | Evidence |
|---|---|---|
| RSVQA frozen constrained baseline: 0 % | Shows the pre-VQA pipeline failed and why a trained head was needed | described in `BENCHMARK_STATUS.md` |
| RSVQA candidate v1 (failed gates) | Retained, then v2 fixed count encoding without lowering gates | [`rsvqa-candidate-v1/`](../backend/validation/rsvqa-candidate-v1/) |
| VRSBench caption v1 (invalidated: 4 duplicate images across splits) | Leak found by input-hash audit; v2 retrained | [`vrs-caption-final-v1/INTEGRITY_STATUS.md`](../backend/validation/vrs-caption-final-v1/INTEGRITY_STATUS.md) |

## Engineering and live-run logs (history)

Dated folders from development sessions: live smoke tests, map/provider checks,
build and test outputs, audits.

| Folder | Content |
|---|---|
| `audit-20261105/` | First full audit, before/after and resume notes |
| `completion-20261105T230416/`, `finish-20261106T023550/`, `continuation-*`, `renewed-*`, `resume-*`, `followup-*`, `verification-*`, `repair-*` | Session reports: builds, tests, live smoke runs |
| `keyed-20261106T1517Z/` | Live runs with real provider keys (OSM ohsome / Overpass) |
| `spatial-*`, `unet-*`, `weighting-*`, `expanded-geography-*` | Land-cover model development runs (protocols, manifests, results) |
| `dynamicworld-20261107T0353Z/`, `dynamicworld-final-20261108/` | Dynamic World data acquisition attempts before the final amended run |
| `qualification-next-20261108/` | Work queue notes |
| `*-candidate-*`, `vrs-caption-v*` | Model development/selection runs (validation split only) |
| top-level `*.json` (`live-smoke.json`, `browser-qa.json`, `globe-check.json`, ...) | Individual check outputs |

Large downloaded datasets, archives and weights are not in Git (see `.gitignore`);
manifests and hashes are, so every result can be re-created.
