# Spatial development experiment — 6 November 2026

Completed two frozen development candidates; neither qualifies. No final-test labels opened; production unchanged.

47 features: six satellite bands and three spectral indices, plus imagery-only 5×5/21×21 neighborhood means, standard deviations and clear coverage. Labels/confidence cannot influence context inputs. Per-chip/class inverse sampling weights correct training sampling. All 1328 assets exactly match the parent hashes; 166 chips,24 training/12 validation MGRS regions, minimum train–validation separation513.663km; no duplicate six-band bundles cross splits. Six empty chips explicitly excluded. Evaluation masks and class grouping unchanged.

| Candidate | Accuracy | mIoU | Balanced | Macro F1 | Artificial IoU |
|---|---:|---:|---:|---:|---:|
| spatial-hist | 82.75% | 59.53% | 73.89% | 67.01% | 3.35% |
| spatial-extra | 80.85% | 58.21% | 73.31% | 65.93% | 3.02% |
| Prior identical-pixel production | 59.59% | 23.60% | 46.56% | 33.54% | 2.66% |
| Prior identical-pixel training_majority | 61.06% | 15.26% | 25.00% | 18.96% | 0.00% |

Selected spatial-hist; unchanged minimum-class IoU gate25% fails. Artificial precision3.55%, recall37.57%. No threshold tuning or easier-pixel exclusions. Full per-class metrics,confusion,regions,2000-draw region-bootstrap intervals,training/inference timing,RSS and provenance in results.json. Validation was previously reused for development; these scores do not establish generalization.

Training 19.48s; peak process RSS775.52MiB. Inference timings include cached raster loading/context calculation. Bootstrap mIoU95%: [0.4348125844360548, 0.6663332461720528]. ExtraTrees artifact is large and has no demonstrated operational suitability. No candidate integrated.

Commands (project root):
```sh
backend/.venv/bin/python scripts/develop_spatial_landcover.py --packages qa-output/renewed-20261106T055211Z/research-packages --self-check
backend/.venv/bin/python scripts/develop_spatial_landcover.py --packages qa-output/renewed-20261106T055211Z/research-packages --output backend/validation/spatial-20261106T161616Z --previous backend/validation/weighting-20261106T1604Z --cache qa-output/completion-20261105T230416/independent-data
```
Both exit0. develop.log retains the sandbox CPU-count warning; execution used two threads. Research script has meaningful synthetic checks for constant fields,borders,invalid-pixel contamination,empty inputs and nonfinite inputs. Application source and dependencies unchanged.

Dataset: LandCoverNet v1.0, Radiant Earth Foundation, CC BY4.0,2018 annual consensus; dates/grid/asset hashes in manifest/results. Official documentation: https://data.source.coop/radiantearth/landcovernet/landcovernet_as/Documentation.pdf . No pretraining used. Production upstream membership unknown. Four groups cannot validate five production classes or individual roads/buildings. 2018-only splits do not establish temporal generalization.

Rollback: research files are isolated. Remove no prior data or weights. Compare README/RESUME changes with baseline copies if rollback requested; do not reset worktree. Next experiment tests learned spatial patterns using isolated PyTorch. Production SHA256 3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4.
