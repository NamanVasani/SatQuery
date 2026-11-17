# Training prevalence experiment — 6 November 2026

This new experiment completed both predeclared candidates using cached training/development-validation data only. No final-test labels were accessed in this pass. Production model was not replaced. The candidate passes aggregate accuracy/mIoU/balanced-accuracy/support gates but FAILS minimum per-class IoU.

## Method and evidence integrity

The official LandCoverNet taxonomy confirms water=1, artificial=2, woody=5; the existing evaluator mapping is correct: https://data.source.coop/radiantearth/landcovernet/landcovernet_as/Documentation.pdf . The experiment changes training class weights only. Both candidates use HistGradientBoosting150 with 31 maximum leaf nodes, learning rate .1, L2=1, seed20261106, no early stopping and two CPU threads. Native weights use full-training class counts divided by sampled-training class counts; the second candidate uses their square root. Global correction does not remove possible within-class geographic sampling bias.

Protocol was frozen before these outcomes in protocol.json; the same 24 training/12 validation MGRS regions and 166 chips are retained. Minimum cross-split chip-center distance 513.663 km. All 1328 assets passed previous SHA256 hashes; no duplicate six-band bundles crossed splits. The supplementary comparison explicitly forbids network cache misses. No new data download was necessary. Both splits contain 2018 observations; temporal generalization is untested. Native grid, confidence>=90 and SCL4/5/6/7 masks are unchanged. Empty chips excluded explicitly. License: LandCoverNet v1.0 CC BY 4.0; acquisition paths and hashes retained in development-results.json. New models have no pretraining; production checkpoint upstream training membership is unknown.

Protocol wording defect: its candidate text says `depth31`; actual frozen/executed code uses `max_leaf_nodes=31`, with no maximum-depth override. This is disclosed rather than altering the frozen protocol after results. All scores are exploratory development results, not independent final evidence. Development validation has been reused and can overestimate selection performance.

## Equivalent-pixel comparison

All rows below use the same 2,203,620 valid development-validation pixels and four grouped classes. Four classes cannot validate individual buildings/roads or the production model's five original classes.

| Candidate | Accuracy | Mean IoU | Balanced accuracy | Macro F1 | Artificial IoU |
|---|---:|---:|---:|---:|---:|
| native-prevalence | 70.41% | 50.87% | 66.81% | 60.04% | 0.94% |
| sqrt-prevalence | 69.76% | 50.53% | 70.38% | 59.98% | 1.23% |
| production | 59.59% | 23.60% | 46.56% | 33.54% | 2.66% |
| training_majority | 61.06% | 15.26% | 25.00% | 18.96% | 0.00% |

Selected by frozen rule: **native-prevalence**. Artificial precision 0.96%, recall 34.40%. Its confusion matrix includes 196,790 other-land pixels incorrectly labeled artificial. The preceding balanced tree candidate reached 44.40% mIoU; this ablation improves aggregate mIoU to 50.87% but still fails the unchanged 25% minimum per-class IoU gate.

Per-class precision/recall/IoU/F1, complete confusion matrices, excluded pixels/scenes and per-chip results: development-results.json. Independent-region bootstrap (2000 draws, 12 MGRS tile groups) and continent/tile breakdowns: supplement.json. Selected 95% intervals: accuracy52.81–83.83%, mIoU30.11–59.50%, balanced57.91–72.77%, macroF140.62–68.36%. These estimate region variation, not calibrated pixel confidence. Continent mIoU ranges from Asia1.58% to South America63.88%.

Validation artificial support is 5576 pixels in **7 independent MGRS regions**, across 14 chips. Earlier prose saying 7 chips was inaccurate: the historical `chips_per_class` field was calculated after grouping by tile. All predeclared support thresholds pass, but support alone does not establish generalization.

Selected training time7.60s; median inference per nonempty validation chip309.57ms; peak experiment RSS432.72MiB. These local measurements include a shared data-loading/production-inference process for peak memory. scikit-learn could not query physical CPU count under sandbox restrictions and fell back to logical count; threadpool execution remained limited to two. Rasterio PNG georeferencing warnings are retained in logs.

## Commands and checks

```
backend/.venv/bin/python scripts/develop_satellite_trees.py develop --previous backend/validation/completion-20261105T230416/manifest.json --cache qa-output/completion-20261105T230416/independent-data --output backend/validation/weighting-20261106T1604Z --packages qa-output/renewed-20261106T055211Z/research-packages
backend/.venv/bin/python backend/validation/weighting-20261106T1604Z/supplement.py
```

Both completed with exit0. Assertions verified unchanged manifest/protocol binding, no test split, existing geography verification, finite training inputs, all four training classes, identical baseline/candidate valid-pixel denominators and no duplicated six-band bundles across splits. Logs: develop.log and supplement.log. Prior script is preserved under baseline/; executed version under executed-script.py. Revert this experiment code using a scoped comparison against baseline; do not reset the worktree. Research artifacts are isolated here, so no operational model rollback is needed.

## Qualification decision and remaining gap

No final evaluation is permitted after this failed class gate. No production replacement. A next scientifically meaningful attempt needs a model with spatial context and stronger geographically representative artificial-surface development evidence, followed by a newly frozen independent final split. Continuing to adjust pixel-class weights on these validation outcomes is not a qualification strategy. Existing keys/maps/history functional repairs remain valid; satellite segmentation remains experimental.

Production SHA256: `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`.
