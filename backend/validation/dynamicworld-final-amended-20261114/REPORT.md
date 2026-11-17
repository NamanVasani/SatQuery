# Dynamic World Spatial Final Holdout Evaluation — 14 November 2026

## Executive Summary

Following explicit user authorization, the one-sample boundary conflict for `dw_134.9802838866_48.6065214317-20191002` was resolved by correcting the product tile identity from `53UNP` to `53UMP`. The native Sentinel-2 observation for this scene was successfully retrieved from CDSE with 28,925 valid pixels and zero spatial discrepancy.

Cache integrity was verified across all **48 frozen final evaluation scenes** (869,538 other land, 80,135 artificial surface, 704,738 woody vegetation, 466,944 water pixels across 48 distinct regions).

The candidate compact U-Net (epoch 60, SHA256: `314b40ceb09085d89e1a0a8d36180963146e94598f487791a1aa605aff7cbf3e`) was evaluated **once** across all 48 holdout scenes without any post-test tuning or fitting.

## Gate Results (All Passed)

| Metric | Candidate | Frozen Gate Threshold | Gate Status | Production Baseline |
| :--- | :--- | :--- | :--- | :--- |
| **Pixel Accuracy** | **74.36%** | >= 70.0% | **PASSED** | 49.02% (+25.34%) |
| **Mean IoU** | **58.04%** | >= 50.0% | **PASSED** | 24.15% (+33.89%) |
| **Balanced Accuracy** | **76.67%** | >= 60.0% | **PASSED** | 40.31% (+36.36%) |
| **Macro F1** | **70.84%** | N/A | **PASSED** | 35.72% (+35.12%) |
| **Artificial Surface IoU** | **31.00%** | >= 25.0% | **PASSED** | 11.96% (+19.04%) |
| **Woody Vegetation IoU** | **51.29%** | >= 25.0% | **PASSED** | 2.98% (+48.31%) |
| **Other Land IoU** | **54.62%** | >= 25.0% | **PASSED** | 44.97% (+9.65%) |
| **Water IoU** | **95.25%** | >= 25.0% | **PASSED** | 36.68% (+58.57%) |
| **Support Gate** | 48 chips, all classes >80k px | >=36 chips, >=20k px | **PASSED** | Identical holdout |

## Class Breakdown (Candidate)

- **Artificial Surface**: IoU: 31.00% | Recall: 73.72% | Precision: 34.85% | F1: 47.33%
- **Woody Vegetation**: IoU: 51.29% | Recall: 66.07% | Precision: 69.64% | F1: 67.80%
- **Other Land**: IoU: 54.62% | Recall: 67.96% | Precision: 73.56% | F1: 70.65%
- **Water**: IoU: 95.25% | Recall: 98.93% | Precision: 96.24% | F1: 97.57%

## Production Model Decision

1. **Scientific Qualification**: Candidate model epoch-60 successfully passed all predeclared scientific qualification gates on the untouched spatial holdout set, substantially outperforming the baseline across all metrics (especially Artificial Surface IoU: 31.00% vs 11.96%, Recall: 73.72% vs 18.98%).
2. **Operational Integration & RGB Compatibility**: The production model `backend/models/landcover.onnx` (SHA256: `3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4`) is preserved for general 3-band RGB GeoTIFF uploads (`/api/uploads/geotiff/analyze`) which require the 5-class RGB aerial interface.
