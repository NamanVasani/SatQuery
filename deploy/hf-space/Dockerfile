# SatQuery AI API for a free Hugging Face Docker Space (CPU basic).
# Build context: a copy of backend/ with this file and README.md at its root
# (see DEPLOY.md). No Ollama here: the rule-based planner is used.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    SATQUERY_HOST=0.0.0.0 SATQUERY_RELOAD=0 \
    SATQUERY_FORWARDED_ALLOW_IPS="*" \
    PLANNER=rules LOCAL_ONLY=false

WORKDIR /srv/backend
COPY requirements.txt constraints.txt ./
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.8.0 \
 && pip install -r requirements.txt huggingface_hub

COPY app ./app
COPY run.py ./
COPY models/*.json ./models/

# Trained ONNX weights live in a separate (public) Hugging Face model repo so
# they never enter Git. Set the MODEL_REPO Space variable, e.g. "user/satquery-models".
ARG MODEL_REPO=""
RUN if [ -n "$MODEL_REPO" ]; then \
      python -c "from huggingface_hub import snapshot_download as s; s('$MODEL_REPO', local_dir='models', allow_patterns=['*.onnx'])"; \
    fi

RUN useradd --create-home --uid 1000 satquery && chown -R satquery /srv/backend
USER satquery
EXPOSE 8004
CMD ["python", "run.py"]
