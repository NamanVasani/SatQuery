# Open-item loop status — 2026-11-06

## Model development

`tree-development/protocol.json` froze the development-only tree comparison. Empty chips are excluded with explicit zero support; selection did not inspect labels. 24 train and12 validation MGRS tiles retained, with actual asset-derived minimum cross-split chip-center separation 513.66 km. 1328 assets pinned. 6/1328 samples had zero valid pixels. Both candidate class support gates passed. ExtraTrees: accuracy62.55%, mIoU43.35%, balanced77.17%, macro F155.93%; artificial IoU1.25%. HistGradientBoosting: accuracy63.30%, mIoU44.40%, balanced78.56%, macro F155.76%; artificial IoU1.29%. Accuracy, mIoU and minimum-class-IoU gates failed. No final test opened; original production model SHA is unchanged. Candidate joblib files are research artifacts only, with hashes in development-results.json.

## History failure/recovery

Root cause: change analysis awaited imagery and optional history in one `Promise.all`. A pending history request prevented an image failure from surfacing. The code now awaits the two required images first, checks errors, then awaits optional history only when both images succeeded. `scripts/history_race_qa.py` exercised delayed history + failed imagery, then a successful optical run and export. Evidence: `qa-output/renewed-20261106T055211Z/history-race-root-fix/result.json`; cancelled history and sibling image requests, no browser errors, clean optical report. Backend suite after fix:206 passed,29 upstream/fixture warnings. Lint and TypeScript passed; production build was started and output is `build-after-race-fix.txt`.

## ohsome

V2 fixed-host JSON requests, authorization header secrecy, columnar result validation, exact yearly series, zero-vs-missing and401/403/429 behavior are unit-covered in `backend/tests/test_history_v2.py`. Backend suite passes. `backend/.env` was checked without printing any values: OHSOME_API_KEY is not configured. Therefore live v2 authentication/integration remains unverified. README now documents local setup and v1 shutdown date. Real current v1 metric requests timed out for building count/area/shops/amenities while road length succeeded; histories failed honestly under the 12-second endpoint budget. No fabricated outputs.

## Remaining

- Complete/check build output and update `audit-20261105/RESUME.md`.
- Live v2 cannot be authenticated until a free key is configured privately in `backend/.env`; never request it in chat or log it.
- Global Overpass application-sized queries return capacity/queue-full/504 despite one tiny live hospital query succeeding. Regional dated India extract remains usable only in its explicit coverage; no global success claim.
- Satellite segmentation remains experimental; no candidate qualified. New test geography must not be opened after failed development gates.
