# Follow-up: unresolved external and scientific gates

Date: 2026-11-06 11:20 UTC  
Scope: diagnose the three open items from the current-checkout report and make safe application-side progress. This does **not** claim whole-project completion.

## Why each item was unresolved

### Satellite land cover

Inference is operational, but the trained candidate did not meet the frozen scientific acceptance gates. In the held development validation summary, the best candidate scored 44.40% mean IoU against the 50% gate, and artificial-surface IoU was 1.29% against the 25% per-class gate. Its artificial-surface precision was 1.29%: it marked many non-artificial pixels as artificial to obtain 82.44% recall. Only 5,576 validation pixels across 7 chips were labeled artificial surface, amid 2,203,620 valid pixels overall. The four grouped LandCoverNet classes also do not prove the production model's five classes or building/road object detection. This is data/label/model evidence, not an inference endpoint outage.

**Safe disposition:** preserve the production checkpoint and label segmentation experimental. The previous frozen validation has already been used for development. Further tuning on it would increase selection bias and cannot establish qualification. Do not open the previously used final labels or retune against them. A meaningful next qualification attempt requires a new licensed Sentinel-2 dataset with stronger, well-defined artificial-surface support, geography-separated development regions, and a fresh untouched final geography frozen before it is evaluated. No amount of changing thresholds or relaxing the acceptance gates is an evidence-based fix.

Production model SHA-256 remains `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`. Existing development manifest SHA-256 `911a224d402768ae84eb68ff9a34bfbd31f1a3145f3978a083664e68967d9334`; results SHA-256 `e5706fad284407ef26ca1f0e1f3dc345fbc6afdfd55373306753ac7bbeceb3e3`.

### ohsome v2 history

The v2 migration requires an API key on every request; the official migration guide documents the fixed v2-rc URL, Authorization header, and v1 shutdown on 2026-11-30. This machine has no `OHSOME_API_KEY`. Existing v2 parsing/auth/quota/error tests pass; they cannot prove real authentication or provider response behavior. The satellite-change flow correctly keeps its result when optional mapping history fails.

**Safe disposition:** no key was requested in chat or printed. To close live verification, create the free key and configure `OHSOME_API_KEY` privately in `backend/.env`, restart the backend, and run one bounded real history request. Until then, report live v2 as unverified and satellite analysis as independently usable. Source: [official ohsome migration guide](https://docs.ohsome.org/ohsome-api/stable/migration_guide.html).

### Global street details

The observed full-detail failures come from overloaded public Overpass instances (capacity/queue-full/504/timeouts). The app already bounds request size/time, respects Retry-After, cools down failed providers, clears old-location features, and reports unavailable data honestly. The local Geofabrik snapshot cannot fill this global gap because its dated coverage is Western India only. Current provider guidance confirms the public service is overloaded and best-effort, without an availability guarantee.

**Application-side repair added:** an opt-in keyed Overpass.ch provider is now tried before public instances when `OVERPASS_API_KEY` is configured. Requests use a fixed provider host/path and send the key in `X-API-Key`, not in the URL; response metadata publishes only a safe provider URL. Tests assert the credential is absent from the URL, response, planner text and cooldown identifiers. On quota failure, the app honors `Retry-After` and falls back once through the existing community providers. The documented free account is non-commercial, with 10,000 requests/month, 30/minute, one parallel query; it is suitable for local evaluation, not a no-limit production promise. The user must configure the free key locally before authenticated live verification. Sources: [Overpass.ch official limits/docs](https://overpass.ch/docs), [official provider alternatives guidance](https://overpass.ch/guides/overpass-api-alternatives).

One bounded London probe of the alternate public VK Maps instance timed out; no additional public endpoint was added based on that failure. The Britain-only alternative has an explicit no-scraping policy and was not integrated. With no key, global live detail availability is still externally blocked; no features were fabricated.

## Changes and verification

- Added optional `overpass_api_key` configuration, `.env.example` instructions, fixed-host/header authentication, sanitized public provider identity, and planner DLP redaction. Added support for `backend/API_KEY.env` after `.env`; `.gitignore` explicitly excludes the key file.
- Targeted map provider tests: **18 passed**, including the separate key-file loading and precedence check. Full backend suite: **209 passed, 29 warnings**. Fixed-port test passed for 8004. `pip check` reports no broken requirements; `git diff --check` is clean; `node scripts/test_geography.mjs` passes. The health API returned `{"status":"ok","collection":"sentinel-2-l2a","credentials_configured":true}`. This verifies API liveness and configured CDSE credential presence only, not live ohsome authentication or global Overpass availability.
- README describes the non-commercial limits, local-only setup, and the fact that authenticated live verification awaits a privately configured key.
- Both `OHSOME_API_KEY` and `OVERPASS_API_KEY` were checked as absent without printing any environment contents.
- Live authenticated ohsome/Overpass tests remain unrun for that reason. LandCoverNet final test remains unopened. No historical report or model was overwritten.

Current source hashes: `backend/app/infrastructure.py` `4d005809fcc4b5cd5a639db2b9581ccde6909f16a7e33d5c92b281371c07a479`; `backend/app/config.py` `6c2fd9e0844f87daa2ec32be67ea7243f080c1bd62adeda6175b82bdee5430c7`; `backend/tests/test_infrastructure.py` `a9abe97ded8a43d55791863007d98611999b024cc0098ff0be157de3022bd9ad`.

Exact current-checkout commands:

```sh
cd backend
.venv/bin/python -m pytest -q
.venv/bin/python -m pip check
cd ..
git diff --check
node scripts/test_geography.mjs
```

Backend test output after the local key-file support is saved in `backend/validation/followup-20261106T1120Z/pytest-after-api-key-env.txt` (209 passed, 29 warnings). The earlier pre-key-file run remains in `pytest.txt`.
Other check output is in `local-port.txt`, `pip-check.txt`, `diff-check.txt`, and `geography.txt` beside the pytest log.

## Status and next action

This follow-up repaired the missing authenticated-map fallback in application code and reverified the backend. It cannot make a missing private key or inadequate independent labels appear. Overall completion remains **incomplete** until new qualifying satellite evidence is available and live ohsome v2 plus keyed map-provider journeys are verified. Keep production segmentation experimental. When the owner configures either free key privately, perform one small, bounded real request, preserve redacted logs, verify the UI flow and failure recovery, then update this report and the resume notes.
