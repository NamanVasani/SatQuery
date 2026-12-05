# SatQuery AI

Ask a plain-English question about any place on Earth ("Has vegetation
decreased in Ahmedabad since 2019?") and get an answer measured from real
Sentinel-2 and Sentinel-1 satellite data, with the images, numbers and exact
source scenes shown next to it.

## The problem

Free satellite data is everywhere, but using it still means knowing which
bands to request, how to mask clouds, which index answers which question, and
how far to trust a model. SatQuery AI handles those steps and shows its
working. Measurements come straight from pixels. Model guesses are labelled
as guesses. Every answer carries scene IDs, dates and file hashes.

## Demo

![SatQuery AI demo: globe, place search, land-cover segmentation and scene Q&A on real Sentinel-2 data](docs/media/satquery-demo.gif)

48 seconds of the real app ([MP4](docs/media/satquery-demo.mp4)): pick a
place, upload a Sentinel-2 chip, get a land-cover map, a caption and a VQA
answer, then reopen the saved report. All outputs are unedited model output.
The scenes are real Copernicus chips cached during evaluation, converted to RGB
with `scripts/sentinel_chip_to_rgb.py`. In the first scene the aerial land-cover
model labels dark desert as water: a real weakness, left in on purpose.

## Architecture

```mermaid
flowchart LR
    U[User] --> FE[React frontend<br/>vinext, shadcn, Leaflet, d3 globe]
    FE -->|JSON| API[FastAPI backend]
    API --> PL{Planner}
    PL -->|default| LLM[Ollama, local LLM]
    PL -->|no LLM / invalid LLM output| RB[Rule-based plan]
    API --> CDSE[Copernicus STAC + Process API<br/>Sentinel-2 L2A, Sentinel-1 GRD]
    API --> IDX[NDVI / NDWI / NDBI / radar dB]
    API --> ML[ONNX models on CPU<br/>U-Net, VQA, captions, change QA]
    API -->|images, numbers, provenance| FE
    FE --> DB[(IndexedDB<br/>saved reports)]
```

1. The planner turns the question into a tool call. Before any LLM sees the
   question, a deterministic check decides whether it is answerable at all (no
   forecasts, object counts or water-quality claims). The LLM only fills in
   details, and if it returns an unknown tool or broken JSON, the rule-based
   plan is used instead.
2. The backend finds matching scenes, requests only the bands it needs, masks
   clouds with the scene classification layer and fills gaps from nearby dates.
3. Indices are computed from reflectance, and the models run locally through
   ONNX Runtime.
4. The frontend shows the evidence and saves each run in the browser.

## Model results

All scores are from held-out test sets, each scored once with no tuning on
test data. Baselines guess the most common training answer without looking at
the image. Details, data and training recipes are in
[docs/MODEL_CARD.md](docs/MODEL_CARD.md).

| Model | Test set | Score | Baseline |
| --- | --- | --- | --- |
| Sentinel-2 land-cover U-Net (4 classes) | 48 geographic holdout scenes | 58.0 % mIoU, 74.4 % pixel acc. | 24.2 % mIoU (previous model) |
| RSVQA-LR VQA | 10,004 questions | 75.5 % | 57.5 % |
| CDVQA change VQA | 39,686 questions | 68.9 % | 50.8 % |
| VRSBench VQA | 37,409 questions | 54.0 % exact match | 31.0 % |
| VRSBench captioning | 9,350 images | CIDEr 0.208, BLEU-4 0.103 | not computed |

## Limitations

- **Models are estimates.** Counting and position questions are the weakest
  (36-39 %). Built-up land is over-predicted by the U-Net (35 % precision).
- **The RGB upload model was trained on 25-50 cm aerial photos**, not 10 m
  Sentinel-2, and the app says so in its answers.
- **Live satellite data needs a free Copernicus account.** Without one, the
  upload, model and planner features still work.
- **One analysis covers at most 2° x 2° (about 220 km)** and a 366-day window.
- **History is stored only in your browser.** Download a report to share it.

## Run it locally

You need Node 22.13+, Python 3.11 and (for live data) a free
[Copernicus Data Space](https://dataspace.copernicus.eu/) account.

```sh
# Frontend: http://localhost:3000
npm ci && npm run dev

# API: http://127.0.0.1:8004
cd backend
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # add your Copernicus client ID and secret
.venv/bin/python run.py
```

No Ollama? Set `PLANNER=rules` in `backend/.env`. With Ollama, run
`ollama pull llama3.2:3b` (or set `LLM_MODEL`). `docker compose up --build`
runs both services on 127.0.0.1. Trained weights (`backend/models/*.onnx`)
are not in Git, and tests that need them skip automatically.

Tests: `cd backend && .venv/bin/python -m pytest -q`, then `npm run lint`,
`npx tsc --noEmit` and `npm run build`. CI runs all of them on every push.

A free public demo setup (Hugging Face Space plus Cloudflare Workers) is
described in [DEPLOY.md](DEPLOY.md).

## Tech stack

- **Frontend:** React 19, vinext (Next.js-style on Vite), shadcn/ui, Tailwind,
  Leaflet, d3-geo globe, Recharts
- **Backend:** Python 3.11, FastAPI, rasterio, NumPy, httpx, Pydantic
- **ML:** PyTorch for training, ONNX Runtime for CPU inference, Ollama for
  local LLM planning
- **Data:** Copernicus Sentinel-2 L2A and Sentinel-1 GRD, Dynamic World,
  RSVQA-LR, VRSBench, CDVQA, OpenStreetMap, Natural Earth, NASA Blue Marble
- **Quality:** pytest (330 tests with weights installed), oxlint, TypeScript,
  GitHub Actions

More depth: [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md).

Data: Copernicus Sentinel data (ESA). Maps: © OpenStreetMap contributors
(ODbL). Globe: NASA Blue Marble. Boundaries: Natural Earth.
