# Model cards

SatQuery-AI ships five small models, all exported to ONNX and run on CPU.
Every number below is copied from a frozen evaluation file in
`backend/validation/` (linked in each section). Each test set was scored once,
with no tuning on test data. Nothing here was re-estimated or rounded up.

| Model | Task | Test set | Main metric | Model | Baseline |
| --- | --- | --- | --- | --- | --- |
| Sentinel-2 U-Net | 4-class land cover | 48 held-out Dynamic World scenes, 2.12 M pixels | mean IoU | **58.0 %** | 24.2 % (previous production model) |
| RSVQA-LR VQA | Sentinel-2 RGB question answering | RSVQA-LR test, 10,004 questions | accuracy | **75.5 %** | 57.5 % (answer prior per question type) |
| VRSBench VQA | image question answering | VRSBench eval, 37,409 questions | exact match | **54.0 %** | 31.0 % (answer prior per question kind) |
| CDVQA change VQA | before/after change questions | CDVQA Test, 39,686 questions | accuracy | **68.9 %** | 50.8 % (answer prior per question type) |
| VRSBench captioning | one-sentence caption | VRSBench eval, 9,350 images | CIDEr / BLEU-4 | **0.208 / 0.103** | not computed (see below) |

The answer-prior baselines guess the most common *training* answer for each
question type without looking at the image. They are produced by
`scripts/answer_prior_baselines.py` and saved in
`backend/validation/answer-prior-baselines.json`.

---

## 1. Sentinel-2 land-cover U-Net

- **What it does:** labels every 10 m pixel as other land, artificial surface,
  woody vegetation or water.
- **Input:** six Sentinel-2 L2A bands (B02, B03, B04, B08, B11, B12) plus three
  band ratios and a clear-pixel mask. Clouds and shadows are masked out using
  the scene classification layer (SCL 4/5/6/7 only).
- **Architecture:** a small U-Net (16 to 96 channels, GroupNorm, about 120k
  parameters), trained from scratch. Code: `backend/app/satellite_model.py`.
- **Data:** Dynamic World expert labels (PANGAEA, doi:10.1594/PANGAEA.933475,
  CC-BY-4.0). The 11 Dynamic World classes were merged into 4. Flooded
  vegetation was left out because it is ambiguous.
- **Training:** 60 epochs, AdamW (lr 1e-3, weight decay 1e-4, cosine schedule),
  random 64x64 crops with flips and rotations, cross-entropy weighted by the
  square root of inverse class frequency. The checkpoint was chosen by
  validation mIoU. Script: `scripts/develop_dynamicworld.py`.
- **Test:** 48 scenes held out by geography (separate MGRS tiles, at least
  100 km from any training centre), 12 for each dominant class. Scored once.
  Source: [`dynamicworld-final-amended-20261114/results.json`](../backend/validation/dynamicworld-final-amended-20261114/results.json).

| Metric | U-Net | Previous production model | Always guess the majority class |
| --- | --- | --- | --- |
| Pixel accuracy | 74.4 % | 49.0 % | 41.0 % |
| Mean IoU | 58.0 % | 24.2 % | n/a |
| Balanced accuracy | 76.7 % | 40.3 % | 25.0 % |
| Macro F1 | 70.8 % | 35.7 % | n/a |

| Class | IoU | Precision | Recall | Pixels |
| --- | --- | --- | --- | --- |
| Water | 95.2 % | 96.2 % | 98.9 % | 466,944 |
| Other land | 54.6 % | 73.6 % | 68.0 % | 869,538 |
| Woody vegetation | 51.3 % | 69.6 % | 66.1 % | 704,738 |
| Artificial surface | 31.0 % | 34.9 % | 73.7 % | 80,135 |

**Known weaknesses:** built-up areas are over-predicted (precision 35 %).
The test set is class-stratified on purpose, so these numbers are not a
global map-accuracy estimate. Expert labels come from a single annotator.

## 2. RSVQA-LR visual question answering (Sentinel-2 RGB)

- **What it does:** answers presence, comparison, count-range and rural/urban
  questions about a low-resolution Sentinel-2 RGB image. Used by the
  scene-question panel.
- **Architecture:** frozen ImageNet ResNet-18 image features (512-d) plus a
  question embedding, classified by a small MLP over answer categories.
  Counts are predicted as the dataset authors' ranges (e.g. "between 0 and 10").
- **Data:** RSVQA-LR train split; checkpoint chosen on the validation split.
- **Test:** RSVQA-LR test, 10,004 questions on 100 images, scored once.
  Source: [`rsvqa-lr-final-v2/results.json`](../backend/validation/rsvqa-lr-final-v2/results.json).

| | Accuracy |
| --- | --- |
| **Model** | **75.5 %** |
| Answer prior per question type (no image) | 57.5 % |

Per type: presence 90.5 %, rural/urban 83.0 %, count range 69.5 %,
comparison 68.5 %. Scores are uncalibrated and count ranges are not measured
object counts.

## 3. VRSBench visual question answering

- **What it does:** answers short questions about an RGB aerial or satellite
  image ("What colour are the large vehicles?").
- **Architecture:** frozen ImageNet ResNet-18 image features (512-d) plus a
  bag-of-words question embedding feed a small MLP that picks one answer from a
  fixed answer list.
- **Data:** VRSBench official training split. Four training images that were
  byte-identical to evaluation images were removed before training.
  Script: `scripts/train_vrs_vqa.py`.
- **Test:** VRSBench official eval set, 37,409 questions, scored by lowercase
  exact match. Source: [`vrs-vqa-final-v1/results.json`](../backend/validation/vrs-vqa-final-v1/results.json).

| | Exact match |
| --- | --- |
| **Model** | **54.0 %** |
| Answer prior per question kind (no image) | 31.0 % |
| Always answer "yes" (no image) | 24.1 % |

The model does well on yes/no existence questions (87.7 %) and image-level
questions (89.5 %). It is weak on counting (39.2 %) and position (36.3 %).
Exact match undercounts correct paraphrases. The VRSBench authors' GPT-based
judge was not run, so these numbers cannot be compared with the paper.

## 4. CDVQA change-detection VQA

- **What it does:** answers questions about what changed between two images of
  the same place ("Did the water area increase?").
- **Architecture:** frozen image features for both dates plus a question
  embedding, classified by a small MLP. Script: `scripts/train_cdvqa_candidate.py`
  (60 epochs, AdamW lr 1e-3, batch 512, chosen by validation accuracy).
- **Data:** CDVQA (built on SECOND) official train split.
- **Test:** both official test sets, scored once. They share 968 image pairs,
  so they are reported separately. Source: [`cdvqa-final-v1/results.json`](../backend/validation/cdvqa-final-v1/results.json).

| | Test (39,686 q) | Test2 (31,036 q) |
| --- | --- | --- |
| **Model accuracy** | **68.9 %** | **64.1 %** |
| Answer prior per question type (no images) | 50.8 % | 45.6 % |

Weakest question types: "smallest change" (28.7 %) and "change ratio" (36.2 %).

## 5. VRSBench captioning

- **What it does:** writes one sentence describing an RGB image.
- **Architecture:** a GRU decoder (256 hidden units) over frozen image
  features. Greedy decoding, up to 96 tokens. Script: `scripts/train_vrs_caption.py`
  (25 epochs, AdamW lr 1e-3, batch 64, chosen by validation token loss).
- **Data:** VRSBench official training captions, with exact-duplicate
  evaluation images removed (this is v2; v1 was invalidated when four
  overlaps were found).
- **Test:** VRSBench eval captions, 9,350 images, scored with pycocoevalcap.
  Source: [`vrs-caption-final-v2-deduplicated/results.json`](../backend/validation/vrs-caption-final-v2-deduplicated/results.json).

| BLEU-1 | BLEU-4 | METEOR | ROUGE-L | CIDEr | Unique captions |
| --- | --- | --- | --- | --- | --- |
| 0.405 | 0.103 | 0.178 | 0.330 | 0.208 | 93.1 % |

**Baseline: not computed.** A fair captioning baseline (for example, the
caption of the nearest training image) needs the Java-based pycocoevalcap
toolchain and image retrieval. That was not run, so no baseline number is
claimed. These scores measure word overlap only, not whether object counts or
positions in the caption are correct.

---

## Reproducing

1. `python scripts/acquire_public_benchmarks.py` downloads the public datasets
   (large, not in Git).
2. The training and evaluation scripts named above write new
   `backend/validation/<run>/` folders.
3. `python scripts/answer_prior_baselines.py` recomputes the VQA baselines.

Model weights (`backend/models/*.onnx`) are not committed. Tests that need them
are skipped automatically when they are missing.
