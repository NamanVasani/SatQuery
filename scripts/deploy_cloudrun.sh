#!/bin/sh
# One command to put SatQuery AI online on Google Cloud Run (or roll back).
# Safe to run as often as you like.
#
#   sh scripts/deploy_cloudrun.sh                   # deploy the latest main
#   sh scripts/deploy_cloudrun.sh --ref 1a2b3c4     # roll back: deploy an older commit
#   sh scripts/deploy_cloudrun.sh --dry-run         # build the folder + show the plan, change nothing online
#   sh scripts/deploy_cloudrun.sh --reset-secrets   # type the secrets again (e.g. new database password)
#   sh scripts/deploy_cloudrun.sh --project my-id   # another project (default: satquery-261214-nv)
#   sh scripts/deploy_cloudrun.sh --memory 3Gi      # less memory (default 4Gi)
#
# Before the first run: `gcloud auth login` and `gcloud config set project <id>`
# (see docs/DEPLOY_CLOUDRUN.md). The first run also switches on the needed Google
# services, makes the image store and asks each secret ONCE (hidden). Secrets go
# straight into Google Secret Manager as one secret ("satquery-env"); they are
# never printed and never written into this repo.
#
# The image is built by Google Cloud Build (on Google's x86 machines), not on this
# Mac: the Mac is ARM, Colima here has no buildx, and emulated x86 builds are slow
# and flaky. Cloud Build only uploads the ~120 MB source folder instead of pushing
# a big image over home internet. A commit that was already built is not rebuilt.
set -e
REF=main
DRY=0
RESET=0
PROJECT=""
REGION="${SATQUERY_REGION:-asia-south1}"
SERVICE=satquery
REPO=satquery
SECRET=satquery-env
KEEP_IMAGES=2
# 4 GiB: a whole-country night-lights run peaks at ~1.6 GB in the API alone (measured);
# with 2 GiB it was killed. Lower with --memory 3Gi if you never use that page.
MEMORY=4Gi
while [ $# -gt 0 ]; do
  case "$1" in
    --ref) REF="$2"; shift 2 ;;
    --project) PROJECT="$2"; shift 2 ;;
    --region) REGION="$2"; shift 2 ;;
    --memory) MEMORY="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --reset-secrets) RESET=1; shift ;;
    *) echo "Unknown option $1 (see the top of this file)" >&2; exit 2 ;;
  esac
done

say() { printf '\n== %s\n' "$*"; }
die() { printf '\nSTOP: %s\n' "$*" >&2; exit 1; }

MAIN="$(cd "$(git rev-parse --git-common-dir)/.." && pwd)"
cd "$MAIN"

# ---- 1. Code -------------------------------------------------------------
say "1/6 Getting the latest code from GitHub..."
git fetch -q origin
case "$REF" in main|master) COMMIT="$(git rev-parse "origin/$REF")" ;; *) COMMIT="$(git rev-parse "$REF^{commit}")" ;; esac
SHORT="$(git rev-parse --short=7 "$COMMIT")"
TOOLS="$(git rev-parse "${SATQUERY_TOOLS_REF:-origin/main}")"   # deploy files always come from the latest main

WORK="$(mktemp -d "${TMPDIR:-/tmp}/satquery-cloudrun.XXXXXX")"
cleanup() {
  git -C "$MAIN" worktree remove --force "$WORK/src" >/dev/null 2>&1 || true
  git -C "$MAIN" worktree remove --force "$WORK/tools" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT INT TERM

say "2/6 Building the image folder from commit $SHORT (clean copy, your local edits and key files are never used)..."
git worktree add -q --detach "$WORK/src" "$COMMIT"
git worktree add -q --detach "$WORK/tools" "$TOOLS"
[ -f "$WORK/src/scripts/build_hf_space.sh" ] || die "commit $SHORT is too old (no scripts/build_hf_space.sh)."
(cd "$WORK/src" && sh scripts/build_hf_space.sh "$WORK/ctx" "$MAIN/backend/models" >/dev/null)
# Cloud Run image recipe + start files from the latest main (works for rollbacks too).
mkdir -p "$WORK/ctx/deploy/huggingface" "$WORK/ctx/deploy/cloudrun"
cp "$WORK/tools/deploy/cloudrun/Dockerfile" "$WORK/ctx/Dockerfile"
cp "$WORK/tools/deploy/huggingface/start.sh" "$WORK/tools/deploy/huggingface/nginx.conf" "$WORK/ctx/deploy/huggingface/"
rm -f "$WORK/ctx/README.md"
# What Cloud Build uploads: everything in the folder except build output.
printf 'node_modules\ndist\n.wrangler\n' > "$WORK/ctx/.gcloudignore"
echo "   folder ready ($(du -sh "$WORK/ctx" | cut -f1))"

# ---- 2. Google account + project ------------------------------------------
command -v gcloud >/dev/null 2>&1 || die "gcloud is not installed. Run: brew install --cask gcloud-cli"
ACCOUNT="$(gcloud auth list --filter=status:ACTIVE --format='value(account)' 2>/dev/null | head -1)"
[ -n "$PROJECT" ] || PROJECT="${SATQUERY_PROJECT:-satquery-261214-nv}"
IMAGE="$REGION-docker.pkg.dev/$PROJECT/$REPO/app"

if [ "$DRY" = 1 ]; then
  KEEP="$MAIN/../satquery-cloudrun-dry-run-$SHORT"
  rm -rf "$KEEP" && cp -R "$WORK/ctx" "$KEEP"
  say "Dry run: nothing was changed online."
  echo "   Build folder kept at: $KEEP"
  echo "   Google account: ${ACCOUNT:-<not signed in>}   project: ${PROJECT:-<not set>}   region: $REGION"
  echo "   Would build + deploy image: $IMAGE:$SHORT  ->  Cloud Run service '$SERVICE'"
  exit 0
fi
[ -n "$ACCOUNT" ] || die "not signed in to Google Cloud. Run: gcloud auth login"
[ -n "$PROJECT" ] || die "no project chosen. Run: gcloud config set project <your-project-id>"
NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')" \
  || die "project '$PROJECT' not found for $ACCOUNT."
BILLING="$(gcloud billing projects describe "$PROJECT" --format='value(billingEnabled)' 2>/dev/null || true)"
[ "$BILLING" = "False" ] && die "billing is not linked to '$PROJECT' (Part A of docs/DEPLOY_CLOUDRUN.md)."
RUNTIME_SA="$NUMBER-compute@developer.gserviceaccount.com"

say "3/6 Google services, image store and secrets (quick when already done)..."
gcloud services enable run.googleapis.com artifactregistry.googleapis.com \
  cloudbuild.googleapis.com secretmanager.googleapis.com --project "$PROJECT" --quiet
if ! gcloud artifacts repositories describe "$REPO" --location "$REGION" --project "$PROJECT" >/dev/null 2>&1; then
  gcloud artifacts repositories create "$REPO" --repository-format docker --location "$REGION" \
    --description "SatQuery AI images" --project "$PROJECT" --quiet
fi

# Secrets: ONE Secret Manager secret holding KEY='value' lines (1 active version,
# well inside the free 6). Asked only when missing or with --reset-secrets.
ask() {  # ask NAME "explanation" -> hidden input, appended to the secret file
  printf '%s\n   %s\n   (hidden, press Enter when done): ' "$1" "$2" >&2
  stty -echo 2>/dev/null || true
  IFS= read -r value || true
  stty echo 2>/dev/null || true
  printf '\n' >&2
  case "$value" in *\'*) die "$1 must not contain the ' character. Change it and run again." ;; esac
  if [ "$1" = DATABASE_URL ] && [ -n "$value" ]; then
    case "$value" in postgres*://*) ;; *) die "DATABASE_URL must start with postgresql://" ;; esac
    case "$value" in *sslmode=*) ;; *) echo "   note: added ?sslmode=require" >&2
      case "$value" in *\?*) value="$value&sslmode=require" ;; *) value="$value?sslmode=require" ;; esac ;; esac
  fi
  [ -n "$value" ] && printf "%s='%s'\n" "$1" "$value" >> "$SECRET_FILE"
  value=""
}
if [ "$RESET" = 1 ] || ! gcloud secrets describe "$SECRET" --project "$PROJECT" >/dev/null 2>&1; then
  SECRET_FILE="$WORK/secret.env"
  ( umask 077 && : > "$SECRET_FILE" )
  echo "Type each secret once. Nothing shows on screen while you type or paste."
  ask DATABASE_URL "Supabase Session pooler URI with your DB password (empty = demo mode, no sign-in)"
  ask CDSE_CLIENT_ID "Copernicus Data Space OAuth client id"
  ask CDSE_CLIENT_SECRET "Copernicus Data Space OAuth client secret"
  ask SATQUERY_ADMIN_EMAIL "Email for the first admin account"
  ask SATQUERY_ADMIN_PASSWORD "Password for that admin (12+ characters)"
  ask NASA_EARTHDATA_TOKEN "Optional NASA Earthdata token for sharper night lights (empty = skip)"
  # Lets the Admin page save a new Copernicus key online. Random, nobody needs to know it.
  printf "SATQUERY_SECRET_KEY='%s'\n" "$(openssl rand -hex 32)" >> "$SECRET_FILE"
  if gcloud secrets describe "$SECRET" --project "$PROJECT" >/dev/null 2>&1; then
    gcloud secrets versions add "$SECRET" --data-file "$SECRET_FILE" --project "$PROJECT" --quiet >/dev/null
  else
    gcloud secrets create "$SECRET" --replication-policy user-managed --locations "$REGION" \
      --data-file "$SECRET_FILE" --project "$PROJECT" --quiet >/dev/null
  fi
  rm -f "$SECRET_FILE"
  # Destroy older versions so only the newest one is active (and free).
  gcloud secrets versions list "$SECRET" --project "$PROJECT" --filter 'state=ENABLED' \
    --sort-by '~createTime' --format 'value(name)' | tail -n +2 | while read -r v; do
    gcloud secrets versions destroy "$v" --secret "$SECRET" --project "$PROJECT" --quiet >/dev/null
  done
  echo "   secrets saved in Secret Manager ('$SECRET')."
fi
gcloud secrets add-iam-policy-binding "$SECRET" --member "serviceAccount:$RUNTIME_SA" \
  --role roles/secretmanager.secretAccessor --project "$PROJECT" --quiet >/dev/null

# ---- 3. Build the image (skipped when this commit is already built) --------
say "4/6 Building image $SHORT on Google Cloud Build (about 10-15 minutes the first time)..."
if gcloud artifacts docker images describe "$IMAGE:$SHORT" --project "$PROJECT" >/dev/null 2>&1; then
  echo "   already built earlier, reusing it."
else
  gcloud builds submit "$WORK/ctx" --tag "$IMAGE:$SHORT" --project "$PROJECT" \
    --timeout 3600s --quiet
  # The uploaded source copy is no longer needed (keeps Cloud Storage at ~0 GB).
  gcloud storage rm "gs://${PROJECT}_cloudbuild/source/**" --project "$PROJECT" --quiet >/dev/null 2>&1 || true
fi

# ---- 4. Deploy -----------------------------------------------------------
say "5/6 Starting it on Cloud Run (region $REGION)..."
# max-instances 1 = at most one copy ever runs (hard cost cap); min-instances 0 =
# nothing runs (and nothing is billed) while nobody uses the site.
gcloud run deploy "$SERVICE" --image "$IMAGE:$SHORT" --region "$REGION" --project "$PROJECT" \
  --allow-unauthenticated --port 8080 \
  --min-instances 0 --max-instances 1 --memory "$MEMORY" --cpu 1 --cpu-boost \
  --concurrency 20 --timeout 600 \
  --set-secrets "/run/satquery/env=$SECRET:latest" \
  --update-env-vars "SATQUERY_ENV_FILE=/run/satquery/env,SATQUERY_COMMIT=$SHORT" \
  --labels "app=satquery" --quiet

# ---- 5. Tidy the image store ---------------------------------------------
say "6/6 Keeping only the newest $KEEP_IMAGES images (stays inside the free 0.5 GB as far as possible)..."
gcloud artifacts docker images list "$IMAGE" --project "$PROJECT" --sort-by '~UPDATE_TIME' \
  --format 'value(version)' 2>/dev/null | awk '!seen[$0]++' | tail -n +$((KEEP_IMAGES + 1)) | while read -r digest; do
  gcloud artifacts docker images delete "$IMAGE@$digest" --delete-tags --project "$PROJECT" --quiet >/dev/null 2>&1 || true
done

URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --project "$PROJECT" --format 'value(status.url)')"
printf '\nDone. SatQuery AI (commit %s) is online at:\n  %s\n' "$SHORT" "$URL"
echo "The first visit after a quiet spell takes ~10-30 s while it wakes up."
