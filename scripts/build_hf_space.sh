#!/bin/sh
# Builds a ready-to-upload Hugging Face Space folder for the demo.
#
#   sh scripts/build_hf_space.sh ../satquery-space
#
# Only Git-tracked files from the last commit are exported (git archive), so
# untracked key files such as backend/API_KEY.env or backend/.env can never
# be copied. Large evidence folders are left out to keep the upload small.
set -e
OUT="${1:?usage: sh scripts/build_hf_space.sh <output-folder>}"
ROOT="$(git rev-parse --show-toplevel)"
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
cp deploy/huggingface/Dockerfile "$OUT/Dockerfile"
cp deploy/huggingface/README.md "$OUT/README.md"
printf 'node_modules\ndist\n.wrangler\n' > "$OUT/.dockerignore"
# Final safety check: refuse to finish if anything that looks like a key slipped in.
if find "$OUT" -iname '*.env*' -o -iname '*key*' -o -iname '*.pem' | grep -q .; then
  echo "Refusing: a key-like file is in $OUT" >&2
  find "$OUT" -iname '*.env*' -o -iname '*key*' -o -iname '*.pem' >&2
  exit 1
fi
echo "Space folder ready: $OUT ($(du -sh "$OUT" | cut -f1))"
