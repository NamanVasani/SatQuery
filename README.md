# SatQuery AI

An evidence-first remote-sensing assistant MVP. The React interface lets a user select an area and observation window; the FastAPI service searches the public CDSE STAC catalogue for low-cloud Sentinel-2 L2A scenes, then requests only that AOI from the authenticated Sentinel Hub Process API.

## Run locally

Frontend: `npm run dev`

Backend:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# add CDSE_CLIENT_ID and CDSE_CLIENT_SECRET
uvicorn app.main:app --reload --port 8000
```

Interactive API documentation is available at `http://localhost:8000/docs`.

The current evidence result in the interface is an explicit product-demo state. The live backend retrieval path is implemented; specialist segmentation/VLM models are the next integration boundary.
