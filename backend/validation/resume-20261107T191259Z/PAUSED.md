## Superseded by authorized resume — 8 November 2026

The user resumed work. Read [the current report](../continuation-20261108/REPORT.md) and completion-state.json. The original pause checkpoint below is retained as history.

# Paused at the user’s request

Read this checkpoint before resuming. No acquisition/training is running. `recover_available.py` was stopped with SIGINT, exit130; the KeyboardInterrupt in `available-recovery.log` is intentional. Frontend/API/Ollama were left available on3000/8004/11434; verify current ownership before using them.

## Exact data state

- Frozen experiment: `backend/validation/dynamicworld-20261107T0353Z/`;176 development samples,128train/48validation. Original protocol/manifest unchanged.
- Main cache: **161 records:113train/48validation**. No `dataset.json` has been assembled and no training started.
- One additional exact acquisition is fully staged and hashes verified in `backend/validation/resume-20261107T191259Z/planetary-staged/`: `dw_32.7325004460_36.8649917791-20170514`,59919valid pixels. Staged NPZ/TIFF/JSON plus calibration XML; source is Microsoft Planetary Computer, unsigned provenance only. Temporary anonymous SAS remained in memory. This is the same acquisition on a reprocessed legacy baseline, not a replacement location/date.
- Thus **162 acquisitions are available;14 remain to recover**, after installing the staged record. `completion-state.json` lists15 IDs absent from the main cache, including that staged record.
- Earlier complete-array/hash/grid audit covered126cached records only (`cache-integrity-final.json`). Rerun `verify_cached.py` against the completed cache, saving a NEW audit filename to preserve that126record snapshot.

## Application work completed

209backend tests;8script regressions; lint/types/geography/texture/build; all3browsers/8routes/8sizes; discovery/touch/history race;13live API checks; all5real browser modes plus downloaded JSON/decoded image/provenance hashes; keyed ohsome2024–2025;212real London map features; npm0advisories/PythonOSV0of50packages. See REPORT.md and matching `qa-output/resume-20261107T191259Z/`. Full five-mode latency optical11.089s/change6.577s/SAR4.054s/model3.546s/upload.348s.

Scoped source changes: `scripts/live_smoke.py` now finalizes failed evidence and refuses overwrite; `scripts/recover_dynamicworld_cog.py` supports neighbouring-UTM label grids using nearest-neighbour alignment; `scripts/acquire_dynamicworld.py` integrates exact public fallback for missing CDSE catalogue matches and defers private auth until needed; three regression test files. Final tests are `script-tests-final.txt`8passed. Baseline at matching QA/baseline; source identities in source-manifest.json (refresh if needed after later source edits). Production model originalSHA unchanged.

## Resume sequence after a new instruction to continue

1. Read rules, README, REPORT.md, this file, completion-state.json, experiment protocol/addenda. Respect the current user pause until resumed.
2. Check process ownership. Do not run concurrent dataset writers. Preserve all caches, staged records, old final tests, weights and evidence.
3. Verify the staged row ID, NPZ/TIFF hashes, frozen split/label grid, then copy its three hash-named files into experiment/data only if destinations do not exist. Retain staging/XML as provenance. Do NOT rerun the single-sample Planetary script over its existing stage.
4. Resume remaining public acquisition with `backend/.venv/bin/python backend/validation/resume-20261107T191259Z/recover_available.py`, redirecting to a NEW log. It uses exact frozen locations/dates, cached catalogues, serial bounded reads/no retries, records genuinely unavailable exact acquisitions, and stops on malformed/transport/alignment errors. It does not change gates or train on a subset. Original CDSE driver with tested public fallback: `backend/.venv/bin/python scripts/acquire_dynamicworld.py --output backend/validation/dynamicworld-20261107T0353Z`. Use supported approvals if networking needs them.
5. CDSE identity was intermittently unreachable: initial failures, subsequent13live/API5browser successes, then auth failures again. An unauthenticated GET405 did not prove credential exchange readiness; even a30sconnect credential probe failed (`auth-long-connect-diagnostic.json`). Do not raise timeouts or blindly repeat auth. Legacy EarthSearch and Collection1 lacked the staged2017acquisition; Planetary Computer had it. Its product XML proves quantification10000, no offset, nodata0/saturation65535 despite absent TIFFnodata tags; the staged script explicitly applies these values. Do not invent calibration for other processing baselines.
6. Once176records exist, assemble dataset.json using the acquisition driver (all valid cached rows require no network/auth). Audit hashes, raw→NPZ equality, CRS/affine, exact source acquisitions, masks, duplicates, class/region support, geography and licenses. Do not change the176sample assertion or support gates to bypass missing inputs.
7. Freeze training with `backend/.venv/bin/python scripts/develop_dynamicworld.py --output backend/validation/dynamicworld-20261107T0353Z --packages qa-output/spatial-20261106T161616Z/torch-packages --freeze`; then run the same command without `--freeze`. Read code/protocol first. It is one60epoch CPU U-Net run, fixed20/40/60checkpoints, maximum validation mIoU selection, fixed gates. No training artifacts/protocol currently exist; confirm before running.
8. Report metrics/per-class/confusion/geography/uncertainty/baselines/latency/RSS. Final-test labels remain unopened. Only if development qualifies should a genuinely untouched final geography/protocol be frozen and evaluated once. Production integration requires independent qualification, licensing and real bands/preprocessing/API/UI/installer/report/tests together. Otherwise preserve the experimental original model and report the actual gap.

The earlier U-Net failed:87.98%accuracy/62.70%mIoU/69.49%balanced/68.61%macroF1; artificial IoU1.51%<25%. These are reused historical validation outcomes, not the unfinished Dynamic World results. Do not tune against consumed final tests or promise that the new run will qualify.
