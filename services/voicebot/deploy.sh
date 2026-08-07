#!/bin/bash
# AgriLens voicebot — one-command deploy.
#
#   cd services/voicebot && ./deploy.sh
#
# Secrets and team usernames are read from .env (gitignored) — nothing
# sensitive lives in this script, so it's safe for the public repo.
# After deploying, verify with:  cd ../eval && python smoke_test.py
set -euo pipefail
cd "$(dirname "$0")"

# Pull DATA_GOV_API_KEY and DEMO_USERNAMES from .env
if [[ ! -f .env ]]; then
  echo "ERROR: services/voicebot/.env not found (copy .env.example and fill in)"; exit 1
fi
set -a; source .env; set +a

: "${DATA_GOV_API_KEY:?DATA_GOV_API_KEY missing from .env}"
: "${DEMO_USERNAMES:?DEMO_USERNAMES missing from .env (comma-separated team usernames)}"

# ^@^ switches gcloud's env-var separator to @ so DEMO_USERNAMES may
# contain commas. --no-cpu-throttling is REQUIRED: the research-data
# pipeline runs after the response and needs CPU.
# MIN_INSTANCES=1 keeps one warm instance (no 10-15s cold starts) but bills
# ~₹170/day with CPU always allocated. Default 0 (scale-to-zero, free when
# idle) for dev; before a field visit deploy with:  MIN_INSTANCES=1 ./deploy.sh
MIN_INSTANCES="${MIN_INSTANCES:-0}"

gcloud run deploy agrilens-voicebot \
  --source . \
  --region asia-south1 \
  --project agrilens-498715 \
  --allow-unauthenticated \
  --memory 1Gi \
  --no-cpu-throttling \
  --min-instances "$MIN_INSTANCES" \
  --set-env-vars "^@^GCS_BUCKET=agrilens-all@GCP_PROJECT=agrilens-498715@FIREBASE_PROJECT=agrilens-498715@DATA_GOV_API_KEY=${DATA_GOV_API_KEY}@DEMO_USERNAMES=${DEMO_USERNAMES}"

echo
echo "Deployed. Verify:  cd ../eval && python smoke_test.py"
