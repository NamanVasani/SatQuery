# SatQuery AI

Ask questions about real satellite imagery of any place on Earth and get answers backed by evidence.

SatQuery AI fetches live **Sentinel-2** (optical) and **Sentinel-1** (radar) data from the European Copernicus programme. It measures vegetation, water and built-up surfaces, compares years, and runs local AI models. Every answer shows the images, the numbers and the exact satellite sources it came from.

## What you can do

| Module | What it does |
|---|---|
| **Home** | Spin the globe, then pick a country → state (India) or city. Or draw your own area on the map. |
| **AI Query** | Ask in plain English, for example "Has vegetation decreased in Ahmedabad since 2019?". A local AI picks and runs the right tool. |
| **Optical Analysis** | Measure vegetation (NDVI), water (NDWI) or built-up surfaces (NDBI) from Sentinel-2. |
| **Historical Change** | Compare two years side by side. Shows gain and loss in km². |
| **SAR Radar** | Sentinel-1 radar, which sees through clouds and at night. Useful for water and built-up signals. Can be paired with optical data. |
| **DL Land Cover** | A deep-learning model that maps water, trees, built-up and other land. |
| **GeoTIFF Uploads** | Analyse your own image: ask questions, get a caption, compare two images. |
| **Reports & Evidence** | Every run is saved automatically in your browser. Reopen it, download it as JSON, or delete it. |

## Quick start

You need **Node 22.13+**, **Python 3.11**, and a free [Copernicus Data Space](https://dataspace.copernicus.eu/) account.

```sh
# 1. Frontend (terminal 1)
npm ci
npm run dev                      # http://localhost:3000

# 2. Backend (terminal 2)
cd backend
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env             # add CDSE_CLIENT_ID and CDSE_CLIENT_SECRET
.venv/bin/python run.py          # http://127.0.0.1:8004
```

Optional extras:

- **AI Query planner:** install [Ollama](https://ollama.com/) and run `ollama pull llama3.2:3b`.
- **Land-cover weights:** `backend/.venv/bin/python scripts/setup_landcover.py`.

Ports are fixed: frontend **3000**, API **8004**, Ollama **11434**. The API listens only on your own computer.

## Good to know

- **Area size:** one analysis covers at most **2° × 2° (~220 km)**. That limit comes from satellite processing. Small countries and states are analysed in full. For large ones (like India), pick a state or city, or draw an area.
- **Dates:** a search window can be at most 366 days. Longer ranges automatically use the most recent 366 days, and the app tells you.
- **Clouds:** the *Maximum cloud cover* slider filters out cloudy photos. Remaining clouds are masked, and gaps are filled from nearby dates.
- **AI models are estimates.** Measured indices (NDVI, NDWI, NDBI, radar dB) come straight from satellite pixels. Model outputs (land cover, image Q&A, captions) can be wrong, and counting answers are unreliable. Accuracy figures are in the technical notes.
- **History stays in your browser.** It survives refreshes but is not synced anywhere. Download a report to share it.

## Project layout

```
app/          pages (one folder per module)
components/   UI components; satquery-provider.tsx holds app state
lib/          geography, area descriptions, saved history
backend/app/  FastAPI service: Copernicus access, analysis, models
backend/tests/  automated tests (cd backend && .venv/bin/python -m pytest -q)
scripts/      dataset download, training, evaluation and QA tools
docs/         technical notes, accuracy evidence and limitations
```

## More detail

See [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md) for model accuracy, validation evidence, map data sources, licences and every known limitation.

Data: Copernicus Sentinel data (ESA). Maps: © OpenStreetMap contributors (ODbL). Globe: NASA Blue Marble. Boundaries: Natural Earth.
