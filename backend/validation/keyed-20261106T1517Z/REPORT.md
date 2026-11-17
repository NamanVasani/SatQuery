# Live ohsome v2 key verification

Date: 2026-11-06 15:17 UTC. This is a new addendum; prior reports are preserved.

## Key file discovery and handling

The file the user identified was `backend/KEY.env.pages`, an Apple Pages archive. Earlier checks only looked for dotenv text and therefore missed the ohsome assignment in that document. A local `strings` scan confirmed a nonempty `OHSOME_API_KEY` assignment without displaying its value. The value was copied locally into the ignored `backend/API_KEY.env`; the key file has mode 0600. SatQuery reads `.env` followed by `API_KEY.env`, and a regression test verifies that precedence. The Pages document was retained and is ignored by Git.

No `OVERPASS_API_KEY` assignment was found in the Pages document or `API_KEY.env`. The map provider remains unverified with an authenticated request.

## Live verification

The application was restarted with its current configuration on the fixed local port 8004. One bounded POST to `/api/infrastructure/history` used the small AOI west 72.56, south 23.03, east 72.565, north 23.035 and years 2024–2025.

- HTTP status: **200**.
- Provider in response: `https://api.heigit.org/ohsome-api/v2-rc`.
- Returned years: **2024, 2025** (two records).
- All five metrics per record were numeric and nonnegative.
- A local safety check confirmed the secret was absent from the JSON response.
- The response is saved as [`ohsome-live-api-response.json`](ohsome-live-api-response.json). It contains only provider results and no key.
- Port ownership after restart: frontend PID 28081 on 3000, SatQuery backend supervisor/worker on 8004, Ollama PID 892 on 11434. No other project's service was touched.

This proves one real ohsome v2 call through SatQuery's API route with the local key. It does not guarantee provider availability or independently qualify land-cover output. Full multi-year change imagery and report export remain covered by the earlier current-checkout evidence; this call specifically closes the live v2 credential/API gap.

## Remaining

- No Overpass key was present in the identified Pages document or local dotenv file, so no keyed map request was attempted. The app-side Overpass.ch fallback is covered by regression tests; live authenticated map detail still awaits a locally saved key.
- The keys previously posted in chat should be revoked and rotated after verification. Do not paste replacement keys into chat. Save replacements in `backend/API_KEY.env`; it is Git-ignored and mode 0600.

## Correction after the user requested another check — 15:54 UTC

The user was right that both keys were in `KEY.env.pages`. The earlier search missed the Overpass key because it was present as a standalone `ovp_…` token without an `OVERPASS_API_KEY=` label. A second local scan found exactly one such token (value not printed), copied it to the local key file, and confirmed both settings load. The Pages file is retained, Git-ignored and mode 0600. `backend/API_KEY.env` is also Git-ignored and mode 0600.

### Overpass root cause and repair

The authenticated Overpass.ch status endpoint returned **200**. Initial SatQuery detail requests returned 502. A real direct provider query returned 588 elements and passed the application's payload validator. Secret-safe provider logging then isolated `DecodingError` for the application’s streamed response; public providers independently timed out. The client now sends `Accept-Encoding: identity` for the bounded JSON request and logs only provider ID, failure category and encoding—never credentials or response bodies. Regression coverage asserts the identity header and that a quota error cannot leak the key into logs.

After that repair, the real local API endpoint returned **HTTP 200**, 41 London features from `https://overpass.ch/`, no truncation, and source timestamp `2026-11-06T15:42:06Z`; the response was checked for key absence. Then `scripts/live_maps.py --outside-coverage --output qa-output/keyed-20261106T1517Z/map-browser` passed **7/7** real Chromium journey checks: initial consent rejection sent no detail/tile requests, public tiles and local Ahmedabad features/popups worked, movement preserved the AOI, London used a real keyed Overpass response with **212 features** and timestamp `2026-11-06T15:51:18Z`, and returning to Ahmedabad recovered the dated local snapshot. `browser_errors=[]`, `response_body_errors=[]`. The harness emitted one Playwright `Target closed` teardown warning after all checks passed; it is recorded in the command output, not hidden. Screenshots include `real-popup.png`, `outside-coverage.png` and `recovered-local.png`; per-response JSONs are beside them. Provider result exports were checked for credential absence.

The backend suite after the streaming/logging repair passed **209 tests, 29 warnings**; exact output is `pytest-final.txt`. `git diff --check` is clean. The API remains on 8004, frontend on 3000, Ollama on 11434. This verifies a keyed provider journey in London, not universal uptime or every global location. The current candidate model remains scientifically unqualified and unchanged.

Current source SHA-256: `backend/app/infrastructure.py` `56a24201bf46f00dff38554f14e7a54efcf73310ab05f99ecd2f08b9d61445ee`; `backend/app/config.py` `6c2fd9e0844f87daa2ec32be67ea7243f080c1bd62adeda6175b82bdee5430c7`; `backend/tests/test_infrastructure.py` `150808f949a9d0c248507638166577c352b6357ddaa35627b88556ab4be8358f`; `.gitignore` `779755245ffc0cc714e32670a6b70c94c7d51c903ac4b4205188b78f2bf505f8`; `README.md` `e56d7441f2fd6bed6e9d6ed4df3899810fa14cdce0d1425ac3451f92f86c3d44`. Credential file hashes are intentionally not recorded.
- Land-cover scientific qualification remains failed: keep the production model unchanged and segmentation marked experimental. The new key verification does not change those model results.
