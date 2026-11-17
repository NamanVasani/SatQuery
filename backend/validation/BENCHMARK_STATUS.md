# Public benchmark status

## RSVQA-LR: evaluated, trained candidate qualified

The initial constrained baseline below is preserved. A subsequent feature-fusion VQA specialist was trained using only the official train split and selected on validation. The raw-count v1 failed qualification and was retained. V2 corrected count categories to the authors' published `range_numbers=True` encoding (https://github.com/syvlo/RSVQA/blob/main/VQA_model/VocabEncoder.py); no gates were lowered. Validation accuracy: 77.62%; shuffled-image ablation: 73.88%, a 3.74 percentage-point drop. This is an image-dependence diagnostic, not a calibration guarantee.

The once-frozen V2 final evaluation scored **75.46% over 10,004 questions and 100 images**, with presence 90.49%, rural/urban 83%, count-category 69.53% and comparison 68.54%. It passed predeclared 70% overall/50% per-type gates. Every prediction was saved before reference answers were loaded. Earlier baseline exposure is disclosed; no model selection, fitting or threshold adjustment used final answers. Evidence: `rsvqa-candidate-v2/`, `public-rsvqa-lr/trained-v2-final/`.

The specialist is deployed through hash-verified ONNX artifacts. It returns learned categories with explicitly uncalibrated scores and warns that count categories are not physical object measurements. Qualification is limited to this benchmark; it does not establish cross-sensor or private-set accuracy.

### Preserved initial constrained baseline

Publisher: https://zenodo.org/records/6344334 (linked by https://rsvqa.sylvainlobry.com/).

`scripts/acquire_rsvqa.py` downloaded the original image archive and official test questions, image metadata and answers; all four publisher MD5 checksums passed. The full active test split contains 100 images and 10,004 questions. `scripts/evaluate_rsvqa.py` froze model/parser hashes and every prediction before opening reference answers. No fitting or threshold selection used test labels.

Frozen baseline results: **0% verbatim exact-match**, 3,025 abstentions. This evaluates the existing RGB model plus constrained class-fraction answer pipeline, not the multispectral model's classification accuracy. Fraction descriptions do not implement the benchmark's presence, rural/urban, comparison and count answer formats. Returning correct-looking yes/no/count guesses would not fix the missing VQA capability.

Evidence: `public-rsvqa-lr/frozen-baseline/protocol.json`, `predictions.json`, `results.json`, plus matching parser/RGB-pipeline snapshots. These results must remain a failed baseline. A future VQA candidate needs training/selection on separate training/validation splits; do not tune it on these test answers or claim this test is still unopened.

## VRSBench: caption candidate evaluated; experimental

Authors: https://github.com/lx709/VRSBench; release: https://huggingface.co/datasets/xiang709/VRSBench.

Acquired the author release at revision `6cee2968fd752a6d51c6cb2d18dded2bc0baa218`. Training/evaluation archives and annotation files passed publisher LFS SHA256 or Git blob integrity checks; manifests are in `public-benchmarks/vrsbench/`. A frozen shared image encoder and image-conditioned GRU caption decoder were trained using official training captions, with source-parent internal development separation. VQA answers were excluded from caption training.

Input-integrity audit found **four byte-identical images across the published training/evaluation archives**, despite disjoint names/source-parent IDs. V1 results were invalidated and preserved. V2 removes the four training copies by input hash, keeps architecture, seed, hyperparameters and gates unchanged, and retrains. Final reference captions were not used for fitting/selection; prior V1 exposure is disclosed, so the final set is not claimed globally unopened. Encoded hashes do not rule out perceptual/geographic similarity.

Deduplicated V2 development: BLEU-4 0.10014, CIDEr 0.18262; shuffled-image CIDEr 0.05405. Full frozen **9,350-image** evaluation: **BLEU-4 0.10329, ROUGE-L 0.33039, CIDEr 0.20777, METEOR 0.17753**. Caption uniqueness 93.12%. These pass predeclared development gates, not a claim of state-of-the-art or factual reliability. Metrics use pycocoevalcap 1.2/PTB and task-local hash-verified Java 11; BLEU/ROUGE/METEOR are fractions, CIDEr raw units. Predictions were saved before references were read in each evaluation. Evidence: `vrs-caption-v2-deduplicated/`, `vrs-caption-final-v2-deduplicated/` and input `split-audit.json`/`training-exclusions.json`.

Checkpoint `b4165d43cfcbcf98b67a8f33787c1137545024dae3c00807eba69733bad64104` is deployed through hash-pinned ONNX graphs with seeded logit/argmax parity. Captions are labelled hypotheses, distinct from measured class values/provenance. A deployment guard suppresses sentences asserting acquisition source/date; if none remain, it abstains locally and preserves class measurements. The published automatic scores describe the frozen raw decoder, not this filtered display policy. Live Sentinel-2 transfer accuracy is unverified. Existing broad-class grounding is not object-level referring-expression grounding; that VRSBench task was not evaluated because captioning is the implemented alternative.

The authors also describe GPT-based caption/VQA judging. No cloud judging credentials or authorization to export local imagery/questions is configured. Local lexical metrics must be labelled separately from that judging protocol.

## VRSBench VQA: frozen local exact-match evaluation

The mentor-published brief names both VRSBench and RSVQA VQA; the earlier remaining-task list missed the VRSBench VQA gap. Trained a separate aerial question head using only 76,751 official train VQA records and 9,045 source-parent development records. The same four exact evaluation-input copies were excluded. Caption/referring records and final VQA answer values were not used for fitting, vocabulary, answer classes or checkpoint selection. The original RSVQA-LR profile and RGB classifier remain unchanged/default.

Development exact match **53.85%**, shuffled image **41.44%** (12.42pp dependence diagnostic); predeclared engineering gates were 50% overall, 20% minimum question kind and 2pp image-shuffle drop, not organizer thresholds. Hash-verified ONNX head parity error <=2.39e-6. Frozen final **54.0244% / 37,409 questions**; count 39.24%, position 36.27%, existence 87.67%. These weak categories remain experimental and require checking. Checkpoint `a079dff8de8732a5ad0a5ac79ae312b6c8ab5dfc11b39e199d9f734f5e6a6f5d`. Evidence: `vrs-vqa-candidate-v1/`, `vrs-vqa-final-v1/`.

The final JSON embeds answers beside questions. Input preparation extracts only question fields; inference receives no reference field. Every prediction is frozen before reference values are used for scoring. Prior schema inspection and shared caption-input exposure are disclosed; this is not claimed globally unseen. Exact match uses lowercase/trim only, not the authors' semantic GPT judge. No cloud calls or final-answer-based tuning were performed. An explicit experimental aerial specialist selector is available on uploads; counts/colours/positions remain learned predictions, not verified physical measurements. Integrity/inference failures preserve valid class output. Scene questions accept non-georeferenced 8-bit RGB TIFFs with explicit pixel-only/no-location warnings; ordinary geographic analysis and aligned-pair endpoints retain their original CRS requirements. Nine real specialist browser journeys pass (`qa-output/live-specialists-vrs-vqa/`); eight concurrent aerial requests pass at p95 0.82s and peak RSS 642.75 MiB. Full backend: 284 passed; frontend lint, TypeScript, production build and responsive Chromium regressions pass.

## CDVQA: paired specialist evaluated; experimental

Authors' repository: https://github.com/YZHJessica/CDVQA, revision `cc5893123dd32326de38745b65d2ffe45055937b`. All 12 split files passed Git blob checks. The primary paper identifies SECOND imagery; downloaded from the [SECOND authors](https://captain-whu.github.io/SCD/), verified archive CRC, and recorded observed SHA256 `9b74defdb1623bf89d3a422e50f1ce1637aa4186ea1fff653ad316fb92090b65`. No publisher checksum exists for that archive; observed hash is not described as publisher verification.

Mapped all 2,968 distinct image pairs. Input-hash audit found zero identical encoded images/pairs across Train/Val/Test (`public-benchmarks/cdvqa/split-audit.json`). Training-only directional checks establish im1-before/im2-after (941 checks across 100 pairs, 100% agreement). Annotation resolution metadata conflicts with the paper and is not used for area or geographic claims. Six classes/19 answer categories retained. Train/validation are separate; Test and Test2 share the same 968 images and must not be treated as independent image cohorts.

Frozen shared-image-feature/question specialist selected on validation: **69.56%**, shuffled 65.32%. Predeclared gates: 60% overall, 45% macro-type, 20% minimum type, development image-shuffle drop >=2 percentage points. Both final cohorts were predicted/frozen before either answer file was read. **Test: 68.87% / 39,686 questions**, macro-type 59.73%; **Test2: 64.11% / 31,036 questions**, macro-type 59.97%. Smallest-change accuracy is only 28.72/29.65%; change-ratio 36.16/36.00%. Passing these engineering gates does not make low-scoring categories scientifically reliable. Retain experimental warnings and independent checking. Evidence: `cdvqa-candidate-v1/`, `cdvqa-final-v1/`, `public-benchmarks/cdvqa/` manifests, temporal order and inventory.

Checkpoint `14a98213e8c24cd62d0f7b500abbc2877fc079bc6b29e3523a955ea1e0cb8fa3` is hash-pinned with ONNX parity and available as optional uploaded-pair Q&A. Exact CRS/grid/common-mask checks and the original RGB measurements remain mandatory. Identical sampled images skip learned semantic-change claims. Acquisition chronology is user-supplied; RGB differences are not change ground truth. Runtime failures preserve measured differences and original RGB uploads.

## ISRO/SAC and official SIH scope

The institutional SIH portal returns 403. A mentor-published brief at `aminurhossain/SatQuery-AI`, revision `3ee77f9601990a27d6f88ff3be2ed3628cb3f60d`, now provides clearer scope; the author's listed SAC affiliation matches an official SAC contact directory. This is corroboration, not institutional authentication of the account/document. See `SIH26167-source-review.md`.

The brief says private Cartosat-2S/RISAT reference annotations remain hidden from teams. Obtain authorized input/submission instructions and organizer-run scores, not hidden labels. Current catalogue optical/SAR evidence uses Sentinel-2/Sentinel-1; a generic calibrated-input upload adapter and frozen local export now pass fixture and real public Sentinel checks (`UPLOADED_OPTICAL_SAR.md`). Actual Cartosat/RISAT raw-DN calibration, band/polarization compatibility, required semantic extraction and official submission format remain unverified without the authorized specification/package. No private score is claimed.

The published copy does not explicitly mandate a specific cloud service. Author semantic judging remains unrun, and local exact match is not equivalent. Resolve the required scoring protocol first; use credentials/approved transfer only if cloud judging is actually required. Missing protocol/private evaluation prevents check 20 from passing.
