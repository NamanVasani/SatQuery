# SatQuery-AI open-item continuation — 6 November 2026

This continuation resolves the history race and completes the prespecified LandCoverNet development-only experiment. It does **not** establish full-project completion: live ohsome v2 authentication is unavailable without the local key, public detail-map providers are capacity-limited, and the satellite land-cover candidate failed its frozen gates.

## Changes and verification

### History race and recovery

In `components/satquery-provider.tsx`, change analysis previously awaited both required imagery requests and optional ohsome history in a single `Promise.all`. A stalled optional request therefore prevented a required imagery failure from reaching the UI. The flow now awaits the two imagery results first, surfaces an imagery failure immediately, and only requests optional history after both images succeed. Existing cancellation in the run finalizer aborts the stale history request.

The browser harness also had a case-sensitive assertion that did not match the actual UI error text; the assertion was corrected. The delayed-history scenario then passed: it observed failed imagery, cancelled pending history and sibling requests, ran a later successful optical analysis, and verified the exported report had no old history error. Result: [`history-race-root-fix/result.json`](../../../qa-output/renewed-20261106T055211Z/history-race-root-fix/result.json) (fixture-intercepted UI test; zero browser errors). Harness and application fixes are distinct; this does not verify the live ohsome service.

### ohsome v2 and live status

The v2 implementation uses a fixed HeiGIT host, a server-side authorization header, validated columnar response parsing, complete yearly series, and distinct zero/missing/error behavior. Regression coverage includes secret redaction and authentication/quota/malformed-response cases. The backend suite passed after these changes. `OHSOME_API_KEY` is absent from local configuration, checked without displaying environment values, so **live v2 authentication is not verified**. Do not place a key in chat, browser state, logs, screenshots, or exports. Configure the free key privately as `OHSOME_API_KEY` in `backend/.env` and restart the backend before a bounded live check. README documents this and the announced v1 retirement date, 2026-11-30.

Earlier bounded live v1 probes timed out for building counts/area, shops and amenities; road length succeeded. The application’s 12-second optional-history budget reported failures honestly and satellite analysis remains usable without mapping history. See [`provider-client-recheck.json`](provider-client-recheck.json) and [`provider-get-comparison.json`](provider-get-comparison.json). No successful live v2 request is claimed.

### Land-cover model experiment

The frozen development protocol is [`tree-development/protocol.json`](tree-development/protocol.json); data, sample provenance, per-class results, confusion matrices, and model hashes are in [`tree-development/development-results.json`](tree-development/development-results.json). It used LandCoverNet v1.0 (CC BY 4.0), the original 24 train and 12 validation MGRS tile groups, 1,328 pinned assets, six explicitly excluded zero-valid chips, native 10 m grid checks, unchanged SCL/consensus masks, and six reflectance bands plus NDVI/NDWI/NDBI. Minimum observed train/validation chip-center separation was 513.663 km. The 18 old final tiles were excluded throughout. Region bootstrap uncertainty and external-dataset generalization were not measured; adjacent chips are not independent regions.

| Candidate | Pixel accuracy | Mean IoU | Balanced accuracy | Macro F1 | Artificial-surface IoU | Train time | Median chip inference |
|---|---:|---:|---:|---:|---:|---:|---:|
| ExtraTrees | 62.55% | 43.35% | 77.17% | 54.93% | 1.25% | 2.87 s | 123.74 ms |
| HistGradientBoosting (selected by validation mIoU) | 63.30% | 44.40% | 78.56% | 55.76% | 1.29% | 4.55 s | 251.18 ms |

Each score covers 2,203,620 common validation pixels. The majority-class baseline was 61.06% accuracy. Support gates passed; accuracy (70%), mean IoU (50%), and minimum class IoU (25%) gates failed. Balanced-accuracy gates passed. Peak experiment RSS was 1,051.19 MiB. Artificial-surface precision was 1.29% and recall 82.44%, showing severe commission error despite its recall. Four grouped classes cannot validate the production model’s five classes or individual buildings/roads. No untouched final set was opened because the candidate did not qualify; no accuracy tuning against old final labels occurred. Both candidate joblib files are research artifacts, not deployable models. The original production ONNX SHA-256 remains `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`.

### Public map provider

The saved bounded application-sized query to the public Overpass endpoint returned HTTP 502 with an explicit “at capacity / request queue is full” response; other earlier bounded probes returned timeouts/504. A tiny London hospital request had succeeded in an earlier check, which shows intermittent provider availability, not reliable application-sized detail coverage. Do not retry repeatedly or represent a failed query as empty results. Current behavior should show provider failure and retain the dated local Geofabrik fallback only inside its actual Western India coverage (Ahmedabad extract, timestamp documented in README). No global live-detail success is claimed.

## Checks on current checkout

- From `backend/`: `.venv/bin/python -m pytest -q` — **206 passed, 29 warnings** in 2.24 s. Warnings are raster fixture georeferencing warnings and upstream/runtime warnings; none were suppressed.
- From project root: `npm run lint` — passed; `./node_modules/.bin/tsc --noEmit` — passed.
- From project root: `npm run build` — completed successfully. The full output is [`build-after-race-fix.txt`](build-after-race-fix.txt); it contains existing bundler dynamic-import, sourcemap, and route-classification warnings.
- Browser race check: `python3 scripts/history_race_qa.py --output qa-output/renewed-20261106T055211Z/history-race-root-fix` — passed; fixture-intercepted UI flow, not a real-provider journey.

The broad Chromium/Firefox/WebKit suite, full live-smoke suite, all-route current-checkout browser journey, current-service ownership/readiness check, clean-install test, and refreshed dependency advisory scan were **not** rerun in this continuation. Prior evidence remains useful but is not evidence for the latest source. This continuation therefore does not certify all modules or the whole application complete.

## Key source and model hashes

SHA-256 at handoff:

| File | SHA-256 |
|---|---|
| `backend/models/landcover.onnx` | `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4` |
| `backend/app/infrastructure.py` | `e28648ba69739aa471ca4133ea84d4e4a955ab1364c9aa5373dd2e30989a50d8` |
| `backend/app/config.py` | `3c37e4f743b24da07c53e0279c7400049087890939653e63c9f4e9a5da0b879a` |
| `backend/app/models.py` | `f0cf95509fad51ccff45c2d43531a2b69f65dd1c96dfe9eac75b0f8cbc444fab` |
| `components/satquery-provider.tsx` | `1109b785f200df2c16bfd7996e80c05b09fb060713573b1728af6ce9854b502d` |
| `scripts/history_race_qa.py` | `0a1f3b86f9c1f9df762b74aebce701f6511c5f878b9926ee93d32e5ac73aaed2` |
| `scripts/independent_landcover.py` | `eff0c700d6e474828f6d985afe80455b73409c8bf8498b1247125818ef0e61eb` |
| `scripts/develop_satellite_trees.py` | `03018649d756af5b6b81d40fa8c07e6edd3955f9e7b1369165cbfb07532adc74` |

Do not roll back by resetting the worktree. To inspect this continuation’s source changes, review the current diff and compare these files individually with the scoped baseline manifest in `baseline.json`. Keep historical reports, research artifacts, datasets, exports, and the production ONNX file.

## Run and continue

From `backend/`, start the API with `.venv/bin/python run.py` (port 8004). From project root, start the frontend with `npm run dev` (port 3000). Ollama, if used, remains local on port 11434. Follow project port rules and do not stop or take over an existing process.

Before claiming completion, run the required current-checkout all-route and cross-browser checks, live API flows and real map-provider journeys with bounded requests, verify the newly built app is what is served, and capture new dated evidence. Live ohsome v2 needs the user-configured private key. Continue scientific model work only with training/validation data until a candidate passes its frozen gates; only then freeze genuinely untouched new final geography before its one evaluation. Keep the existing model if no candidate qualifies.
