# Deploying a free public demo

Nothing here costs money. Nothing has been deployed yet; these are the steps.

The demo is split in two:

| Part | Free host | Why |
| --- | --- | --- |
| Frontend (vinext / React) | Cloudflare Workers, free plan | `npm run build` already produces a Worker in `dist/server/` |
| API (FastAPI + ONNX) | Hugging Face Docker Space, free CPU | 16 GB RAM, enough for the CPU models |

A public demo can't use Ollama, so the API runs with `PLANNER=rules`. The
rule-based planner already validates every question before any LLM is asked,
so it supports the same questions with no LLM involved.

## What works without any keys

- Rule-based question planning (`/api/analysis/plan`)
- GeoTIFF uploads: land cover, captioning, VQA, change and optical/SAR fusion
  (these need the ONNX weights, see step 2)
- Globe, place search and street maps (public OpenStreetMap tiles)

Live Sentinel-2 / Sentinel-1 queries also need a **free** Copernicus Data
Space account (`CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`). Mapping history needs
a free HeiGIT key (`OHSOME_API_KEY`). Without them those pages show a clear
"not configured" message and everything else keeps working.

## 1. Publish the model weights (one time)

The `.onnx` files are not in Git. Create a free Hugging Face **model** repo
(for example `<you>/satquery-models`) and upload `backend/models/*.onnx` to it:

```bash
pip install huggingface_hub
huggingface-cli login
huggingface-cli upload <you>/satquery-models backend/models --include "*.onnx"
```

Check the licence of each base model before making the repo public
(see `docs/MODEL_CARD.md` and `docs/TECHNICAL_NOTES.md`).

## 2. API on a Hugging Face Space

1. Create a new Space: SDK **Docker**, hardware **CPU basic (free)**.
2. Copy the backend into the Space repo, with the Space files at its root:

   ```bash
   git clone https://huggingface.co/spaces/<you>/satquery-api space
   cp -r backend/app backend/run.py backend/requirements.txt backend/constraints.txt space/
   mkdir -p space/models && cp backend/models/*.json space/models/
   cp deploy/hf-space/Dockerfile deploy/hf-space/README.md space/
   ```

3. In the Space **Settings**:
   - Variables: `MODEL_REPO=<you>/satquery-models` (used at build time),
     `ALLOWED_HOSTS=<you>-satquery-api.hf.space`,
     `CORS_ORIGINS=https://<your-worker>.workers.dev`
   - Secrets (optional): `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET`, `OHSOME_API_KEY`
4. Push. The API is at `https://<you>-satquery-api.hf.space`
   (check `/health`).

The Space image already sets `PLANNER=rules`, `LOCAL_ONLY=false` and
`SATQUERY_FORWARDED_ALLOW_IPS=*`, so per-client rate limits use the real
client address behind the proxy.

## 3. Frontend on Cloudflare Workers

```bash
npm ci
NEXT_PUBLIC_API_URL=https://<you>-satquery-api.hf.space npm run build
npx wrangler login
npx wrangler deploy --config dist/server/wrangler.json
```

Then put the resulting `https://<name>.workers.dev` URL into the Space's
`CORS_ORIGINS` and restart the Space.

## Settings reference (API)

| Variable | Default | Public demo |
| --- | --- | --- |
| `PLANNER` | `ollama` | `rules` (or `auto` = Ollama with rules fallback) |
| `LOCAL_ONLY` | `true` | `false` |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1,testserver` | your Space host |
| `CORS_ORIGINS` | `http://localhost:3000,...` | your frontend URL |
| `SATQUERY_FORWARDED_ALLOW_IPS` | `127.0.0.1` | `*` behind a proxy |

## Limits of the free demo

- Free Spaces sleep after inactivity; the first request after that takes
  about a minute.
- The in-memory rate limiter is per process. That is fine for one free
  container, but a multi-instance deployment would need a shared store.
- Uploaded files are processed in memory and never stored.
