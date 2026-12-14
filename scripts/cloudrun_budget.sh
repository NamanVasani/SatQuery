#!/bin/sh
# One-time: e-mail warning when this month's Google Cloud bill passes 50%, 90%
# and 100% of a small budget (default ₹100). Safe to rerun: it does nothing when
# the budget already exists.
#
#   sh scripts/cloudrun_budget.sh            # ₹100 (or 1 USD-equivalent if your billing currency is not INR)
#   sh scripts/cloudrun_budget.sh 200        # another amount, in your billing currency
#
# A budget only WARNS (e-mail to the billing account owner); it never switches
# anything off. The real cap is --max-instances 1 in deploy_cloudrun.sh.
set -e
AMOUNT="${1:-}"
PROJECT="$(gcloud config get-value project 2>/dev/null || true)"
[ -n "$PROJECT" ] || { echo "Run first: gcloud config set project <your-project-id>" >&2; exit 1; }
ACCOUNT="$(gcloud billing projects describe "$PROJECT" --format='value(billingAccountName)' 2>/dev/null | sed 's|billingAccounts/||')"
[ -n "$ACCOUNT" ] || { echo "No billing account linked to $PROJECT (see Part A of docs/DEPLOY_CLOUDRUN.md)." >&2; exit 1; }
gcloud services enable billingbudgets.googleapis.com --project "$PROJECT" --quiet
CURRENCY="$(gcloud billing accounts describe "$ACCOUNT" --format='value(currencyCode)' 2>/dev/null || echo INR)"
if [ -z "$AMOUNT" ]; then
  if [ "$CURRENCY" = INR ]; then AMOUNT=100; else AMOUNT=1; fi
fi
NAME="SatQuery monthly budget"
if gcloud billing budgets list --billing-account "$ACCOUNT" --format='value(displayName)' 2>/dev/null | grep -qx "$NAME"; then
  echo "Budget '$NAME' already exists. Change it at https://console.cloud.google.com/billing/budgets"
  exit 0
fi
gcloud billing budgets create --billing-account "$ACCOUNT" --display-name "$NAME" \
  --budget-amount "${AMOUNT}${CURRENCY}" \
  --threshold-rule percent=0.5 --threshold-rule percent=0.9 --threshold-rule percent=1.0
echo "Budget alert set: e-mails at 50%, 90% and 100% of ${AMOUNT} ${CURRENCY} per month."
