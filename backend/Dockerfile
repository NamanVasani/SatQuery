# SatQuery AI API. Model weights and credentials are mounted, never baked in.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SATQUERY_HOST=0.0.0.0 \
    SATQUERY_RELOAD=0

WORKDIR /srv/backend
# rasterio 1.4.3 ships no prebuilt ARM64 Linux wheel (e.g. Docker on Apple
# Silicon), so build it against Debian's GDAL there. x86-64 uses the wheel.
RUN if [ "$(dpkg --print-architecture)" = "arm64" ]; then \
      apt-get update && apt-get install -y --no-install-recommends build-essential libgdal-dev gdal-bin \
      && rm -rf /var/lib/apt/lists/*; fi
COPY requirements.txt constraints.txt ./
# CPU-only PyTorch first (much smaller than the CUDA build), then the rest
# from PyPI so geospatial packages resolve to their prebuilt wheels.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.8.0 \
 && pip install -r requirements.txt

COPY app ./app
COPY run.py ./
COPY demo ./demo
COPY models/*.json ./models/

RUN useradd --create-home satquery && chown -R satquery /srv/backend
USER satquery
EXPOSE 8004
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8004/health')"
CMD ["python", "run.py"]
