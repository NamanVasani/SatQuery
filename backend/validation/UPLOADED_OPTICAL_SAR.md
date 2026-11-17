# Uploaded optical–SAR evidence: verified contract and limits

`POST /api/uploads/geotiff/optical-sar` accepts multipart `optical`, `sar` and JSON-string `metadata`. The corresponding form is on `/uploads`; the local `/docs` explorer supports both file roles and metadata. The original RGB, bi-temporal and catalogue endpoints remain available.

The JSON contract is in `upload-fusion-metadata.schema.json`: explicit green/NIR/SAR band numbers, optical reflectance [0,1], calibrated SAR dB or linear power, polarization, sigma0/gamma0 quantity, declared sensor names, timezone-qualified acquisition dates and calibration reference. Different CRS/grid/dimensions, invalid bands/units, raw DN/amplitude, uncalibrated ranges and empty common masks fail locally. Sensor/calibration declarations are not independently authenticated.

The method computes NDWI and converts calibrated linear power with `10*log10(power)`. It reports water-sensitive optical, low-backscatter and joint threshold fractions on the same valid sampled denominator. These are evidence proxies, not a learned semantic fusion model, validated water/flood labels or built-up classification. There is no calibrated accuracy/confidence score. At most 512 pixels on the longest edge are sampled without upscaling; source pixel-grid proportions and sampled GeoTIFF georeferencing are preserved. Native-resolution/full-raster accuracy, geographic area and subpixel image registration are not inferred.

## Evidence

- Fixture-only: 17 focused numerical/validation tests in `tests/test_upload_fusion.py` cover independently known fractions, dB/power equivalence, masks, band/grid/CRS/unit rejection, proportion-preserving sampling and exported GeoTIFF bounds/nodata.
- Real provider: `qa-output/live-upload-fusion/` contains original CDSE Sentinel-2/Sentinel-1 rasters and provenance, masked/calibrated uploads and source hashes. The producer copies actual calibrated bands and provider-valid masks; it does not invent private sensor metadata. Source observation gap: 19.42 hours. This is not Cartosat/RISAT validation.
- Live browser: `browser-checks.json` records independent NDWI/backscatter/joint recomputation, JSON/GeoTIFF hash matching, image/graph choices, lightbox, desktop/mobile layout and API explorer upload. Injected image failure/retry and held-request cancellation/module switching are explicitly labelled UI fixtures.
- Performance: eight real-source uploads in four rounds of two concurrent users; p95 0.084 s, process peak RSS 75.88 MiB, zero provider requests. This measures this bounded local evidence workflow, not combined-model/production capacity. Images and statistics arrive together; separate image-stage time is uninstrumented.

## Frozen local handoff

Run `scripts/freeze_uploaded_fusion.py` with `--optical`, `--sar`, `--metadata` and a new `--output` directory. It checks source/export hashes, records the executing method hash, saves JSON plus a sampled georeferenced threshold signal and refuses overwrite. `frozen-prediction-v2/` (current method), retained `frozen-prediction/` and `freeze-integrity.json` contain the verified public-input example. No reference labels are opened and nothing is submitted remotely.

An authorized official package must still establish its actual band identities, radiometric conversion, calibration quantity, polarization, input/submission format and required tasks. Raw Cartosat/RISAT DN calibration is not implemented without those specifications. Keep hidden references with organizers and obtain independent scoring. A generic calibrated-input adapter and public-input bundle cannot establish private-sensor accuracy or finish acceptance check 20.
