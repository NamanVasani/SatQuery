#!/bin/sh
# One command to put the latest SatQuery AI online (or roll back), as often as you like.
#
#   sh scripts/deploy_hf.sh                      # upload the latest main
#   sh scripts/deploy_hf.sh --ref 1a2b3c4        # roll back: upload an older commit
#   sh scripts/deploy_hf.sh --space you/SatQuery-AI
#   sh scripts/deploy_hf.sh --dry-run            # build the folder only, upload nothing
#
# What it does: fetches GitHub, builds the Space folder from a CLEAN copy of the
# chosen commit (your unsaved edits and local key files are never used), adds the
# trained models from backend/models, then makes the Space match that folder exactly
# (old files removed). Running it twice with the same commit changes nothing.
#
# Token: uses the one saved by `hf auth login` / `huggingface-cli login` if present,
# otherwise asks for it hidden. It is never printed and never written to this repo.
set -e
REF=main
SPACE="${HF_SPACE:-}"
DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --ref) REF="$2"; shift 2 ;;
    --space) SPACE="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    *) echo "Unknown option $1 (see the top of this file)" >&2; exit 2 ;;
  esac
done

MAIN="$(cd "$(git rev-parse --git-common-dir)/.." && pwd)"
cd "$MAIN"
echo "1/4 Getting the latest code from GitHub..."
git fetch -q origin
case "$REF" in main|master) COMMIT="$(git rev-parse "origin/$REF")" ;; *) COMMIT="$(git rev-parse "$REF^{commit}")" ;; esac
SHORT="$(git rev-parse --short "$COMMIT")"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/satquery-deploy.XXXXXX")"
cleanup() { git -C "$MAIN" worktree remove --force "$WORK/src" >/dev/null 2>&1 || true; rm -rf "$WORK"; }
trap cleanup EXIT INT TERM

echo "2/4 Building the Space folder from commit $SHORT (clean copy)..."
git worktree add -q --detach "$WORK/src" "$COMMIT"
(cd "$WORK/src" && sh scripts/build_hf_space.sh "$WORK/space" "$MAIN/backend/models")

if [ "$DRY" = 1 ]; then
  cp -R "$WORK/space" "$MAIN/../satquery-space-dry-run-$SHORT"
  echo "Dry run: folder kept at $MAIN/../satquery-space-dry-run-$SHORT (nothing uploaded)."
  exit 0
fi

echo "3/4 Preparing the uploader (first time takes a minute)..."
VENV="$HOME/Library/Caches/satquery-hf-venv"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/python" -m pip -q install -U "huggingface_hub>=0.34" >/dev/null

echo "4/4 Uploading to Hugging Face..."
SPACE="$SPACE" FOLDER="$WORK/space" COMMIT="$COMMIT" "$VENV/bin/python" - <<'PY'
import getpass, os, sys
import huggingface_hub as hub

token = hub.get_token() or getpass.getpass("Paste your Hugging Face WRITE token (hidden): ").strip()
try:
    user = hub.whoami(token=token)["name"]
except Exception:
    sys.exit("That token did not work. Make a Write token at https://huggingface.co/settings/tokens")
space = os.environ["SPACE"] or f"{user}/SatQuery-AI"
hub.create_repo(space, repo_type="space", space_sdk="docker", exist_ok=True, token=token)
info = hub.upload_folder(
    repo_id=space,
    repo_type="space",
    folder_path=os.environ["FOLDER"],
    token=token,
    delete_patterns="*",  # files that are no longer in the folder are removed from the Space
    commit_message=f"Deploy SatQuery AI {os.environ['COMMIT'][:7]}",
)
print(f"Done. Build log + app: https://huggingface.co/spaces/{space}")
print("The Space rebuilds by itself now (about 10-15 minutes).")
PY
