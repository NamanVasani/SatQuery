# Expanded satellite land-cover experiment — 6 November 2026, 20:23 UTC

## Decision

The experiment is complete; **the land-cover model is still not scientifically qualified**. No development candidate passed the frozen per-class gate, no final-test labels were opened, and the production ONNX file was not changed.

The selected expanded-training U-Net reaches 87.98% pixel accuracy, 62.70% mean IoU, 69.49% balanced accuracy and 68.61% macro F1 on the same previously reused development validation set. Artificial-surface IoU is 1.51%, against the required 25%; precision is 1.92% and recall 6.71%. This candidate therefore fails. Its aggregate scores do not compensate for its inability to distinguish the rare class.

## What changed and why

The saved geography-selection run stopped on a ranked tile with more than 100 acquisitions. The frozen protocol already limits scene screening to at most 100; the driver incorrectly aborted the full selection. `scripts/expand_landcover_training.py` now records an over-cap or empty-date tile as rejected and continues to the next tile in the same predeclared hash order. The limit, order and class criteria were not relaxed. The old frozen driver is kept in `backend/validation/expanded-geography-20261106T163100Z/baseline/`.

The selection completed with 120 new training chips in 12 new tiles across six continents. Six tiles were rejected for geographic proximity or exceeding the 100-scene cap. The 286-chip training/validation set includes 227 training chips and the unchanged 59-chip validation set. Minimum train-to-validation chip-center distance is 364.293 km. All 2,288 source assets are SHA-256 pinned; there are zero duplicate six-band bundles across splits. No test observations are in the manifest. Dataset and support checks passed; the 22 zero-valid chips are excluded from model fitting/evaluation.

The single predeclared candidate retrains the same compact U-Net from scratch for 60 epochs, using only training chips and the frozen optimizer, features, mask, confidence threshold, class mapping and epoch-20/40/60 selection rule. The current runtime reports PyTorch 2.15.0, MPS built but unavailable, so this run used two CPU threads. Training took 413.77 s; training-process peak RSS was 1,490.61 MiB. Selected-checkpoint validation forward time was median 26.60 ms and p90 28.62 ms per nonempty 256×256 chip on this machine. These are controlled local timings, not API end-to-end latency.

## Metrics and interpretation

The selected checkpoint is epoch 40. Validation contains 2,203,620 identical valid pixels; it has only 5,576 artificial-surface pixels across seven tile groups. The train split has 352,296 artificial pixels in 26 tile groups. Selected metrics:

| Grouped class | Precision | Recall | IoU | Support pixels |
|---|---:|---:|---:|---:|
| Other land | 88.95% | 92.00% | 82.57% | 1,345,494 |
| Artificial surface | 1.92% | 6.71% | 1.51% | 5,576 |
| Woody vegetation | 87.46% | 80.25% | 71.97% | 764,896 |
| Water | 95.70% | 98.98% | 94.76% | 87,654 |

The confusion matrix, chip-level results, all three fixed checkpoints, seven-original-class confusion mapping and complete metrics are in `backend/validation/expanded-geography-20261106T163100Z/results.json` and `supplement.json`. The production model on these same validation pixels scored 59.59% accuracy and 23.60% mean IoU; the majority baseline scored 61.06% accuracy. These comparisons show aggregate improvement only. They do not validate the rare class.

Validation-region bootstrap (2,000 resamples of 12 tile groups) 95% intervals: accuracy 83.84–91.65%, mean IoU 40.83–66.20%, balanced accuracy 59.67–71.76%, macro F1 47.42–71.75%. Artificial-surface IoU by continent: Africa 0%, Asia 0%, Australia 0%, Europe 6.90%, North America 0.89%, South America 0%. These group summaries have uneven class support and must not be read as calibrated confidence.

The selected model fits the expanded training set substantially better than the reused validation set: training artificial IoU 59.53% versus validation 1.51%. This confirms severe generalization/domain mismatch in available evidence. The validation split has been inspected in prior development experiments; this new score is exploratory and is not an independent final evaluation. Labels date to 2018. The four grouped classes do not establish the production model's five original classes or identify individual roads/buildings.

## Frozen evidence and hashes

- Geography protocol: `backend/validation/expanded-geography-20261106T163100Z/protocol.json`; its original frozen script SHA matches `backend/validation/expanded-geography-20261106T163100Z/baseline/expand_landcover_training.frozen.py` (`05a047ccfb7381837f5e618a72d3aad32edbaa7e868f90691524400c7a82fc3b`). The corrected current driver SHA is `73166f46ba0198f75965c5fd76fe911fdedbcf9257bcd9efb8fce30d9f95d228`.
- Training protocol: `backend/validation/expanded-geography-20261106T163100Z/training-protocol.json`, frozen before fitting; driver SHA `fca9541332c976d515e8c507e377bf0ee24b460ba7fff76205fafdfd4879bce4`.
- Development manifest SHA-256: `020529d2beb5889c7e9bb07c995875e6c2bd5f84e54a5a9eaa3e5b31e244b0ef`.
- Dataset/support/hash manifest SHA-256: `c9581dc2be0dd2ca8cf4d81b308ebad626de8280fd3aa6e7b9191a76f717c311`.
- Results SHA-256: `392c6929750669bb28f63f8a5771ac9977d0faa3f7e7ee493e34b47fd21a05bb`; supplement SHA-256: `94bf3336dee8cc4ccd6017bdb8905e43b8e1e036632949428801ddf80f54b9f5`.
- Epoch 20 SHA-256 `a8088f324f0744bee395cea4cb5f58084af2d3907e2855327cc9df1b10310598`; epoch 40 `2682b86e79f4175cdcb5747e55b77197f1cbcb3541d02b958faa35d142b25e54`; epoch 60 `3f215e1134c39d6269c33dcf000c60594fd50375366b3c06316d25fa45c4e1f1`.
- Production `backend/models/landcover.onnx` SHA-256 remains `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`.
- Full-length SHA-256 values for every new script, protocol, dataset and artifact are recorded in `backend/validation/expanded-geography-20261106T163100Z/hashes.json`; asset hashes are recorded individually in `dataset.json`.

## Commands and outcomes

```sh
backend/.venv/bin/python -m pytest -q scripts/test_expand_landcover_training.py
# 1 passed
backend/.venv/bin/python scripts/develop_expanded_satellite_unet.py --packages qa-output/spatial-20261106T161616Z/torch-packages --self-check
# preprocessing, tensor dimensions, ignored-label loss/gradients and dataset-record fail-closed check passed
backend/.venv/bin/python scripts/expand_landcover_training.py prepare --output backend/validation/expanded-geography-20261106T163100Z --cache qa-output/completion-20261105T230416/independent-data --previous backend/validation/weighting-20261106T1604Z --original backend/validation/completion-20261105T230416/manifest.json --pilot backend/validation/audit-20261105/sentinel2-new-mask-resume.json
# exit 0; 120 chips/12 tiles selected; 6 rejected; no final labels opened
backend/.venv/bin/python scripts/expand_landcover_training.py cache --output backend/validation/expanded-geography-20261106T163100Z --cache qa-output/completion-20261105T230416/independent-data --previous backend/validation/weighting-20261106T1604Z --original backend/validation/completion-20261105T230416/manifest.json --pilot backend/validation/audit-20261105/sentinel2-new-mask-resume.json
# exit 0; class support qualified; 2,288 assets pinned; no duplicate bundles
backend/.venv/bin/python scripts/develop_expanded_satellite_unet.py --packages qa-output/spatial-20261106T161616Z/torch-packages --output backend/validation/expanded-geography-20261106T163100Z --previous backend/validation/unet-20261106T162400Z/results.json --cache qa-output/completion-20261105T230416/independent-data
# exit 0; 60 epochs and 3 frozen checkpoints evaluated; minimum-class-IoU gate failed
backend/.venv/bin/python scripts/supplement_expanded_satellite_unet.py --output backend/validation/expanded-geography-20261106T163100Z --cache qa-output/completion-20261105T230416/independent-data --baseline backend/validation/weighting-20261106T1604Z/supplement.json --prior-summary backend/validation/unet-20261106T162400Z/results.json --packages qa-output/spatial-20261106T161616Z/torch-packages
# exit 0; equivalent baseline, class, continent, bootstrap, speed and resource evidence saved
```

Training and cache logs are preserved in `backend/validation/expanded-geography-20261106T163100Z/`. The earlier failed selection logs are retained. Resuming the selector updated its progress JSON; the successful manifest, full selection log and failed-run logs now provide the authoritative trace.

## Current-checkout application regression — 6 November 2026, 20:23 UTC

The model experiment did not change application inference code or the production ONNX. The current checkout regression checks completed after the experiment:

- Backend: `cd backend && .venv/bin/python -m pytest -q` → **209 passed, 29 warnings**; `.venv/bin/python test_local_port.py` → passed; `.venv/bin/python -m pip check` → no broken requirements.
- Frontend and geography: `node scripts/test_geography.mjs`, `node scripts/test_earth_texture.mjs`, `npm run lint`, `./node_modules/.bin/tsc --noEmit`, `npm run build` → all passed. Build produced only existing Vite/Vinext deprecation, route-classification and sourcemap warnings.
- Fresh browser suite: `python3 scripts/browser_qa.py --output qa-output/continuation-20261106T202332Z/browser` → Chromium, Firefox and WebKit all passed eight routes at eight desktop/tablet/mobile/landscape sizes. The UI suite intentionally stubs API and tile responses; current screenshots and per-engine outcomes are in that output directory.
- Fresh live API smoke: `scripts/live_smoke.py` wrapped in an eight-minute overall timeout → **13 checks passed** against the current API process, including four local-Ollama planner cases, real CDSE optical imagery and four renders, change, Sentinel-1, experimental land cover, and local GeoTIFF upload. Evidence: `backend/validation/continuation-20261106T202332Z/live-smoke.json`. No provider key/token patterns were present in the output file.
- Runtime: frontend returned HTTP 200 on 3000; API was initially down, then started using `backend/.venv/bin/python run.py` on 8004 and completed the live smoke; Ollama on 11434 reported local model `llama3.2:3b`, and the planner cases passed. The fresh API restart recovered successfully. Existing real-provider browser report downloads and keyed Overpass map journey remain recorded in `backend/validation/keyed-20261106T1517Z/REPORT.md` and `qa-output/keyed-20261106T1517Z/map-browser/` (7/7 map checks, 212 London features); that app code was not changed by this model-only continuation.

These checks pass current functional flows. They do not change the failed scientific gate or establish global map-provider uptime.

## What remains

Do not integrate this model or change the existing inference route. A reliable segmentation candidate still needs representative satellite labels, strong artificial-surface support across independent geographic regions, and a new untouched final geography frozen only after development gates pass. The current validation failure is a scientific/data-generalization limitation, not an inference endpoint failure. Keep the production ONNX and all old final-test labels/results unchanged.
