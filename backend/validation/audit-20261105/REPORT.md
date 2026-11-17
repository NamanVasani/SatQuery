# SatQuery-AI audit — 5 November 2026

## Assessment and scope

The local research application has working automated coverage and real local ONNX inference. This audit corrected reproducible data-quality, provider-validation and browser-origin defects and reduced a measured change-analysis bottleneck. **Reliable real-time land-cover accuracy remains unresolved.** No new trained model, accuracy improvement, production readiness or bug-free status is claimed.

Reviewed the application routes, frontend context and map components, backend endpoints and integrations, configuration, model loading and preprocessing, evaluators, dependency declarations, existing tests and validation artifacts. Reviewed the final changed implementation against an independent snapshot. Browser and external-service execution could not complete in this environment; this is not an exhaustive runtime certification.

The requested project is SatQuery-AI, located at `~/Desktop/PROJECT/SatQuery-AI`. Winner prediction, unfinished sports seasons and joint goal-score probabilities are unrelated to this codebase; no sports model was modified. The 60% request cannot serve as proof of satellite accuracy without a defined population, class mapping and independent evaluation.

## Components and workflows

| Component | Implementation and dependencies | Workflow / state |
|---|---|---|
| Frontend | React 19, Vinext/Vite, Leaflet, D3 globe | Home globe/maps; query, optical analysis, change, radar, land-cover, uploads and reports pages; `/explore` redirects home. Shared React context holds AOI, settings and results. |
| API | FastAPI/Pydantic, httpx, NumPy, rasterio | Validates requests, queries providers, measures rasters, returns provenance and structured results. Local-only service, bounded in-memory caches and rate limiting. |
| Imagery | CDSE STAC and Sentinel Hub Process API | Search scene → daily TILE mosaic → raster plus contributing-source metadata and SHA-256 → measurement/rendering. Sentinel-2 optical and Sentinel-1 terrain-corrected radar. |
| Maps/history | Bundled Natural Earth and NASA globe; opt-in OSM tiles, Overpass and ohsome | Viewport features with bounded queries and fallback provider; annual mapping-history summaries. Mapping dates are not construction dates. |
| Language model | Local Ollama, default `llama3.2:3b` | Filter question → verify downloaded local model → structured allowlisted plan → tools. No imagery sent to LLM. No task-specific training/evaluation dataset found. |
| Segmentation | Pinned DeepLabV3+ LandCover.ai ONNX, CPU runtime | RGB → 512×512, divide by 255 → five-class segmentation → valid-pixel fractions and masks. Same inference shared by satellite and GeoTIFF endpoints. |
| Persistence/deployment | Exported JSON; Cloudflare configuration placeholders | No implemented application database workflow to benchmark. D1/R2 configuration is not evidence of a working database integration. Fixed frontend/API ports remain 3000/8004. |

## Confirmed defects and fixes

Initial dedicated regressions reproduced 34 failures; five further malformed-map cases also failed before their fix. Existing tests initially passed, showing gaps in previous coverage.

1. **Optical cloud contamination:** tile-level cloud filtering and `dataMask` accepted cloudy/shadow/snow pixels. All optical render/index scripts now request SCL and select only classes 4/5/6/7, recording only sources actually used. Radar remains independent of optical SCL. This can reduce valid area and produce transparent pixels or a no-valid-data error. SCL is imperfect and class 7 is unclassified; the mask does not establish ground-truth land-cover accuracy.
2. **Undefined spectral ratios:** zero denominators were counted as valid zero indices. They now return invalid masks, permitting a later valid mosaic sample where available. Nonfinite rendered values are excluded.
3. **Fabricated history zeros:** missing annual records or values became zero counts and were cached. History now requires complete, unique requested timestamps and finite nonnegative measurements; counts must be integral. Missing data returns 502; measured zero remains valid.
4. **Malformed scene/authentication responses:** missing or malformed STAC data produced empty success or internal errors; invalid token expiry could pollute cache. Scene fields and token lifetime are validated before updating caches. Invalid responses become 502, while valid empty search results remain valid.
5. **Analysis-grid mismatch:** optical/SAR rasters with unexpected dimensions/bands were accepted. Dimensions and band counts now match requests; masks must equal 1 and measurements must be finite. This prevents wrong-grid broadcasting and invalid pixels entering summaries.
6. **Cross-origin browser writes:** CORS restricted reading but did not prevent simple multipart requests reaching local upload processing. Untrusted supplied browser origins are now rejected before processing; configured frontend origins, same-origin requests and nonbrowser clients still work. This is not production authentication.
7. **Malformed map elements:** null elements/tags, missing coordinates and invalid coordinate ranges could crash parsing or reach the browser. Element identity, tags and geometry are now validated within the provider fallback boundary; malformed primary data tries the existing backup, and failed providers return 502 rather than a fabricated empty map.

The cloud-mask rationale follows the provider documentation: [dataMask identifies missing data](https://docs.sentinel-hub.com/api/latest/user-guides/datamask/); [maxCloudCoverage describes an entire tile](https://docs.sentinel-hub.com/api/latest/data/sentinel-2-l2a/); [SCL distinguishes cloud, shadow, snow and other classes](https://custom-scripts.sentinel-hub.com/custom-scripts/sentinel-2/scene-classification/).

## Performance baseline and result

Reproducible results: [before.json](before.json), [after.json](after.json); runner: [benchmark_audit.py](../../../scripts/benchmark_audit.py). Python 3.11.15, macOS arm64. Seven runs for latency distributions. Real ONNX weights; deterministic synthetic RGB for inference and integration checks, never accuracy measurement.

| Measurement | Before | After | Interpretation |
|---|---:|---:|---|
| Change endpoint median | 170.527 ms | 83.871 ms | 50.8% lower in controlled provider fixture |
| Change endpoint p95 | 176.289 ms | 88.571 ms | Four independent 40 ms waits; now two concurrent pairs |
| Warm ONNX median | 80.389 ms | 83.084 ms | Inference unchanged; no speedup claimed |
| Warm ONNX p95 | 80.802 ms | 83.805 ms | Seven-run estimate, not a production SLO |
| CPU time for seven inferences | 1109.268 ms | 1139.435 ms | No CPU optimization claimed |
| Full raster analysis | 166.071 ms | 168.327 ms | Single run |
| Upload ASGI endpoint | 165.407 ms | 171.000 ms | Real model, synthetic GeoTIFF, single run |
| Process peak RSS | 263.75 MiB | 267.70 MiB | Whole benchmark process, not isolated model memory |

Root cause: before/after catalogue requests and raster requests were sequential despite independent inputs. Two `asyncio.gather` pairs remove avoidable waits. The serialized response SHA-256 is identical before and after. Provider latency was simulated, so this is not a measured live-provider speedup or throughput claim. Cold-model timings varied 520.256 → 114.184 ms without model-code changes; initialization/filesystem caching confounds them, so they are not attributed to this optimization. No speculative inference/cache/database optimization was introduced. Live service latency, load behavior and database queries were not measured.

## Model audit and evaluation

Existing checkpoint SHA-256 remains `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`. Its five classes are background, building, woodland, water and road. Cached CPU session, two intra-operation threads and one inter-operation thread, bounded inference concurrency and threadpool execution remain unchanged.

Confirmed weakness: an aerial-trained 25–50 cm RGB model performs poorly on 10 m satellite imagery. The stored pilot supports poor generalization, not a trained replacement. Other possible contributors—geography, seasonal labels, rendering gain and resampling—are hypotheses; this audit did not run ablations establishing their individual effects.

The old evaluators reported accuracy/IoU but lacked class recall, precision, F1, balanced accuracy and majority-class baselines. Both now share validated confusion-matrix metrics. Undefined per-class precision/recall remains null, rather than fabricated zero. A majority-only classifier test demonstrates why pixel accuracy alone can mislead. The Sentinel evaluator now uses the same SCL usable-class rule as live optical processing; its file-based RGB conversion is still a pilot approximation to live processing.

[metrics-review.json](metrics-review.json) recalculates metrics from the **unchanged stored October 13 confusion matrices**. It does not run new inference, tune a model or validate the changed SCL pipeline.

| Historical evaluation | Pixel accuracy | Mean IoU | Balanced accuracy | Macro F1 | Majority baseline |
|---|---:|---:|---:|---:|---:|
| 15 aerial test images, five classes | 95.39% | 78.66% | 89.97% | 87.10% | 66.39% |
| 12 Sentinel-2 chips, four grouped classes | 60.25% | 23.39% | 38.62% | 32.17% | 65.75% |
| Improved / replacement model | Not trained | Not available | Not available | Not available | Not available |

Satellite artificial-surface recall is 3.16%; woody-vegetation recall is 1.64%. Only 190 artificial-surface reference pixels are present, and water comprises 65.75% of reference pixels. The model is below the majority baseline on aggregate accuracy. Adjacent pixels are correlated; the sample does not supply hundreds of thousands of independent validation examples. Grouping buildings and roads into artificial surface also cannot verify those original classes independently.

The aerial evaluator verifies official test membership and split disjointness in its input archive, but the upstream checkpoint's actual training membership was not independently established. No local training pipeline or labeled training corpus was available. No fresh train/validation/test comparison, tuning, cross-validation or candidate-model experiment could therefore be substantiated. The local LLM has response-contract tests but no newly measured planning-accuracy benchmark.

**Selection:** preserve the existing checkpoint as an explicitly experimental option; no evidence justifies a replacement. The new SCL preprocessing needs fresh labeled validation. A sensible next experiment requires a satellite-native candidate with compatible bands/resolution, geographically separated training/validation/test scenes, duplicate/overlap checks, representative classes, per-class IoU/recall and a final untouched test set. Do not repeatedly tune against the existing 12-chip pilot or treat a 60% aggregate target as sufficient.

## Integration and verification

Changes are wired through the existing provider layer and endpoints, not confined to notebooks. The real ONNX upload API was exercised through ASGI, and its class fractions, valid fraction, source/model hashes and full mask exactly matched standalone inference on the same synthetic GeoTIFF. This verifies the application endpoint/model integration without claiming a live browser pass. API outputs retain the existing schemas; the satellite endpoint now explicitly says the updated cloud mask lacks fresh labeled validation.

| Check | Result |
|---|---|
| Original backend suite | 73 passed |
| Final backend suite | 129 passed; 19 dependency/fixture warnings |
| Python dependency compatibility | `pip check`: no broken requirements |
| Fixed API port launcher | 1 unittest passed |
| Frontend lint | Passed |
| TypeScript, incremental disabled | Passed |
| Geography / Earth-texture self-checks | Passed |
| Production frontend build | Passed; dependency/configuration/chunk warnings remain |
| Real ONNX and upload API parity | Passed, before and after |
| New provider/SCL/raster/origin/metric regressions | Passed after fixes |
| Actual server startup / browser UI | Blocked: socket binding EPERM; frontend inspector binding EPERM; Chromium MachPort spawn denied |
| Fresh labeled Sentinel-2 evaluation | Attempted; failed at dataset listing with DNS `httpx.ConnectError` before evaluation |
| Live CDSE, Ollama, Overpass / ohsome workflows | Not verified in this audit environment |
| Current online vulnerability scan | Not executed; existing dependency audit is historical, not a fresh security clearance |
| Database integration tests | Not applicable to implemented application; no active database workflow found |

The production build and frontend checks ran on the unchanged frontend. Subsequent edits were backend/evaluator/tests/documentation only. Historic browser and live-module reports remain preserved, but do not prove current execution. No unresolved automated test failure remains; blocked runtime checks are still outstanding.

## Artifacts, preservation and rollback

No production model file was replaced or deleted. No dependency versions, frontend behavior, port assignments or unrelated architecture were changed by this audit. Existing unrelated uncommitted work is preserved.

Before editing, all Git-listed tracked and untracked nonignored source was copied into an independent Git snapshot, commit `c2220b5450bd5e0e321ad0e49ce62652af97a08b`. A durable copy is at `qa-output/audit-20261105/baseline` (ignored by the application repository). It includes the original working-tree status. Secrets, ignored model weights, dependency environments, generated files and datasets were excluded. The original checkpoint remains in place and its hash was rechecked.

[changes.patch](changes.patch) captures only this audit's code/test/documentation changes against that snapshot; [source-manifest.json](source-manifest.json) lists before/after hashes. It deliberately excludes this report and generated measurements to avoid circular hashes. Review the patch before selectively restoring a file from the snapshot; do not run a whole-repository reset, which would discard earlier user work. New files can be removed only if they still match this audit's manifest and are no longer wanted. No source-repository commit was made over the user's mixed pre-existing changes.

New artifacts include the shared metric helper, dedicated regression tests, benchmark runner, before/after benchmark JSON, historical metric review and this report. Existing raw evaluation reports are unchanged.

## Remaining risks and next actions

1. Run the existing browser and live smoke scripts outside this restricted environment, at ports 3000/8004, with local Ollama and CDSE credentials. Verify transparent/cloud-masked images, all analysis modes, GeoTIFF upload, provenance and JSON exports.
2. Rerun the updated labeled evaluator using a **new cache directory and new output filename**; the changed SCL selection can choose different assets, so preserve the old manifest/report. Establish a representative, geographically independent benchmark before comparing satellite-native candidates. Reliable ≥60% live accuracy is not established.
3. The API remains a local prototype. Origin validation complements existing local-client checks; it does not replace authentication, durable distributed limits or production monitoring. Re-run dependency vulnerability checks with network access before release. The pre-existing dependency audit records unresolved JavaScript advisories; their present status was not verified here.
4. Parallel change analysis can place two provider requests in flight instead of one. Confirm account quotas and real service latency during live checks; errors still propagate, and no retry loop was introduced.
5. Scene bounding-box validation assumes non-wrapping 2D boxes, matching current AOI semantics. Broader global/date-line scene support would need explicit handling. SCL resampling, mixed pixels, seasonal differences and provider outages remain limitations.
6. This review and its tests reduce known failures; they cannot certify every page, external response, dependency or model behavior. No claim of perfection or completed ML accuracy target is made.
