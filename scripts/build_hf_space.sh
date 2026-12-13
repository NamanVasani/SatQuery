#!/bin/sh
# Builds a ready-to-upload Hugging Face Space folder from the current commit.
#
#   sh scripts/build_hf_space.sh <new-empty-output-folder> [models-folder]
#
# Code and data come only from Git-tracked files of the last commit (git archive),
# so untracked key files such as backend/.env, backend/API_KEY.env or
# backend/KEY.env.pages can never be copied. The trained model weights (.onnx) are
# not in Git, so they are copied from the models folder of your main checkout
# (or the folder given as the second argument). Normally you run
# scripts/deploy_hf.sh, which calls this for you.
set -e
OUT="${1:?usage: sh scripts/build_hf_space.sh <output-folder> [models-folder]}"
ROOT="$(git rev-parse --show-toplevel)"
# The main checkout (also right when this runs inside a git worktree).
MAIN="$(cd "$(git rev-parse --git-common-dir)/.." && pwd)"
MODELS="${2:-$MAIN/backend/models}"
if [ -e "$OUT" ] && [ -n "$(ls -A "$OUT" 2>/dev/null)" ]; then
  echo "Output folder $OUT is not empty; pick a new folder." >&2
  exit 1
fi
mkdir -p "$OUT"
cd "$ROOT"
git archive --format=tar HEAD \
  app components hooks lib public \
  package.json package-lock.json tsconfig.json next.config.ts vite.config.ts components.json .openai \
  backend/app backend/demo backend/models backend/requirements.txt backend/constraints.txt \
  deploy/huggingface \
  | tar -x -C "$OUT"

# The 9 trained models (weights + their settings files). All must be present.
REQUIRED="caption-initial.onnx caption-step.onnx caption.json change-vqa.onnx change-vqa.json
landcover.onnx satellite-unet.onnx satellite-unet.json vqa-encoder.onnx vqa-head.onnx vqa.json
vrs-vqa.onnx vrs-vqa.json crop_type/model.joblib crop_type/model_card.json
flood_risk/grid.npz flood_risk/model.json landcover_s2/model.txt landcover_s2/model_card.json"
for f in $REQUIRED; do
  if [ ! -f "$MODELS/$f" ]; then
    echo "Missing trained model file: $MODELS/$f" >&2
    exit 1
  fi
done
# Copy only model file types (never anything else that might sit in that folder).
(cd "$MODELS" && find . -type f \( -name '*.onnx' -o -name '*.json' -o -name '*.joblib' \
   -o -name '*.txt' -o -name '*.npz' \) -print) | while read -r f; do
  mkdir -p "$OUT/backend/models/$(dirname "$f")"
  cp "$MODELS/$f" "$OUT/backend/models/$f"
done

cp deploy/huggingface/Dockerfile "$OUT/Dockerfile"
cp deploy/huggingface/README.md "$OUT/README.md"
printf 'node_modules\ndist\n.wrangler\n' > "$OUT/.dockerignore"
# Final safety check: refuse to finish if anything that looks like a key slipped in.
# (Source files that only talk about keys, like key_store.py, are allowed.)
risky() {
  find "$OUT" -type f \( -iname '*.env*' -o -iname '*.pem' -o -iname '*.p12' -o -iname '*.sqlite*' \
    -o \( \( -iname '*key*' -o -iname '*secret*' -o -iname '*token*' -o -iname '*credential*' \) \
           ! -name '*.py' ! -name '*.ts' ! -name '*.tsx' \) \)
}
if risky | grep -q .; then
  echo "Refusing: a key-like file is in $OUT" >&2
  risky >&2
  rm -rf "$OUT"
  exit 1
fi
echo "Space folder ready: $OUT ($(du -sh "$OUT" | cut -f1))"
